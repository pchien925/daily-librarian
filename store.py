"""Everything that talks to Gemini: File Search store, delta sync, questions."""
import hashlib
import io
import math
import re
import time
from collections import defaultdict
from pathlib import Path

from google import genai
from google.genai import errors, types

from converter import FENCE

DEFAULT_STORE = "docs-kb"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
# With the default level, this model never wrote the "Article URL:" lines the prompt asks for.
THINKING_LEVEL = "high"
EMBEDDING_MODEL = "models/gemini-embedding-2"
CHUNK_WORDS, OVERLAP_WORDS = 400, 40  # Gemini counts whitespace-separated words (max 512)
WAIT_SECONDS = 300
PROMPT = Path(__file__).with_name("prompt.txt")


def upload_text(markdown, url):
    """Repeat the article URL under each heading so nearly every chunk can be cited."""
    out, in_code = [], False
    for line in markdown.split("\n"):
        if FENCE.match(line):
            in_code = not in_code
        out.append(line)
        if not in_code and re.match(r"#{2,6} ", line):
            out += ["", f"Article URL: {url}"]
    return "\n".join(out)


def content_hash(text):
    """Includes the chunk settings, so changing them re-uploads every article."""
    return hashlib.sha256(f"{CHUNK_WORDS}/{OVERLAP_WORDS}\n{text}".encode()).hexdigest()


def count_chunks(text):
    """Estimate: Gemini does not return chunk counts."""
    words = len(text.split())
    if words <= CHUNK_WORDS:
        return 1
    return 1 + math.ceil((words - CHUNK_WORDS) / (CHUNK_WORDS - OVERLAP_WORDS))


class Store:
    def __init__(self, api_key, name=DEFAULT_STORE, http_options=None, poll_seconds=3):
        # The SDK does not retry 429/5xx uploads unless told to.
        options = http_options or types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=5)
        )
        self.client = genai.Client(api_key=api_key, http_options=options)
        self.poll_seconds = poll_seconds
        stores = self.client.file_search_stores
        self.name = next((s.name for s in stores.list() if s.display_name == name), None)
        if self.name is None:
            self.name = stores.create(
                config={"display_name": name, "embedding_model": EMBEDDING_MODEL}
            ).name

    def documents(self):
        """Return {article_id: [document, ...]} as stored in Gemini."""
        found = defaultdict(list)
        pages = self.client.file_search_stores.documents.list(
            parent=self.name, config={"page_size": 20}
        )
        for doc in pages:
            found[metadata(doc).get("article_id")].append(doc)
        return found

    def upload(self, article_id, title, url, text):
        """Upload one article and return only once it is searchable."""
        operation = self.client.file_search_stores.upload_to_file_search_store(
            file_search_store_name=self.name,
            file=io.BytesIO(text.encode()),
            config={
                "display_name": f"{article_id} {title}"[:200],
                "mime_type": "text/markdown",
                "custom_metadata": [
                    {"key": "article_id", "string_value": str(article_id)},
                    {"key": "content_hash", "string_value": content_hash(text)},
                    {"key": "article_url", "string_value": url},
                ],
                "chunking_config": {
                    "white_space_config": {
                        "max_tokens_per_chunk": CHUNK_WORDS,
                        "max_overlap_tokens": OVERLAP_WORDS,
                    }
                },
            },
        )
        deadline = time.monotonic() + WAIT_SECONDS
        while not operation.done:
            if time.monotonic() > deadline:
                raise TimeoutError("still processing; the next run will check it again")
            time.sleep(self.poll_seconds)
            operation = self.client.operations.get(operation)
        if operation.error:  # done=True does not mean it worked
            raise RuntimeError(f"indexing failed: {operation.error}")
        doc = self._settle(operation.response.document_name)
        if doc.state != types.DocumentState.STATE_ACTIVE:
            raise RuntimeError(f"document ended as {doc.state.value}")

    def _settle(self, document_name):
        """Wait while a document is PENDING, then return it."""
        deadline = time.monotonic() + WAIT_SECONDS
        while True:
            doc = self.client.file_search_stores.documents.get(name=document_name)
            if doc.state != types.DocumentState.STATE_PENDING or time.monotonic() > deadline:
                return doc
            time.sleep(self.poll_seconds)

    def delete(self, doc):
        self.client.file_search_stores.documents.delete(name=doc.name, config={"force": True})

    def sync_article(self, article_id, title, url, text, existing):
        """Bring one article up to date. Returns 'added', 'updated' or 'skipped'."""
        active, pending = types.DocumentState.STATE_ACTIVE, types.DocumentState.STATE_PENDING
        wanted = content_hash(text)
        # A PENDING copy may be from an interrupted run: wait for it, never upload a twin.
        docs = [self._settle(d.name) if d.state == pending else d for d in existing]
        same = [d for d in docs if metadata(d).get("content_hash") == wanted]
        current = next((d for d in same if d.state == active), None)
        if current is None and any(d.state == pending for d in same):
            raise TimeoutError("an identical copy is still PENDING; not uploading a duplicate")
        if current is None:
            self.upload(article_id, title, url, text)
        # The good copy is live, so older and FAILED copies can go.
        for doc in docs:
            if doc is not current:
                self.delete(doc)
        if current is not None:
            return "skipped"
        return "updated" if any(d.state == active for d in docs) else "added"

    def sync(self, articles, log=print):
        """Upload only the delta. `articles` yields (id, title, url, upload text)."""
        counts = dict.fromkeys(
            ("added", "updated", "skipped", "failed", "files_embedded", "chunks_estimated"), 0
        )
        existing, articles = self.documents(), list(articles)
        for position, (article_id, title, url, text) in enumerate(articles, 1):
            started = time.monotonic()
            try:
                result = self.sync_article(
                    article_id, title, url, text, existing.get(str(article_id), [])
                )
            except Exception as error:  # one bad article must not block the others
                counts["failed"] += 1
                log(f"[{position}/{len(articles)}] failed {article_id}: {describe(error)}")
                if getattr(error, "code", None) == 429:
                    counts["failed"] += len(articles) - position
                    log("Quota reached, stopping. The next run continues from here.")
                    break
                continue
            counts[result] += 1
            if result != "skipped":
                counts["files_embedded"] += 1
                counts["chunks_estimated"] += count_chunks(text)
            log(f"[{position}/{len(articles)}] {result} {article_id} {title}"
                f" ({time.monotonic() - started:.1f}s)")
        return counts

    def ask(self, question, model=DEFAULT_MODEL):
        return self.client.interactions.create(
            model=model,
            system_instruction=PROMPT.read_text(encoding="utf-8").strip(),
            input=question,
            tools=[{"type": "file_search", "file_search_store_names": [self.name]}],
            generation_config={"thinking_level": THINKING_LEVEL},
        )


def metadata(doc):
    return {m.key: m.string_value for m in doc.custom_metadata or []}


def describe(error):
    """Short and safe for public logs: no raw API payload."""
    if isinstance(error, errors.APIError):
        return f"API error {error.code} {error.status}"
    if isinstance(error, (RuntimeError, TimeoutError)):  # raised in this file
        return str(error)
    return type(error).__name__
