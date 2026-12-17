# LEITMOTIV — May Day Mystery Research Archive
Developed by **Sleekice × ChatGPT**.

An independent, evidence-first research project. Version 0.4 is a static website featuring the 128 publication entries found in the original index, theme filters, search, private browser-local research notes, and a ten-a-day review tracker. It is not affiliated with the original archive.

## Website
Open `index.html` in a browser. For a public GitHub Pages deployment, go to Settings → Pages, choose Deploy from a branch, select main and /(root), and Save. The expected address is https://sleekice.github.io/mayday-mystery-crawler/ after Pages publishes.

The public site contains original research summaries and source links, plus a clearly attributed user-reported comment paraphrase; full source scans and comment threads are not republished. The publication view includes an image gallery, image viewer, source comments and private imports. To add images or source comments, open a publication and expand **Private import**. Images are kept in IndexedDB, comments and notes in localStorage. They never leave the browser; clearing browser data removes them. The four retrieved publications now have 18 optimized WebP gallery images, cached from the original HTTP source for HTTPS delivery. Image-level source URLs and original publication links are retained. The project's image-use permission is based on the user's representation; the source's licensing terms have not been independently verified. Additional publication images are still pending. The June 2024 item is the most recent **indexed** item, not a claim about the original site's latest publication. Notes are local to your browser, and the daily goal is a tracker rather than an automated schedule.

## Crawler
The Python crawler builds a bounded local index of titles, publication links, ordered image references and source-comment containers while checking robots.txt. The original page is currently reported unavailable (404); redirects and missing pages are recorded. Comment detection uses configurable CSS selectors and has not been confirmed on the original website. Review site terms before use.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python crawler.py --limit 10
```

For one permitted source publication, run `python crawler.py --start URL --limit 1 --download-images` (replace URL with the real archive URL). Optional image downloading is local only, limited to 25 files per run, 20 MB per file, same origin and robots permissions. `data/` is ignored by Git. Open the publication on the website to privately import its downloaded image files and single-record JSON. Use `--comment-selector` to supply a verified CSS selector when the source markup is available. The live crawl remains unverified; redirects are deliberately not followed.

## Design
White, ink black and solid gold, with muted red, green and blue theme accents. No gradients. Preserve original source color values separately in future extraction work.

## Roadmap
- v0.1: initial working index and research interface.
- v0.2: image gallery and private source-comment imports; crawler captures image metadata, comment candidates and source failures. Next: verify the live source and publication dates.
- Future: translations, recurring symbols, evidence-graded hypotheses and knowledge graph.

## Source-index milestone (v0.3)

The original HTTP index returned 200 OK on December 17, 2026. `publications.json` contains the 128 original URLs and date labels (including the second December 5, 1990 entry and the latest December 6, 2026 publication). Three individual pages were fetched and parsed; other entries are index-only. No screenshot-derived metadata is used. The legacy page parser counts nonempty preformatted comment blocks, not unique contributors. Public comment excerpts are labeled; private raw extraction is kept outside Git.

To reproduce the index locally: `python3 index_archive.py --fetch-index --output data/publications.json`. Alternatively pass a previously saved index HTML file. To parse an individual page HTML you have saved locally, pass `--page 81-may1=/path/to/page.html`; private JSON records are created under `data/comments/`. The website reads the curated public `publications.json` after deployment. Do not overwrite that public manifest with unreviewed raw content.

## v0.4 image viewer
Click a thumbnail to open its image within the site. Use previous/next or the keyboard arrows and Zoom in/Fit to page. Original links sit below the gallery. Images are resized to at most 1800×2400 pixels for web delivery; the upstream originals remain available via the source references. No image files are available yet for the 124 index-only publications.

### November 22, 1983 comment review
All 54 nonempty original comment sections were detected by parsing source horizontal-rule boundaries and aligned to the user-supplied transcript (99.89% word alignment). The publication view displays searchable, expandable comment cards in source order; the archive preview highlights the first comment. Original text is kept as text, not injected as HTML. Other retrieved publications still use limited public comment excerpts; full text can be privately imported.

## Local research notebook (experimental)

The new [Mayday notebook](mayday_notebook/README.md) is a separate, local-first crawler and Jupyter workspace contributed by Sleekice with Claude's assistance and integrated by ChatGPT. It discovers the entire source index, caches raw HTML, extracts comments into SQLite/FTS, and supports cross-reference analysis and private notes. The public website manifest is unchanged. A real-source pilot on December 17, 2026 indexed 128 entries, processed four pages (135 parsed comment sections), and recovered all 54 sections on November 22, 1983. Counts and metadata remain subject to further source review. Clear notebook outputs before committing; raw research data is ignored by Git.

## v0.5 — publication reading desk
Open a publication by its title, date, image preview, or View publication button.
The left column shows the original scan(s), page navigation and source
properties; the right column contains the discussion. Small screens stack the
two panels. The original link remains underneath the scan.

The audit captures each image tag's attributes, source URL, linked image URL,
and role (publication, comment, navigation, or background). Cached images have
measured dimensions and source checksums when available. The source has legacy
hand-written HTML, not a confirmed WordPress comment API; the clue submission
endpoint is recorded but is never invoked.

Local research workflow (full comment text stays in the ignored data directory):
```sh
pip install -r mayday_notebook/requirements.txt
python mayday_notebook/scrape.py
python mayday_notebook/audit_archive.py
python -m http.server 8000 --bind 127.0.0.1
```
Open http://127.0.0.1:8000/ and select any cached publication. The local viewer
loads the full private comment dataset automatically. On public GitHub Pages,
the source index includes detected comment metadata, supplied screenshot
transcriptions, and reviewed excerpts; it is not a wholesale copy of the
original site's comment bodies. Only selected scans are cached in the public
gallery; other source references are listed under the publication. Use
`python mayday_notebook/update_public_inventory.py` to prepare a reviewed
public metadata refresh after further crawling.

## v0.6 — archive-wide discussion audit

All 128 indexed pages were fetched from the source over HTTP on December 17,
2026. The offline parser detects 3,081 provisional discussion sections. It
handles comment headers before or after the clue-submission link and preserves
image occurrence positions, even when the same URL appears multiple times.
Four discussion images have uncertain ownership and are listed separately.
The public archive has a comment review filter for zero detected, positive,
not retrieved, parse failures, and unassigned attachments. Counts are heuristic,
not manually verified totals. Use the zero-comment filter to check these pages
against the source:

- 21-may01
- 23-jun25
- 25-may1
- 26-may1
- 26-dec6

Each comment's attached images or source references appear directly below it
in the common publication reader. All comment cards are expanded by default.
Existing cached images can be enlarged in place; noncached references retain
their source links. The original HTTP host may prevent display on HTTPS Pages.

For full-text study, run the local crawler and audit commands above, then
either open the local viewer or select `data/private-publications.json` using
the archive's **Load private full-text archive** control on GitHub Pages.
This loads the entire dataset in the current browser session, with no upload
and no permanent storage of the imported dataset. The raw HTML, comment
bodies, SQLite, and private JSON remain ignored by Git. To independently
review every page's status and flags, open `data/comment-review.csv`.

## v0.7 — research engine and frontend integration

The public site now has five research sections next to the archive: **Geographic research** (satellite map;
coordinates written in the sources are distinguished from places inferred from names, and ambiguous
coordinates show both readings), **People, places and ideas** (profiles with other possible
identifications), **Cross-publication connections** (every connection labelled explicit, verified,
machine-detected or speculative; date coincidences carry how often chance alone produces them), an **OCR
explorer** (machine OCR, always marked unverified) and a **Research review dashboard**. Inside the reader,
every comment shows its own links and files, the names and places it mentions, and parser review flags.

The comment parser was audited against all 128 cached pages: every visible source word is now captured
(5 of 331,106 not, all explained), several boundary defects were fixed, 116 authors were recovered from the
old submission form's `name=` field, an anti-spam honeypot that had been treated as comment content was
identified, and submissions the webmaster hid inside HTML comments are kept privately. Details:
`docs/release-0.7/COMMENT-AUDIT.md`; release notes, schema, tests and acceptance criteria:
`docs/release-0.7/RELEASE.md`.

```sh
python mayday_notebook/audit_archive.py && python mayday_notebook/update_public_inventory.py
python -m mayday_research all        # or, without network: local-media, then offline
```


## v0.7.1 — gallery and public discussion previews

The publication reader uses a responsive, clickable image grid, with a source
link beneath each tile. Source-linked WebP research thumbnails are fetched only
from the original host (navigation/honeypot images are excluded); originals
remain in `data/gallery-originals/`. The static thumbnail packs are loaded on
demand, and unavailable previews keep their original source link.

Run `python mayday_notebook/cache_gallery.py` to rebuild missing previews, and
`python mayday_notebook/public_discussion.py` after refreshing
`data/private-publications.json`. The discussion preview file contains bounded
short excerpts (at most ten words for non-curated comments) and public research
references, not the full private corpus. Existing curated transcripts and
paraphrases remain unchanged. Private archive import still replaces previews
with complete research text on the local device.
