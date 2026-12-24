"""Fetch every article from the public Zendesk Help Center API."""
import requests

BASE_URL = "https://support.optisigns.com"
FIRST_PAGE = (
    f"{BASE_URL}/api/v2/help_center/en-us/articles.json"
    "?per_page=100&sort_by=created_at&sort_order=asc"
)


def fetch_articles():
    """Return all articles, or raise if the API gave us an incomplete list."""
    articles, url, expected = {}, FIRST_PAGE, 0
    while url:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        page = response.json()
        expected = page["count"]
        articles.update((a["id"], a) for a in page["articles"])
        url = page["next_page"]
    if not articles or len(articles) != expected:
        raise RuntimeError(f"incomplete scrape: got {len(articles)} of {expected} articles")
    return list(articles.values())
