# daily-librarian

Scrapes a public help center into clean Markdown, syncs it to a Gemini File Search store every day, and answers support questions from it with cited article links.

## Setup and run

`API_KEY` is a **Gemini** API key (the free tier is enough). Other settings are optional: see `.env.sample`.

```bash
docker build -t main.py .
docker run -e API_KEY=... -e MAX_ARTICLES=30 main.py   # quick try
docker run -e API_KEY=... main.py                      # all 399 articles: about 20 min the first time
```

Without Docker (Python 3.14):

```bash
pip install -r requirements-dev.txt
cp .env.sample .env      # then fill in API_KEY
python main.py           # run the job once; exit 0 = success, 1 = any failure
python try_upload.py     # small trial store, then ask the sample question
pytest                   # needs no key and no internet
```

## How it works

- **Scrape** (`scraper.py`, `converter.py`): reads the Zendesk API and saves `articles/<id>-<slug>.md`. Headings, code blocks, images and links are kept, and in-page links point to the new headings. "Related Articles" lists (navigation to other articles, not article content) and promo lines are removed.
- **Chunking** (`store.py`): 400 words with a 40-word overlap, long enough to keep most how-to steps together. The article URL is repeated under each heading of the uploaded text, so nearly every chunk can be cited. Gemini does not return chunk counts, so the logged number is an estimate: 399 files, about 1,109 chunks.
- **Delta** (`main.py`): each document stores its article ID and a SHA-256 of its text in Gemini, so the job needs no local state. Same hash: skipped. New hash: the new version is uploaded first, then the old one is deleted.

## Assistant

The AI Studio chat playground has no option to select a File Search store, so the assistant is a small app made in AI Studio **Build mode**. It only reads the store uploaded by `main.py`, with the system prompt from `prompt.txt`. It uses `gemini-3.5-flash-lite` with `thinking_level=high` on the `docs-kb` store.

<img src="screenshots/youtube.png" width="600" alt="The assistant in AI Studio answering &quot;How do I add a YouTube video?&quot; with an Article URL">

More answers: [set up, rotate and unpair a screen](screenshots/screen-setup.png) · [firewall port](screenshots/firewall-port.png)

## Daily job logs

A systemd timer on an Azure VM runs the Docker image at 09:17 (UTC+7) and pushes the logs to the `job-logs` branch:
[last run log](https://github.com/pchien925/daily-librarian/blob/job-logs/last_run.log) ·
[last run summary](https://github.com/pchien925/daily-librarian/blob/job-logs/last_run.json) ·
[history](https://github.com/pchien925/daily-librarian/blob/job-logs/history.jsonl)

## Left out

- Articles removed from the help center stay in the store.
- The job runs on one machine; there is no alert when it fails, only the logs above.
