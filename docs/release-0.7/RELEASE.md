# Leitmotiv v0.7: research engine and frontend integration

Delivered for independent review, integration and deployment by Asterisk. Built against the
repository at commit `05f954b` and the owner-supplied source cache (`mayday-source-audit.zip`:
128 publication pages, the archive index, 30 cached scans).

The comment and attachment audit is reported separately in **[COMMENT-AUDIT.md](COMMENT-AUDIT.md)**.

---

## 1. Changelog

### Comment extraction (`mayday_notebook/scrape.py`)
- **Fixed data loss:** a comment sentence containing "submit a clue" was deleted (91-aug28). Only whole navigation lines are removed now.
- **Fixed boundaries** for every legacy layout found in the audit:
  - dates written before names, and bold dates followed by names;
  - "From **name**:" lead-ins;
  - sentence-long pseudonyms;
  - two submissions inside one `<pre>`;
  - "Name: … date" submission-form lines;
  - `IP:` lines above headers;
  - broken-tag debris;
  - mid-sentence bold emphasis, which previously created fake authors such as "V" and "C".
- **Hidden content:** `display:none` elements and 1×1 honeypot images are never comment content. They are logged in `audit.hidden_elements`.
- **Webmaster-hidden submissions:** submissions inside `<!-- -->` are parsed into a separate private list, `hidden_comments`. They are never mixed into the visible numbering.
- **New fields on each comment.** No field is invented; every value comes from the source:
  - `header_raw` (the header exactly as written);
  - `role` (reader, webmaster or unknown) with `role_basis`;
  - `author_kind` (name, pseudonym, heading or none) and `heading`;
  - `signature`, `is_reply`, `reply_to`;
  - `ip_line` (private);
  - `flags`: `duplicate_of:n`, `possible_merge:…`, `implausible_date:…`, `unparsed_date:…`, `split_inside_pre`, `date_written_before_name`, `long_or_unusual_name`, `empty_body`, `contains_ip_address`, `author_from_name_field`.
- **116 authors** recovered from the early submission form's `name=` field.
- **Implausible dates are flagged, not guessed.** A typed year such as 3008 is flagged `implausible_date` and its normalised date is left empty.
- **Table cells are kept apart** in text ("Date Time", not "DateTime").

### Audit (`mayday_notebook/`)
- `verify_comments.py` (new): an independent check that every visible source word is captured, plus boundary, duplicate and author sanity checks.
- `audit_archive.py` runs the verification for every page and writes:
  - an extended `comment-review.csv`;
  - `data/audit-report.md`, a per-publication table;
  - `data/unlisted-pages.json`, internal pages linked from the archive but missing from the index;
  - `data/comment-verification.json`.
- `update_public_inventory.py` publishes the new comment metadata (role, heading, ISO date, reply, public-safe review flags). It strips honeypot URLs from `sourceAudit` and preserves all curated excerpts and transcripts.

### Research engine (`mayday_research/`)
- **Attachments:**
  - honeypot links are page-level `hidden_link` items that are never fetched;
  - hidden anchors are skipped when assigning links to comments, which fixed 3 pages that couldn't assign links;
  - empty `href=""` links are not attachments;
  - e-mail links are classed `email` (private);
  - image metadata (filename, attributes, position) is kept in `attachments.meta`.
- **`verify_attachments.py`** (new): checks each link's owning comment against the raw HTML.
- **OCR:**
  - three clean-ups (gray, autocontrast, binary) × two layout modes are compared, then the best is read once with every installed language;
  - every run is logged in `ocr_runs` (engine, settings, words, confidence, writing-system profile including math notation);
  - the original scans are never modified;
  - `register_local_media` OCRs the scans already in `media/` without downloading.
- **Languages:** the non-English passage detector was tightened (515 detections, down from 1,572 mostly false ones).
- **Entities:**
  - explicit coordinates in text, OCR and map-link URLs, with the alternative degrees-and-minutes reading kept;
  - mathematical constants;
  - Julian Days converted to UTC;
  - a new `concept` kind (science, mathematics, ciphers);
  - about 75 new gazetteer entries;
  - all-caps matching for OCR text.
- **Wikidata linking:**
  - the top candidates are kept with scores and reasons (`entities.alternatives`), so the chosen match is never treated as correct;
  - inferred coordinates are labelled `coord_source = inferred:wikidata`;
  - Julian-calendar dates are flagged.
- **`cross.py`** (new): connections, each with an evidence class (`explicit`, `verified`, `machine`, `speculative`):
  - explicit references (dates, page ids or links to other publications);
  - shared entities;
  - repeated five-word phrases;
  - similar image regions (ORB features, RANSAC and a pixel-correlation check);
  - colour profiles;
  - date echoes with a chance baseline.
- **`export_public.py`** (new): the public-safe dataset `research/research-public.json` plus evidence crops from cached public scans, with a JSON Schema.
- **New CLI steps:** `cross`, `verify`, `export`, `local-media`. `offline` now runs everything that needs no network.
- **Database migration** is automatic: new columns are added to an existing `data/research.sqlite`.

### Frontend
- `assets/research.js` and `assets/research.css` (new), loaded by `index.html`. New sections:
  - **Geographic research:** satellite and street maps; filters by publication, year, kind and how a location is known; given versus inferred markers; alternative coordinate readings; mini satellite view; Google Earth, Google Maps and OpenStreetMap links; evidence list.
  - **People, places and ideas:** profiles, other possible Wikidata matches, works, inventions, books about them, publications and evidence.
  - **Cross-publication connections:** evidence-class legend, "recurring threads", filterable table.
  - **OCR explorer:** scan with confidence-coded boxes, block list, languages, run settings, "unverified" label.
  - **Research review dashboard:** statistics, identification queue (confirm or reject), parser-flagged comments, export of `review.json`.
- **In the existing reader:**
  - each comment shows its links and files, people, places and references, review flags, role, reply and language, plus "Show on map";
  - each publication gets a research index with its entities, connections, OCR, colours, hidden-block count and page-level items;
  - names are highlighted in the comment text when the private archive is loaded.
- `index.html` changes are additive: the stylesheet and script tags, 5 navigation links, 5 sections, two guarded hook calls, extra fields when loading the private archive, and an `archive-changed` event. The edition label now reads 0.7.

### Tests
- `mayday_notebook/test_layouts.py` (new, 22 tests): every legacy layout found in the audit, plus the regression pages 81-aug24, 83-nov22 and 22-jun25 and the zero-comment pages.
- `mayday_research/test_engine.py` (new, 16 tests): coordinates, Julian Days, constants, the chance baseline, visual matching, and a full offline rebuild checked for privacy, schema, frontend compatibility, explicit coordinates and attachment ownership.
- `tests/browser_smoke.py` (new): a headless-browser check of the public site.
- `mayday_research/test_research.py` was updated for page-level honeypot links.

---

## 2. Manifest

**Added**
```
assets/research.css
assets/research.js
docs/release-0.7/RELEASE.md
docs/release-0.7/COMMENT-AUDIT.md
docs/release-0.7/audit-report.md            (copy of the generated per-publication table)
docs/release-0.7/unlisted-pages.json         (generated)
docs/release-0.7/test-results.txt            (output of the runs in section 5)
mayday_notebook/test_layouts.py
mayday_notebook/verify_comments.py
mayday_research/cross.py
mayday_research/export_public.py
mayday_research/test_engine.py
mayday_research/verify_attachments.py
research/research-public.json                (generated, public)
research/research-public.schema.json
research/crops/*.jpg                         (generated, 44 evidence crops from cached public scans)
tests/browser_smoke.py
```
**Modified**
```
index.html
publications.json                            (regenerated by update_public_inventory.py)
comment-review.csv                           (regenerated by audit_archive.py)
README.md
mayday_notebook/scrape.py
mayday_notebook/audit_archive.py
mayday_notebook/update_public_inventory.py
mayday_research/__main__.py
mayday_research/attachments.py
mayday_research/entities.py
mayday_research/gazetteer.json
mayday_research/scans.py
mayday_research/store.py
mayday_research/wikidata.py
mayday_research/explorer.html                (honeypot links described as anti-spam, not clues)
mayday_research/test_research.py
mayday_research/README.md
mayday_research/requirements.txt
```
**Unchanged:** `crawler.py`, `index_archive.py`, `tests/test_crawler.py`, `media/`, `mayday_notebook/` notebook
files, `mayday_research/explorer.py`, `.gitignore`.

---

## 3. Architecture and data flow

```
original site (HTTP only)
   │  mayday_notebook/scrape.py            polite cached fetch → data/raw/*.html        [private]
   ▼
data/raw/ ──► scrape.parse_page()  (one parser; every other tool reuses it, so comment numbers agree)
   │
   ├─► audit_archive.py ──► data/private-publications.json, source-audit.json,       [private]
   │                        audit-report.md, unlisted-pages.json, comment-review.csv
   │        └─► verify_comments.py (coverage and boundaries)
   │
   ├─► update_public_inventory.py ──► publications.json (metadata, curated excerpts)  [public]
   │
   └─► python -m mayday_research …      data/research.sqlite                          [private]
         attachments ─ wayback ─ scans/local-media ─ ocr ─ languages ─ entities
         ─ link ─ enrich ─ echoes ─ cross ─ verify ─ build ─ export
                                                │                 │
                         data/explorer/ (local, full text) [private]
                                                                  └─► research/research-public.json
                                                                      research/crops/           [public]

GitHub Pages: index.html ─ publications.json ─ assets/research.{js,css} ─ research/ ─ media/
              + optional private file chosen by the user (never uploaded): data/private-publications.json
```

**Private versus public.** Everything under `data/` is git-ignored and contains full comment text, IP lines,
hidden submissions, typed transcriptions and the research database. `research/` and `publications.json` are
generated to be public-safe:
- comment text appears only as character offsets;
- free text is scrubbed of e-mail and IP addresses;
- honeypot URLs, lost-link snippets and transcriptions are excluded;
- OCR of the publications is labelled unverified.

Two curated exceptions already existed before this release, and policy for them is unchanged: the 83-nov22
transcript supplied by the owner, and the excerpts marked as such in `publications.json`.

**Review decisions** are stored in `entities.status` and `mentions.status` in `data/research.sqlite`.
Re-running any step never overwrites a decision: unreviewed mentions are rebuilt, and reviewed ones are kept.
Browser decisions are exported as `review.json` and applied with `apply-review`.

---

## 4. Installation and execution

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r mayday_notebook/requirements.txt -r mayday_research/requirements.txt
# OCR engine (system package): macOS  brew install tesseract tesseract-lang
#                              Ubuntu sudo apt install tesseract-ocr tesseract-ocr-all
# Optional: pip install spacy && python -m spacy download en_core_web_sm   (more names)
#           pip install opencv-python-headless                              (visual matches)
#           pip install jsonschema playwright                               (schema test, browser test)

python mayday_notebook/scrape.py                 # once; uses data/raw/ cache afterwards (2 s per request)
python mayday_notebook/audit_archive.py          # audit and private archive
python mayday_notebook/update_public_inventory.py
python -m mayday_research all                    # network: Wayback, scans, Wikidata, Open Library
#   or, without network:
python -m mayday_research local-media            # OCR the scans already in media/
python -m mayday_research offline                # everything else that needs no network, then export
python -m http.server 8000 --bind 127.0.0.1      # open http://127.0.0.1:8000/
```
No API keys or paid services are used. The network services are free and public: archive.org (Wayback
availability), wikidata.org, query.wikidata.org, openlibrary.org, nominatim.openstreetmap.org (fallback only,
limited to 1 request per second), cdnjs (Leaflet), and Esri/OpenStreetMap map tiles.

---

## 5. Testing: what was actually run

Run on 2026-12-17 in the development environment (Python 3.13, Tesseract 5.3.4 with 14 languages but no
Latin or ancient Greek model, OpenCV 5.0, jsonschema, headless Chrome with Playwright). Full output is in
`test-results.txt`.

| Suite | Command | Result |
|---|---|---|
| Existing crawler tests | `python -m unittest discover -s tests` | 3 run, OK |
| Parser and layouts | `cd mayday_notebook && python -m unittest test_scrape test_layouts` | 31 run, OK (5 real-page tests ran against `data/raw/`) |
| Research engine | `PYTHONPATH=mayday_notebook python -m unittest mayday_research.test_research mayday_research.test_engine` | 17 run, OK, 0 skipped |
| Browser smoke test | `LEAFLET_DIR=… python tests/browser_smoke.py data/private-publications.json` | passed: no JS errors; 128 records, 500 entity rows, 376 connections, 98 map rows, research index in reader, 114 names highlighted with private text |
| Clean rebuild | delete `data/research.sqlite` and `research/`, run section 4 offline | reproduced 3,080 comments, 551 entities, 2,650 mentions, 376 connections in 2 min 28 s |

**Not run, and why:**
- **Nothing touched the live site.** maydaymystery.org was unreachable from the environment, so all parsing used the supplied cache.
- **`wayback`, `scans` (download), `link`, `enrich` and `echoes` with real data were not run**, because Wikidata, archive.org and Open Library could not be reached. They are covered by mocked tests (`test_research.py`). Consequences:
  - in the delivered `research-public.json`, people, places and works are not yet linked to Wikidata and have no profiles;
  - no date echoes exist yet;
  - only places with explicit coordinates appear on the map.
- **Map tiles and the Leaflet CDN** were served from local copies or blanked in the browser test. The map's fallback path (CDN unavailable) was exercised by the code path but not screenshotted.
- **spaCy was not installed**; only gazetteer, scripture, coordinate and number recognition was tested on real data.

---

## 6. Data formats and schema changes

- **`publications.json` → `publications[].comments[]`** gains:
  - `role` (`reader`, `webmaster` or `unknown`)
  - `authorKind` (`name`, `pseudonym`, `heading` or `none`)
  - `heading`
  - `isoDate` (normalised; `null` when malformed or implausible)
  - `isReply`, `replyTo`, `words`
  - `reviewFlags` (public-safe subset, without values that could identify anyone)

  Existing fields are unchanged. `sourceAudit.hidden_elements` is now a count, not a list, and gains
  `webmaster_entries`, `headings`, `flagged` and `hidden_submissions`.
- **`data/private-publications.json`** comment objects gain the parser fields in section 1. Pages gain
  `hidden_comments` and `source_html_comments`.
- **`comment-review.csv`** gains columns `webmaster`, `replies`, `undated`, `unattributed`, `headings`,
  `flagged_comments`, `hidden_submissions` and `words_not_captured`. Existing columns are unchanged.
- **`data/research.sqlite`** gains:
  - `attachments.meta`;
  - `entities.alternatives`, `entities.category` and `entities.coord_source` (added automatically by `store._migrate`);
  - new tables `ocr_runs`, `connections`, `visual_matches` and `colour_profiles`.
- **`research/research-public.json`** is new, at version `leitmotiv-research/1`, with the formal schema in
  `research/research-public.schema.json`. Entity kinds: `person`, `place`, `group`, `event`, `work`, `concept`,
  `scripture`, `coordinate`, `number`. Connection classes: `explicit`, `verified`, `machine`, `speculative`.

---

## 7. Known limitations and unresolved issues

- **Wikidata matches are proposals.** Common names such as "Worms", "Phoenix" and "Bach" can match the wrong item. Check the alternatives shown in each profile.
- **Coordinates written like "40.40 N" are ambiguous.** Both the decimal and the degrees-and-minutes readings are shown; neither is chosen.
- **OCR:**
  - the dev environment had no ancient Greek (`grc`) or Latin (`lat`) model, so the Greek in the ads read as noise;
  - installing `tesseract-ocr-grc` and `tesseract-ocr-lat` will improve this;
  - handwriting (81-may1) and very low-resolution scans read poorly.
- **Visual-match detection found no recurring region** among the 30 cached scans (6 publications). The detector is proven on a synthetic test using the real 1983 smiley. It needs the full scan set (`python -m mayday_research scans ocr cross`).
- **Classification is heuristic:**
  - author versus heading (e.g. "Mathematical constants");
  - reply detection;
  - language detection on short passages (some false positives remain among the 515).
- **14 attachment-ownership disagreements** await manual review (`data/attachment-verification.json`).
- **About 25 internal pages** linked from the archive are not in the index and were not crawled (`unlisted-pages.json`).
- **The "Recurring themes" section** above the archive still uses the original hand-curated themes, which were not changed. The machine-detected "Recurring threads" live in the Connections section.
- **Size:** `research-public.json` is about 1.2 MB and `publications.json` about 1.3 MB. Both are fine for Pages, but a full Wikidata enrichment may roughly double the research file.

---

## 8. Migration

1. Merge the files. `index.html` and `publications.json` should be taken whole, not hand-merged.
2. Rebuild the generated files with the network available. This also fills in Wikidata profiles and inferred map locations:
   ```sh
   python mayday_notebook/audit_archive.py
   python mayday_notebook/update_public_inventory.py
   python -m mayday_research all          # or: local-media, then offline
   ```
3. An existing `data/research.sqlite` is upgraded in place on first use. Decisions already recorded are kept.
4. Comment numbers changed on 8 publications (88-may1, 90-mar21, 91-jan16, 91-dec4, 01-dec5, 02-may1,
   03-may1, 06-may1; see COMMENT-AUDIT.md). Browser-stored notes are keyed by publication, not by comment,
   so nothing breaks. Any notes elsewhere that cite those comment numbers should be checked.
5. Commit `research/` (public). Never commit `data/` (it remains git-ignored).

---

## 9. GitHub Pages compatibility

- **Fully static.** No server code. All data is loaded with `fetch()` from same-origin JSON.
- **Third-party resources** are loaded only when needed:
  - Leaflet from cdnjs, when the map section scrolls into view;
  - map tiles from Esri and OpenStreetMap.
- **If those are unavailable**, the map shows a notice and the location list still works; everything else is unaffected.
- **Links:**
  - external links are only opened if they are `http`, `https` or `ftp`;
  - images are only loaded from `research/crops/`, `media/`, or `https` Wikimedia URLs.
- **No `innerHTML` with data.** All text is inserted with `textContent` or DOM nodes.
- **The private archive** is read with a file picker in the user's browser and never uploaded. Review decisions use `localStorage`.
- **Relative paths only**, so the site works under `/mayday-mystery-crawler/`. `.nojekyll` is unchanged.

---

## 10. Acceptance criteria for Asterisk's review

1. All three unit-test commands in section 5 pass on a clean checkout with `data/raw/` restored.
   Without `data/raw/`, the real-page tests skip and everything else passes.
2. `python mayday_notebook/verify_comments.py` reports **at most 5 uncaptured words** and **no `dropped_text`
   issue** other than 89-may1 `vv` and 92-dec2 `92's`.
3. `python mayday_notebook/audit_archive.py` reports **128/128 pages parsed** and **3,080 comment sections**.
   The 5 zero-comment pages are the ones in COMMENT-AUDIT.md.
4. 81-aug24 has 43 comments, 83-nov22 has 54 (#1 by Cynic, 6/16/00), and 22-jun25 has 6. 91-jan16 includes
   repubgirl, and 91-aug28 contains "submit a clue for the January 15th, 2000 delivery".
5. No honeypot (`reachcircuit`, `sulky`) appears in any comment, attachment owned by a comment, `publications.json`,
   or `research-public.json`.
6. `research/research-public.json` validates against the schema, and **contains no comment text** (test
   `test_no_personal_data_or_comment_text_in_public_export`). Free text contains no e-mail or IP address.
7. The site loads with **no JavaScript console errors** (`tests/browser_smoke.py`). Every research section is
   populated, the existing archive, filters, reader, image viewer, notes, daily tracker and private-archive
   import still work, and with the CDN blocked the map degrades to a notice.
8. With network access, `python -m mayday_research link enrich echoes cross export` completes. Profiles,
   inferred locations (green dashed markers) and date echoes (marked `speculative`, with an expected-by-chance
   figure) appear, and no Wikidata match is shown as confirmed until a reviewer confirms it.
9. A decision made in the Review dashboard, exported and applied with `apply-review`, survives
   `python -m mayday_research offline`.

## Integration privacy review

The public inventory masks email-form author labels (first and last local-part
character, masked domain, retained top-level domain) and retains hidden-image
positions and dimensions but withholds their URLs. Original source HTML and
private parsed records retain the full values. These are integration-only
privacy corrections; no original comments were removed.
