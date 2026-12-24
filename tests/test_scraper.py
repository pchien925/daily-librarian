import json

import pytest
import requests

import scraper


def serve(monkeypatch, pages, status=200):
    """Make requests answer with these pages ({url: JSON}) instead of the internet."""
    def get(self, url, **kwargs):
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(pages[url]).encode()
        return response

    monkeypatch.setattr(requests.Session, "get", get)


def test_follows_pages_and_drops_duplicates(monkeypatch):
    serve(monkeypatch, {
        scraper.FIRST_PAGE: {"count": 3, "next_page": "page2", "articles": [{"id": 1}, {"id": 2}]},
        "page2": {"count": 3, "next_page": None, "articles": [{"id": 2}, {"id": 3}]},
    })
    assert [a["id"] for a in scraper.fetch_articles()] == [1, 2, 3]


@pytest.mark.parametrize("count, articles", [(2, [{"id": 1}]), (0, [])])
def test_incomplete_list_raises(monkeypatch, count, articles):
    serve(monkeypatch, {
        scraper.FIRST_PAGE: {"count": count, "next_page": None, "articles": articles},
    })
    with pytest.raises(RuntimeError, match="incomplete scrape"):
        scraper.fetch_articles()


def test_http_error_raises(monkeypatch):
    serve(monkeypatch, {scraper.FIRST_PAGE: {}}, status=503)
    with pytest.raises(requests.HTTPError):
        scraper.fetch_articles()
