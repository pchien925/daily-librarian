import threading

import pytest
from google.genai import types

import store
from fakes import GeminiServer, api_error


def item(id, text="text"):
    """One article in the form Store.sync expects."""
    return id, f"Title {id}", f"https://x.com/{id}", text


def sync(*items, log=lambda line: None):
    """Run one daily sync and return only the counters that are not zero."""
    counts = store.Store("fake-key").sync(items, log)
    return {k: counts[k] for k in ("added", "updated", "skipped", "failed") if counts[k]}


# --- helpers ---

def test_upload_text_repeats_the_url_under_headings_but_not_in_code():
    markdown = "# Title\n## Step\ntext\n```\n## a comment\n```\n### Last"
    assert store.upload_text(markdown, "URL") == (
        "# Title\n## Step\n\nArticle URL: URL\ntext\n"
        "```\n## a comment\n```\n### Last\n\nArticle URL: URL"
    )


def test_content_hash_changes_with_text_and_chunk_settings(monkeypatch):
    original = store.content_hash("a")
    assert store.content_hash("a") == original
    assert store.content_hash("b") != original
    for setting in ("CHUNK_WORDS", "OVERLAP_WORDS"):
        with monkeypatch.context() as patch:
            patch.setattr(store, setting, 7)
            assert store.content_hash("a") != original


# 400 words per chunk, and each later chunk adds 360 new words (40 overlap).
@pytest.mark.parametrize("words, chunks", [(0, 1), (400, 1), (401, 2), (760, 2), (761, 3)])
def test_count_chunks(words, chunks):
    assert store.count_chunks("word " * words) == chunks


def test_describe_hides_the_raw_api_message():
    assert store.describe(api_error(429)) == "API error 429 OOPS"
    assert store.describe(ValueError("secret detail")) == "ValueError"


# --- delta sync, with the in-memory Gemini ---

def test_added_then_skipped(gemini):
    assert sync(item(1), item(2)) == {"added": 2}
    assert sync(item(1), item(2)) == {"skipped": 2}
    assert len(gemini.calls) == 2


def test_update_uploads_the_new_copy_before_deleting_the_old(gemini):
    sync(item(1, "old"), item(2))
    gemini.calls.clear()
    assert sync(item(1, "new"), item(2)) == {"updated": 1, "skipped": 1}
    assert [action for action, _ in gemini.calls] == ["upload", "delete"]
    hashes = {store.metadata(doc)["content_hash"] for doc in gemini.docs.values()}
    assert hashes == {store.content_hash("new"), store.content_hash("text")}


@pytest.mark.parametrize("ends_as, expected", [
    ("STATE_ACTIVE", {"skipped": 1}),
    ("STATE_PENDING", {"failed": 1}),  # still stuck: leave it to the next run
])
def test_pending_identical_copy_is_never_uploaded_twice(gemini, monkeypatch, ends_as, expected):
    monkeypatch.setattr(store, "WAIT_SECONDS", 0)
    sync(item(1))
    gemini.calls.clear()
    [(name, doc)] = gemini.docs.items()
    doc.state = types.DocumentState.STATE_PENDING
    gemini.after_wait = {name: ends_as}
    assert sync(item(1)) == expected
    assert gemini.calls == []


@pytest.mark.parametrize("problem, reason", [
    ({"upload_error": api_error(400)}, "API error 400"),
    # The operation says "done", but with an error inside.
    ({"indexing_error": {"code": 13, "message": "secret detail"}}, "indexing failed (code 13)"),
])
def test_failed_upload_keeps_the_old_copy(gemini, problem, reason):
    sync(item(1, "old"))
    old_copy = list(gemini.docs)
    vars(gemini).update(problem)
    log = []
    assert sync(item(1, "new"), log=log.append) == {"failed": 1}
    assert list(gemini.docs) == old_copy
    assert reason in log[-1] and "secret" not in log[-1]


# --- retries: the real SDK against a local server ---
# The SDK retries the "start" request, but not the one that sends the bytes.
# A fake client could not show that, so these tests use HTTP.

@pytest.fixture
def server(monkeypatch):
    with GeminiServer() as server:
        threading.Thread(target=server.serve_forever, args=[0.01], daemon=True).start()
        real_client = store.genai.Client

        def local_client(api_key, http_options):  # keeps the retry options of Store
            http_options.base_url = server.url
            return real_client(api_key=api_key, http_options=http_options)

        monkeypatch.setattr(store.genai, "Client", local_client)
        yield server
        server.shutdown()


@pytest.mark.parametrize("status", [429, 503])
def test_temporary_error_while_sending_is_retried(server, sleeps, status):
    server.refusals = [status]
    assert sync(item(1)) == {"added": 1}
    assert server.sends == 2
    assert sleeps == [store.UPLOAD_RETRY_DELAYS[0]]  # our own wait, not the SDK's


def test_permanent_quota_error_stops_the_rest(server):
    server.always_refuse = 429
    log = []
    assert sync(*map(item, range(12)), log=log.append) == {"failed": 12}
    tries = 1 + len(store.UPLOAD_RETRY_DELAYS)
    assert server.sends <= store.WORKERS * tries  # only what was already in progress
    assert sum("not attempted" in line for line in log) >= 12 - store.WORKERS
    assert "Quota reached" in " ".join(log)
    assert "secret" not in " ".join(log)
