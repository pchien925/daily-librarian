import json
from pathlib import Path

import pytest

import main
import scraper
from fakes import api_error, article


@pytest.fixture
def run_job(monkeypatch, gemini):
    """Run main() on these articles; return the exit code and last_run.json."""
    def run(*articles, key="fake-key"):
        monkeypatch.setenv("API_KEY", key)
        monkeypatch.setattr(scraper, "fetch_articles", lambda: list(articles))
        exit_code = main.main()
        log = Path("out/last_run.json").read_text(encoding="utf-8")
        assert log.count("\n") == 1 and log.endswith("\n")  # always exactly one line
        return exit_code, json.loads(log)
    return run


def test_success(run_job):
    exit_code, log = run_job(article(1), article(2))
    assert exit_code == 0
    assert log["status"] == "success"
    assert (log["scraped"], log["added"], log["failed"]) == (2, 2, 0)
    assert len(list(Path("articles").glob("*.md"))) == 2


def test_missing_key_still_writes_the_log(run_job):
    exit_code, log = run_job(article(), key="")
    assert exit_code == 1
    assert log["status"] == "failed"
    assert "API_KEY is missing" in log["error"]


def test_failed_upload_gives_exit_code_1(run_job, gemini):
    gemini.upload_error = api_error(400)
    exit_code, log = run_job(article())
    assert exit_code == 1
    assert (log["status"], log["failed"]) == ("failed", 1)


def test_unconvertible_article_does_not_stop_the_others(run_job, gemini):
    broken = {"id": 1, "title": "No body or URL"}
    exit_code, log = run_job(broken, article(2))
    assert exit_code == 1
    assert (log["added"], log["failed"]) == (1, 1)
    assert len(gemini.docs) == 1


def test_youtube_articles_go_first(run_job, gemini, monkeypatch):
    monkeypatch.setenv("MAX_ARTICLES", "1")
    run_job(article(1), article(2, title="Use YouTube"))
    [doc] = gemini.docs.values()
    assert doc.custom_metadata[0].string_value == "2"
