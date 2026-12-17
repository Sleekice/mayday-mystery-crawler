# mayday_research

An add-on to `mayday_notebook/`. It reads the pages that `scrape.py` cached in `data/raw/`
and uses the project's own `parse_page()`, so comment numbers always match. It writes to its own
`data/research.sqlite`, which `scrape.py` never wipes. Your review decisions are safe there.

## Public website data (v0.7)

`python -m mayday_research export` writes `research/research-public.json` (schema:
`research/research-public.schema.json`) and evidence crops in `research/crops/`. The public site
(`index.html` with `assets/research.js`) reads them: map, profiles, connections, OCR explorer and review
dashboard. That file never contains comment text, e-mail or IP addresses, honeypot URLs or your
transcriptions; see the docstring in `export_public.py` and `docs/release-0.7/RELEASE.md`.

New steps: `local-media` (OCR the scans already in `media/` without downloading), `cross` (connections
with evidence classes: explicit, verified, machine, speculative), `verify` (attachment ownership against
the raw HTML), `export`. `offline` runs everything that needs no network, ending with `export`.

## What you get locally

`data/explorer/index.html` is a private local site (no server needed, just open the file). It has five tabs:

- **Reader**: every publication with its scans, page text and every comment. Under each comment you
  see its attachments: images, links (with a Wayback Machine copy when the original is dead), hidden
  links, and "lost links" (the comment mentions a link that no longer exists). People, places and Bible
  references are underlined, and you can click them. Comments that mention places get a **Show on map** button.
  Clicking a scan shows the OCR boxes and lets you type your own transcription.
- **Map**: satellite imagery with every mentioned place, filterable by publication year. Click a pin for
  a zoomed satellite view, Google Earth / Maps links, the Wikipedia photo, and the **evidence**: the
  cropped piece of the scan or the comment quote that points there. A "people's life places" toggle
  shows where mentioned people were born, died and worked.
- **People & things**: a profile for every person, place, group, event, work or Bible verse. It covers life
  dates, places, occupation, religion, notable works, inventions, books about them (Open Library), and
  every mention in the archive. Bible verses link to the KJV, Douay-Rheims (Catholic) and Luther 1545 texts.
- **Clues**: hidden links, date echoes (a publication date that matches a date tied to something mentioned,
  e.g. June 25 / Augsburg Confession 1530), Bible references, non-English passages, archived
  attachments, and lost links.
- **Review**: pages to check against the original (zero comments, flags), plus every unreviewed name.
  Confirm, reject, or fix the Wikidata ID, then **Export review.json**.

## Run it

```sh
pip install -r mayday_research/requirements.txt
# Tesseract for OCR:  macOS: brew install tesseract tesseract-lang
#                     Ubuntu: sudo apt install tesseract-ocr tesseract-ocr-all
#                     Windows: https://github.com/UB-Mannheim/tesseract/wiki
python mayday_notebook/scrape.py          # if data/raw/ isn't filled yet
python -m mayday_research all             # first run: roughly 15-40 min, mostly polite API waits
open data/explorer/index.html             # or double-click it
```

Every network response is cached, so later runs are fast. Individual steps:

| step | what it does | network |
|---|---|---|
| `attachments` | links, images, hidden links, lost links per comment | no |
| `wayback` | archived copies of attachment links | archive.org |
| `scans` | download publication scans to `data/media/` | maydaymystery.org |
| `ocr` | Tesseract with word positions, in ~20 languages | no |
| `languages` | language of each comment + foreign passages | no |
| `entities` | people, places, groups, events, works, Bible refs | no |
| `link` / `enrich` | Wikidata match, life facts, works, inventions, books | wikidata, openlibrary |
| `echoes` | publication dates matching historical dates | no |
| `cross` | connections between publications, with evidence classes and a chance baseline for date echoes | no |
| `verify` | check which comment owns each link against the raw HTML | no |
| `build` | write the private explorer | no |
| `export` | write the public dataset for the website | no |

`python -m mayday_research offline` re-runs everything that needs no network (handy after you fix the parser).

## Reviewing

1. In the explorer, confirm or reject names, fix Wikidata IDs, and type transcriptions of scans.
2. Click **Export review.json**, then `python -m mayday_research apply-review review.json`
   and `python -m mayday_research offline`.

A transcription you type beats OCR for that scan. Rejected names never come back. Nothing is treated
as confirmed until you confirm it.

## Growing it

- **More names**: add them to `mayday_research/gazetteer.json` (`name`, a `hint` word that should
  appear in the right Wikidata description, and `aliases`). Then run `entities link enrich echoes build`.
- **Better name finding**: install spaCy (see requirements). It finds names that aren't in the gazetteer;
  those start with low confidence, so they land in the Review queue.

## Notes for whoever maintains this

- `data/` stays git-ignored. The explorer contains full comment text and the downloaded scans.
- Tests run with no network: `python -m unittest mayday_research.test_research` (OCR part runs if Tesseract is installed).
- Links are assigned to comments by inserting invisible markers and re-running `parse_page()`. If that
  changes a page's comment count, those links are listed as unassigned and the step prints a warning.
- Wikidata dates before 1582 are often Julian; echoes from those are labelled.
