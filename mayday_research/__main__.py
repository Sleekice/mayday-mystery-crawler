"""python -m mayday_research <steps...>

Steps (run in this order the first time, or just use "all"):
  attachments   links, images, hidden links and lost links inside each comment
  wayback       find archived copies of dead attachment links     (network)
  scans         download every publication scan                   (network)
  ocr           read the scans with Tesseract, with word positions
  languages     tag the language of comments and foreign passages
  entities      find people, places, groups, events, works, Bible references
  link          match them to Wikidata                            (network)
  enrich        life facts, places, works, inventions, books      (network)
  echoes        publication dates that match historical dates
  cross         connections between publications (explicit, machine, speculative)
  build         write data/explorer/index.html (private local explorer)
  export        write research/research-public.json for the public website
  verify        check attachment ownership against the raw HTML

  all           everything above
  offline       everything that needs no network (re-parse, entities, echoes, cross, build, export)
  local-media   register scans already cached in media/ (no download), then OCR them
  apply-review FILE   import decisions exported from the explorer's Review tab

Run python mayday_notebook/scrape.py first so data/raw/ has the pages.
"""
import sys

from . import attachments, scans, entities, wikidata, explorer, cross, export_public, verify_attachments
from .store import connect, Http, load_pages, RAW

ORDER = ["attachments", "wayback", "scans", "ocr", "languages", "entities", "link", "enrich", "echoes", "cross",
         "verify", "build", "export"]
OFFLINE = ["attachments", "languages", "entities", "echoes", "cross", "verify", "build", "export"]


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    db = connect()
    if argv[0] == "apply-review":
        entities.apply_review(argv[1], db)
        return 0
    if argv == ["local-media"]:
        argv = ["local-media", "ocr"]
    steps = ORDER if argv == ["all"] else OFFLINE if argv == ["offline"] else argv
    bad = [s for s in steps if s not in ORDER + ["local-media"]]
    if bad:
        print("unknown step(s):", ", ".join(bad)); print(__doc__); return 2
    if not (RAW / "index.html").exists():
        print("data/raw/index.html is missing. Run: python mayday_notebook/scrape.py"); return 1
    http = Http(db, offline=argv == ["offline"])
    pages = load_pages()
    print(f"{len(pages)} cached publications")
    for s in steps:
        if s == "local-media": scans.register_local_media(db)
        elif s == "attachments": attachments.run(db, pages)
        elif s == "wayback": attachments.wayback(db, http)
        elif s == "scans":
            scans.register_local_media(db)
            scans.download(db, http, pages)
        elif s == "ocr":
            try:
                scans.ocr(db)
            except Exception as e:  # usually: Tesseract isn't installed
                print(f"ocr skipped: {e}\n  (install Tesseract; see mayday_research/scans.py)")
        elif s == "languages": scans.comment_languages(db, pages)
        elif s == "entities": entities.run(db, pages)
        elif s == "link": wikidata.link(db, http)
        elif s == "enrich": wikidata.enrich(db, http)
        elif s == "echoes": wikidata.echoes(db)
        elif s == "cross": cross.run(db, pages)
        elif s == "verify": verify_attachments.run(db, pages)
        elif s == "build": explorer.build(db, pages)
        elif s == "export": export_public.build(db, pages)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
