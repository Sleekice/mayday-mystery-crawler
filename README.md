# LEITMOTIV — May Day Mystery Research Archive
Developed by **Sleekice × ChatGPT**.

An independent, evidence-first research project. Version 0.1 is a static website featuring a small, explicitly provisional publication index, theme filters, search, private browser-local research notes, and a ten-a-day review tracker. It is not affiliated with the original archive.

## Website
Open `index.html` in a browser. For a public GitHub Pages deployment, go to Settings → Pages, choose Deploy from a branch, select main and /(root), and Save. The expected address is https://sleekice.github.io/mayday-mystery-crawler/ after Pages publishes.

The site contains only original research summaries and source links; full source scans are not republished. The June 2024 item is the most recent **indexed** item, not a claim about the original site's latest publication. Notes are local to your browser, and the daily goal is a tracker rather than an automated schedule.

## Crawler
The initial Python crawler builds a bounded local index of titles, publication links and image URLs while checking robots.txt. It does not download or republish images. Review site terms before use.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python crawler.py --limit 10
```

The website's current sample data resides in index.html; crawler output will be integrated in a subsequent version. The live crawl has not yet been verified; redirects are deliberately not followed.

## Design
White, ink black and solid gold, with muted red, green and blue theme accents. No gradients. Preserve original source color values separately in future extraction work.

## Roadmap
- v0.1: initial working index and research interface.
- v0.2: verify crawl, publication dates and source links; serialize searchable data.
- Future: translations, recurring symbols, evidence-graded hypotheses and knowledge graph.
