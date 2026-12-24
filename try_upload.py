"""Trial: upload the 7 YouTube articles to a separate store and ask one question.

python try_upload.py --dry-run   scrape and convert only, no API key needed
python try_upload.py             upload, read the metadata back, ask the question
"""
import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google.genai import errors

import converter
import scraper
import store

TRIAL_STORE = "docs-trial"
QUESTION = "How do I add a YouTube video?"
EXPECTED_ID = "360051014713"  # How to Use YouTube with OptiSigns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()
    api_key = os.environ.get("API_KEY", "").strip()
    if not api_key and not args.dry_run:
        print("API_KEY is missing. Put it in .env, or use --dry-run.")
        return 1

    articles = [a for a in scraper.fetch_articles() if "youtube" in a["title"].lower()]
    folder = Path("articles")
    folder.mkdir(exist_ok=True)
    items = []
    for a in articles:
        markdown = converter.to_markdown(a)
        (folder / converter.file_name(a)).write_text(markdown, encoding="utf-8", newline="\n")
        items.append((a["id"], a["title"], a["html_url"],
                      store.upload_text(markdown, a["html_url"])))
        print(f"{store.count_chunks(items[-1][3]):>3} chunks (estimated)  {a['title']}")
    print(f"{len(items)} files saved to {folder}/")
    if args.dry_run:
        return 0

    kb = store.Store(api_key, TRIAL_STORE)
    print(f"\nStore: {kb.name}")
    counts = kb.sync(items)
    print(" ".join(f"{k}={v}" for k, v in counts.items()))

    print("\nRead back from Gemini:")
    for docs in kb.documents().values():
        for doc in docs:
            info = store.metadata(doc)
            print(f"  {doc.state.value} {info.get('article_id')} "
                  f"hash={info.get('content_hash', '')[:8]} {info.get('article_url')}")
    if counts["failed"]:
        return 1

    model = os.environ.get("MODEL") or store.DEFAULT_MODEL
    print(f"\n{model}: {QUESTION}\n")
    reply = kb.ask(QUESTION, model)
    answer = reply.output_text or ""
    print(answer)
    cited = [line for line in answer.splitlines() if "Article URL:" in line]
    bullets = [line for line in answer.splitlines() if line.lstrip().startswith(("•", "- ", "* "))]
    checks = {
        "used File Search": any(s.type == "file_search_call" for s in reply.steps or []),
        "1 to 3 'Article URL:' lines": 1 <= len(cited) <= 3,
        "cites the right article": any(EXPECTED_ID in line for line in cited),
        "at most 5 bullet points": len(bullets) <= 5,
    }
    print()
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    print("Now compare the steps with the article yourself.")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except errors.APIError as error:  # wrong key, quota, unknown model...
        print(f"Stopped: {store.describe(error)}. {error.message}")
        sys.exit(1)
