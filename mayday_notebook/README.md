# Mayday notebook

Scrapes all 128 publications and every reader comment into SQLite, then gives you a notebook to read, search and annotate them.

```sh
pip install -r mayday_notebook/requirements.txt
python mayday_notebook/scrape.py          # ~5 min at 2 s/page; cached in data/raw/
jupyter notebook mayday_notebook/mayday_study.ipynb
```

Outputs (all in `data/`, which is git-ignored):
- `mayday.sqlite`: tables `pages`, `comments`, `images`, `refs` (comment → publication it mentions), plus `comments_fts` for full-text search
- `comments.csv`, `pages.jsonl`: the same data for other tools
- `notes.sqlite`: your own notes from the notebook (never touched by the scraper)

When a page parses badly, the scraper prints `<- check` and the notebook lists it in section 1. Fix the parser, then `python mayday_notebook/scrape.py --offline` re-parses the cached HTML without touching the site. Tests: `cd mayday_notebook && python -m unittest test_scrape`.

## Integration and verification

Initial scraper and notebook supplied by Sleekice with Claude's assistance;
integrated and regression-tested by ChatGPT. The existing GitHub Pages archive
is separate and remains unchanged. Do not publish raw HTML or full third-party
comments merely by committing the local dataset.

The index is discovered dynamically (128 entries at the December 17, 2026 check).
The crawler uses HTTP, checks robots.txt, avoids unexpected redirects, and caches
the original bytes. Use `--only 83-nov22` for a small trial; subsequent runs reuse
all cached pages, including those outside the selection. `--offline` never fetches.
The parser is heuristic: a matching count is not proof that every comment was
transcribed perfectly. Validate any flagged pages and spot-check others.
