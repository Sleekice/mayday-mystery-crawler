"""Extract factual publication metadata from the original May Day index."""
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from pathlib import Path
from datetime import datetime, timezone
import argparse
import json
import re
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from urllib.robotparser import RobotFileParser

INDEX = "http://maydaymystery.org/mayday/texts/index.html"
PUBLICATION = re.compile(r"\d{2}-[a-z]+\d+(?:-\d+)?\.html", re.I)


class IndexParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.entries = []
        self.href = None
        self.parts = []
        self.row = None

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.flush_row()
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.parts = []

    def handle_data(self, data):
        if self.href:
            self.parts.append(data)
        elif self.row:
            self.row["after"] += data

    def handle_endtag(self, tag):
        if tag == "a":
            if self.href and PUBLICATION.fullmatch(self.href):
                self.flush_row()
                label = " ".join("".join(self.parts).split())
                self.row = {"id": self.href.removesuffix(".html"),
                            "date": label, "source": urljoin(INDEX, self.href), "after": ""}
            self.href = None
        if tag in ("li", "ul"):
            self.flush_row()

    def flush_row(self):
        if not self.row:
            return
        row = self.row
        self.row = None
        update = re.search(r"updated:\s*([^\)]+)", row.pop("after"), re.I)
        row["updated"] = update.group(1).strip() if update else None
        row["title"] = row["date"]
        row["summary"] = "Listed in the original archive; individual page not yet retrieved."
        row["themes"] = []
        row["clues"] = []
        row["hypothesis"] = "Not yet analyzed."
        row["evidence"] = "Date and link extracted directly from the original publication index."
        row["sourceStatus"] = "indexed"
        row["sourceImages"] = []
        row["sourceCommentBlocks"] = None
        self.entries.append(row)

    def close(self):
        super().close()
        self.flush_row()


class PageParser(HTMLParser):
    """Read legacy image references and preformatted comment text without executing HTML."""
    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.images = []
        self.documents = []
        self.comments = []
        self.pre = None
        self.bold = None
        self.author = ""
        self.after_submit = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "img" and attrs.get("src"):
            url = urljoin(self.url, attrs["src"])
            if urlsplit(url).hostname in ("maydaymystery.org", "www.maydaymystery.org") and "/offsite/" in urlsplit(url).path:
                if url not in self.images:
                    self.images.append(url)
        if tag == "a":
            href = attrs.get("href", "")
            if "submitclue.php" in href:
                self.after_submit = True
            elif href.lower().endswith(".pdf"):
                url = urljoin(self.url, href)
                if urlsplit(url).hostname in ("maydaymystery.org", "www.maydaymystery.org"):
                    self.documents.append(url)
        if self.after_submit and tag == "b" and self.pre is None:
            self.bold = []
        if self.after_submit and tag == "pre":
            self.pre = []
        if self.pre is not None and tag == "br":
            self.pre.append("\n")

    def handle_data(self, data):
        if self.pre is not None:
            self.pre.append(data)
        elif self.bold is not None:
            self.bold.append(data)

    def handle_endtag(self, tag):
        if tag == "b" and self.bold is not None:
            self.author = "".join(self.bold).strip()
            self.bold = None
        if tag == "pre" and self.pre is not None:
            text = "".join(self.pre)
            if text.strip():
                self.comments.append({"author": self.author, "text": text, "source_url": self.url})
            self.pre = None


def parse_index(html):
    parser = IndexParser()
    parser.feed(html)
    parser.close()
    ids = {row["id"] for row in parser.entries}
    if not parser.entries or len(ids) != len(parser.entries):
        raise ValueError("Missing or duplicate original publication entries")
    return parser.entries

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_archive_index(page_url=INDEX):
    """Fetch a verified original archive URL; do not execute page scripts."""
    parts = urlsplit(page_url)
    if parts.scheme != 'http' or parts.netloc != 'maydaymystery.org' or not parts.path.startswith('/mayday/texts/') or parts.query or parts.fragment:
        raise ValueError('Unexpected archive URL')
    opener = build_opener(NoRedirect())
    agent = "ProjectLeitmotivResearchCrawler/0.3"
    robots_url = "http://maydaymystery.org/robots.txt"
    rp = RobotFileParser()
    try:
        with opener.open(Request(robots_url, headers={"User-Agent": agent}), timeout=25) as response:
            rp.parse(response.read(256_000).decode("utf-8", "replace").splitlines())
    except HTTPError as exc:
        if exc.code == 404:
            rp.parse([])
        elif exc.code == 302 and exc.headers.get("Location") == "http://www.maydaymystery.org/404.html":
            # This exact missing-robots behavior was observed on the original host.
            # Do not follow unknown redirects or evade access controls.
            time.sleep(3)
            with opener.open(Request(exc.headers["Location"], headers={"User-Agent": agent}), timeout=25) as response:
                body = response.read(4096).decode("utf-8", "replace")
                if "404 not found" not in body.lower():
                    raise RuntimeError("Cannot confirm missing robots file")
            rp.parse([])
        else:
            raise
    if not rp.can_fetch(agent, page_url):
        raise RuntimeError("robots.txt disallows the index")
    time.sleep(max(3, rp.crawl_delay(agent) or 0, rp.crawl_delay("*") or 0))
    with opener.open(Request(page_url, headers={"User-Agent": agent}), timeout=25) as response:
        if response.headers.get_content_type() != "text/html":
            raise RuntimeError("Expected HTML index")
        raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise RuntimeError("Index exceeds size limit")
        return raw.decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("html", type=Path, nargs="?", help="Original index HTML downloaded separately")
    ap.add_argument("--fetch-index", action="store_true", help="Retrieve original public index over HTTP")
    ap.add_argument("--output", type=Path, default=Path("publications.json"))
    ap.add_argument("--page", action="append", default=[], metavar="ID=HTML",
                    help="Optional verified publication HTML for media/comment metadata")
    ap.add_argument("--fetch-page", action="append", default=[], metavar="ID", help="Fetch an indexed original publication and save private parsed comments (maximum 10 per run)")
    ap.add_argument("--private-dir", type=Path, default=Path("data/comments"))
    args = ap.parse_args()
    if bool(args.html) == args.fetch_index:
        ap.error("Supply an HTML file or --fetch-index, not both")
    html = fetch_archive_index() if args.fetch_index else args.html.read_text(encoding="utf-8", errors="replace")
    records = parse_index(html)
    by_id = {row["id"]: row for row in records}
    if len(args.fetch_page) > 10:
        ap.error("Fetch at most ten individual publications per run.")
    inputs = [(item.split("=", 1)[0], Path(item.split("=", 1)[1]).read_text(encoding="utf-8", errors="replace")) for item in args.page]
    for key in args.fetch_page:
        if key not in by_id:
            ap.error(f"Unknown publication: {key}")
        inputs.append((key, fetch_archive_index(by_id[key]["source"])))
    for key, page_html in inputs:
        row = by_id[key]
        page = PageParser(row["source"])
        page.feed(page_html)
        if not (page.images or page.documents):
            raise ValueError(f"No source media found: {key}")
        row["sourceStatus"] = "retrieved"
        row["sourceImages"] = page.images
        row["sourceDocuments"] = page.documents
        row["sourceCommentBlocks"] = len(page.comments)
        row["summary"] = f"Original page retrieved; {len(page.images)} image reference(s), {len(page.comments)} source comment block(s)."
        row["evidence"] += " Individual publication HTML retrieved directly over HTTP."
        args.private_dir.mkdir(parents=True, exist_ok=True)
        (args.private_dir / (key + ".json")).write_text(json.dumps({
            "url": row["source"], "images": page.images, "comments": page.comments
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    result = {"source": INDEX, "retrievedAt": datetime.now(timezone.utc).isoformat(),
              "publications": list(reversed(records))}
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f"Indexed {len(records)} original publication URLs; validated {len(inputs)} individual pages")


if __name__ == "__main__":
    main()
