# LEITMOTIV — May Day Mystery Research Archive
Developed by **Sleekice × ChatGPT**.

An independent, evidence-first research project. Version 0.2 is a static website featuring a small, explicitly provisional publication index, theme filters, search, private browser-local research notes, and a ten-a-day review tracker. It is not affiliated with the original archive.

## Website
Open `index.html` in a browser. For a public GitHub Pages deployment, go to Settings → Pages, choose Deploy from a branch, select main and /(root), and Save. The expected address is https://sleekice.github.io/mayday-mystery-crawler/ after Pages publishes.

The public site contains original research summaries and source links, plus a clearly attributed user-reported comment paraphrase; full source scans and comment threads are not republished. The publication view includes an image gallery, image viewer, source comments and private imports. To add images or source comments, open a publication and expand **Private import**. Images are kept in IndexedDB, comments and notes in localStorage. They never leave the browser; clearing browser data removes them. Publicly approved images can be added to the publication's images array with a URL and caption. The June 2024 item is the most recent **indexed** item, not a claim about the original site's latest publication. Notes are local to your browser, and the daily goal is a tracker rather than an automated schedule.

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
