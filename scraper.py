"""Fetch every article from the public Zendesk Help Center API."""
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

BASE_URL = "https://support.optisigns.com"
FIRST_PAGE = (
    f"{BASE_URL}/api/v2/help_center/en-us/articles.json"
    "?per_page=100&sort_by=created_at&sort_order=asc"
)

# raise_on_status=False: let raise_for_status() report the final status code.
RETRY = Retry(total=5, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504],
              raise_on_status=False)


def fetch_articles():
    """Return all articles, or raise if the API gave us an incomplete list."""
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=RETRY))
    articles, url, expected = {}, FIRST_PAGE, 0
    while url:
        response = session.get(url, timeout=30)
        response.raise_for_status()
        page = response.json()
        expected = page["count"]
        articles.update((a["id"], a) for a in page["articles"])
        url = page["next_page"]
    if not articles or len(articles) != expected:
        raise RuntimeError(f"incomplete scrape: got {len(articles)} of {expected} articles")
    return list(articles.values())
