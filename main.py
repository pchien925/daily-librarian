"""Daily job: scrape every article, upload only what changed, exit 0 on success."""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

import converter
import scraper
import store

ARTICLES = Path("articles")
LAST_RUN = Path("out/last_run.json")


def main():
    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")
    run = {"started_at": now(), "trigger": os.environ.get("TRIGGER") or "manual",
           "status": "failed"}
    try:
        run.update(sync_articles())
        if not run["failed"]:
            run["status"] = "success"
    except Exception as error:  # still write the log file, then exit 1
        run["error"] = store.describe(error)
        print(f"Job failed: {run['error']}")
    run["finished_at"] = now()
    LAST_RUN.parent.mkdir(exist_ok=True)
    # Exactly one line, so it can be appended to a .jsonl history.
    LAST_RUN.write_text(json.dumps(run) + "\n", encoding="utf-8", newline="\n")
    print(" ".join(f"{key}={value}" for key, value in run.items()))
    return 0 if run["status"] == "success" else 1


def sync_articles():
    api_key = os.environ.get("API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("API_KEY is missing (a Gemini API key)")
    limit = int(os.environ.get("MAX_ARTICLES") or 0)

    articles = scraper.fetch_articles()
    print(f"Scraped {len(articles)} articles")
    # YouTube first: the sample question must work even if the quota runs out midway.
    articles.sort(key=lambda a: "youtube" not in a["title"].lower())
    items, broken = [], 0
    for article in articles[:limit or None]:
        try:
            items.append(prepare(article))
        except Exception as error:  # one bad article must not block the others
            broken += 1
            print(f"failed to convert {article.get('id')}: {store.describe(error)}")

    kb = store.Store(api_key, os.environ.get("STORE_NAME") or store.DEFAULT_STORE)
    counts = kb.sync(items)
    counts["failed"] += broken
    return {"scraped": len(articles), **counts}


def prepare(article):
    """Save the clean Markdown file and return what the store needs."""
    markdown = converter.to_markdown(article)
    path = ARTICLES / converter.file_name(article)
    ARTICLES.mkdir(exist_ok=True)
    for old in ARTICLES.glob(f"{article['id']}-*.md"):
        if old.name != path.name:  # the title, and so the slug, has changed
            old.unlink()
    path.write_text(markdown, encoding="utf-8", newline="\n")
    url = article["html_url"]
    return article["id"], article["title"].strip(), url, store.upload_text(markdown, url)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


if __name__ == "__main__":
    sys.exit(main())
