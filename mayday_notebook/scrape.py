"""Scrape every Mayday Mystery publication page, including every reader comment,
into a local SQLite database you can study from a notebook.

    python mayday_notebook/scrape.py            # fetch what's missing, then parse
    python mayday_notebook/scrape.py --offline  # re-parse the cached HTML only
    python mayday_notebook/scrape.py --refresh  # re-download everything

Raw HTML is cached in data/raw/ so you only hit the site once. Parsing is
separate from fetching: when you improve the parser, rerun with --offline.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup, NavigableString, Tag
from bs4 import Comment as HtmlComment

# The site only serves plain HTTP. https:// fails, which is why the old crawler
# reported the site as unavailable.
BASE = "http://maydaymystery.org/mayday/texts/"
INDEX = BASE + "index.html"
HOSTS = {"maydaymystery.org", "www.maydaymystery.org"}
AGENT = "mayday-notebook/1.0 (personal research; polite single-thread crawl)"
PAGE_ID = re.compile(r"^(\d{2})-([a-z]+?)(\d{1,2})(?:-(\d+))?$", re.I)
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "raw"


# ---------------------------------------------------------------- fetching

def decode(raw: bytes) -> str:
    """Old hand-written pages are often Windows-1252, not UTF-8."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


class Fetcher:
    def __init__(self, delay: float):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = AGENT
        self.delay = max(2.0, delay)
        self.robots = None
        self.last = 0.0

    def request(self, url: str):
        for attempt in range(3):
            wait = self.delay - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            try:
                return self.s.get(url, timeout=30, allow_redirects=False)
            except (requests.ConnectionError, requests.Timeout):
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
            finally:
                self.last = time.monotonic()
        raise AssertionError("unreachable")

    def get(self, url: str) -> bytes:
        parts = urlsplit(url)
        if (parts.scheme != "http" or parts.netloc != "maydaymystery.org"
                or not parts.path.startswith("/mayday/texts/")
                or parts.query or parts.fragment):
            raise ValueError(f"unexpected archive URL: {url}")
        if self.robots is None:
            rp = RobotFileParser()
            r = self.request("http://maydaymystery.org/robots.txt")
            if r.status_code == 404:
                rp.parse([])
            elif r.status_code == 302 and r.headers.get("Location") == "http://www.maydaymystery.org/404.html":
                missing = self.request(r.headers["Location"])
                if missing.status_code not in (200, 404) or "404 not found" not in missing.text.lower():
                    raise RuntimeError("cannot confirm missing robots.txt")
                rp.parse([])
            elif r.status_code == 200:
                rp.parse(r.text.splitlines())
            else:
                raise RuntimeError(f"unable to verify robots.txt ({r.status_code})")
            self.robots = rp
            self.delay = max(self.delay, rp.crawl_delay(AGENT) or 0, rp.crawl_delay("*") or 0)
        if not self.robots.can_fetch(AGENT, url):
            raise RuntimeError("robots.txt disallows this page")
        r = self.request(url)
        if r.status_code != 200:
            raise RuntimeError(f"unexpected HTTP status {r.status_code}: {url}")
        if "text/html" not in r.headers.get("Content-Type", "").lower():
            raise RuntimeError("expected HTML")
        if len(r.content) > 5_000_000:
            raise RuntimeError("HTML exceeds size limit")
        if re.search(r"<title>\s*404\b", decode(r.content), re.I) or decode(r.content).strip().lower() == "404 not found":
            raise RuntimeError("source returned a soft 404")
        return r.content


def cached(fetcher: Fetcher | None, url: str, path: Path, refresh: bool) -> str | None:
    if path.exists() and not refresh:
        return decode(path.read_bytes())
    if fetcher is None:
        return None
    raw = fetcher.get(url)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(raw)
    temp.replace(path)
    return decode(raw)


# ---------------------------------------------------------------- index

def page_date(page_id: str) -> date | None:
    m = PAGE_ID.match(page_id)
    if not m:
        return None
    yy, mon, day = int(m[1]), m[2][:3].lower(), int(m[3])
    if mon not in MONTHS:
        return None
    try:
        return date(1900 + yy if yy >= 50 else 2000 + yy, MONTHS[mon], day)
    except ValueError:
        return None


def parse_index(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    pages, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        stem = href.rsplit("/", 1)[-1].removesuffix(".html")
        if not href.endswith(".html") or not PAGE_ID.match(stem) or stem in seen:
            continue
        resolved = urlsplit(urljoin(INDEX, href))
        if (resolved.scheme != "http" or resolved.netloc != "maydaymystery.org"
                or resolved.path != "/mayday/texts/" + stem + ".html"
                or resolved.query or resolved.fragment):
            continue
        seen.add(stem)
        tail = a.next_sibling
        tail = tail if isinstance(tail, NavigableString) else ""
        upd = re.search(r"updated:?\s*([^)]+)\)", str(tail), re.I)
        d = page_date(stem)
        pages.append({
            "id": stem,
            "label": " ".join(a.get_text(" ").split()),
            "date": d.isoformat() if d else None,
            "updated": upd[1].strip() if upd else None,
            "url": urljoin(INDEX, href),
        })
    if not pages:
        raise ValueError("no publication links found in the index; has its layout changed?")
    return pages


# ---------------------------------------------------------------- page parsing

# A comment header is a short line holding a name and a date, in any of the
# forms seen on the site:
#   "Juls: 08.27.2003"   "near a terminal: 11.16.01"   "Fletch 09/01/2012"
DATE_RX = r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})"
HEADER = re.compile(rf"^\s*(?P<author>[^\n]{{0,60}}?)\s*[:,\-]?\s+(?P<date>{DATE_RX})\s*:?\s*$")
DATE_ONLY = re.compile(rf"^\s*(?:[:\-]|\(!\))*\s*(?P<date>{DATE_RX})\s*$")
PRE_NAME = re.compile(r"^\s*([\w][\w ._@\-]{0,45}):\s*$", re.UNICODE)
CLUES_MARKER = re.compile(r"clues?\s+people\s+have\s+sent\s+in\s*:?", re.I)
SUBMIT_MARKER = re.compile(r"submit\s+a\s+clue", re.I)


def norm_date(text: str | None) -> str | None:
    if not text:
        return None
    m = re.search(DATE_RX, text)
    if not m:
        return None
    mo, dy, yr = int(m[1]), int(m[2]), int(m[3])
    if yr < 100:
        yr += 2000 if yr < 50 else 1900
    try:
        return date(yr, mo, dy).isoformat()
    except ValueError:
        return None


@dataclass
class Comment:
    author: str = ""
    date_raw: str = ""
    lines: list[str] = field(default_factory=list)
    signals: set[str] = field(default_factory=set)
    attachments: list[int] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines).strip("\n")


def linearize(nodes, media_positions=None) -> list[tuple[str, str]]:
    """Flatten the comment area into (kind, text) events.

    kinds: 'line' (text outside <pre>), 'pre' (text inside <pre>),
           'bold' (a <b>/<strong> run), 'hr' (a rule, i.e. a hard boundary).
    Keeping <pre> separate matters: we only split on header-looking lines
    outside <pre>, so a date inside a comment body never cuts it in two.
    """
    media_positions = media_positions or {}
    out: list[tuple[str, str]] = []
    buf: list[str] = []

    def flush():
        if buf:
            for ln in "".join(buf).split("\n"):
                out.append(("line", ln))
            buf.clear()

    def walk(n):
        if isinstance(n, NavigableString):
            if isinstance(n, HtmlComment):  # <!-- --> markup, not a reader comment
                return
            buf.append(re.sub(r"\s+", " ", str(n)))
            return
        if not isinstance(n, Tag):
            return
        name = n.name.lower()
        if id(n) in media_positions:
            flush()
            out.append(("attachment", str(media_positions[id(n)])))
            return
        if name in ("script", "style"):
            return
        if name == "hr":
            flush(); out.append(("hr", "")); return
        if name == "br":
            buf.append("\n"); return
        if name == "pre":
            flush()
            # Old HTML sometimes omits a closing </pre>, swallowing dozens
            # of subsequent rules and comment blocks. Preserve those boundaries.
            if n.find(["hr", "pre", "img", "source"]):
                chunk = []
                def flush_pre():
                    if chunk:
                        for ln in "".join(chunk).replace("\r", "").split("\n"):
                            out.append(("pre-boundary", ln))
                        chunk.clear()
                for child in n.children:
                    if isinstance(child, HtmlComment):
                        continue
                    if isinstance(child, Tag) and (child.name in ("hr", "pre", "b", "strong", "img", "source") or child.find(["hr", "pre", "img", "source"])):
                        flush_pre()
                        walk(child)
                    elif isinstance(child, Tag):
                        chunk.append(child.get_text())
                    else:
                        chunk.append(str(child))
                flush_pre()
            else:
                first = True
                for ln in n.get_text().replace("\r", "").split("\n"):
                    if first and ln.strip():
                        match = PRE_NAME.fullmatch(ln)
                        first = False
                        if match:
                            out.append(("pre-author", match[1]))
                            continue
                    out.append(("pre", ln))
            out.append(("line", ""))
            return
        if name in ("b", "strong") and not n.find(["pre", "img", "source"]):
            flush(); out.append(("bold", " ".join(n.get_text(" ").split()))); return
        if name in ("p", "div", "li", "tr", "table", "blockquote", "h1", "h2", "h3", "h4"):
            flush()
            for c in n.children:
                walk(c)
            flush(); out.append(("line", ""))
            return
        for c in n.children:
            walk(c)

    for n in nodes:
        walk(n)
    flush()
    return out


def segment(events: list[tuple[str, str]]) -> list[Comment]:
    comments: list[Comment] = []
    cur: Comment | None = None
    prev_blank = True

    def start(signal: str) -> Comment:
        nonlocal cur
        if cur is not None and (cur.text or cur.author):
            comments.append(cur)
        cur = Comment(signals={signal})
        return cur

    for kind, txt in events:
        if kind == "attachment":
            # Only associate when the parser has an open comment. An image
            # between hard boundaries is deliberately left unassigned.
            if cur is not None and (cur.author or cur.text.strip()):
                cur.attachments.append(int(txt))
            continue
        if kind == "hr":
            if cur is not None and (cur.text or cur.author):
                comments.append(cur)
            cur = None
            prev_blank = True
            continue
        if kind == "pre-author":
            # Only promote a stand-alone name where context supports a new
            # contribution; prose headings inside an existing comment stay text.
            if (len(txt.split()) <= 2 and not any(ch.isdigit() for ch in txt)
                    and (cur is None or (not cur.author and not cur.text.strip(" :"))
                         or cur.author.lower() == "webmaster"
                         or cur.author.casefold() == txt.casefold())):
                start("pre-author").author = txt
                prev_blank = False
                continue
            kind, txt = "pre", txt + ":"
        if kind == "bold":
            if not txt:
                continue
            h = HEADER.match(txt)
            # Short emphasis in an existing webmaster reply is not a new person.
            if cur is not None and cur.author.lower() == "webmaster" and txt.strip() == "OK":
                cur.lines.append(txt)
                prev_blank = False
                continue
            # A bold run is a header when it holds a date, or when it is short
            # and arrives at a boundary (old pages bold only the name).
            if h or (len(txt) <= 60 and (cur is None or prev_blank or not cur.lines)):
                c = start("bold")
                if h:
                    c.author, c.date_raw = h["author"].strip(" :-,"), h["date"]
                else:
                    c.author = txt.strip(" :-,")
                prev_blank = False
                continue
            if cur is None:
                cur = Comment(signals={"text"})
            cur.lines.append(txt)
            prev_blank = False
            continue
        if kind == "line" or (kind == "pre-boundary" and cur is None):
            h = HEADER.match(txt)
            if h and prev_blank and len(h["author"]) <= 60 and not h["author"].lower().startswith(("see", "on ", "in ")):
                c = start("header-line")
                c.author, c.date_raw = h["author"].strip(" :-,"), h["date"]
                prev_blank = False
                continue
        if cur is None:
            if not txt.strip():
                continue
            cur = Comment(signals={"text"})
        # The first line of a comment is often just its date.
        if not cur.lines and not cur.date_raw and DATE_ONLY.match(txt):
            cur.date_raw = DATE_ONLY.match(txt)["date"]
            continue
        if not txt.strip() and (not cur.lines or not cur.lines[-1].strip()):
            prev_blank = True
            continue
        cur.lines.append(txt.rstrip())
        prev_blank = not txt.strip()
    if cur is not None and (cur.text or cur.author):
        comments.append(cur)
    return comments


@dataclass
class ParsedPage:
    id: str
    title: str
    body_text: str
    images: list[str]
    documents: list[str]
    links: list[str]
    comments: list[dict]
    header_like_lines: int  # quality check: how many header lines exist in the area
    image_properties: list[dict] = field(default_factory=list)
    audit: dict = field(default_factory=dict)


def inspect_media(soup, url, media_positions=None):
    """Record source tag attributes and distinguish puzzle scans, comments and navigation."""
    rows = []
    comment_area = False
    for node in (soup.body or soup).descendants:
        if isinstance(node, NavigableString) and not isinstance(node, HtmlComment):
            if CLUES_MARKER.search(str(node)) or SUBMIT_MARKER.search(str(node)):
                comment_area = True
            continue
        if not isinstance(node, Tag):
            continue
        if node.name == "a" and "submitclue.php" in str(node.get("href", "")).lower():
            comment_area = True
        if node.name not in ("img", "source") and not node.has_attr("background"):
            continue
        src = node.get("src") or node.get("background") or ""
        resolved = urljoin(url, src) if src else None
        if resolved and urlsplit(resolved).scheme not in ("http", "https"):
            resolved = None
        role = "comment" if comment_area else "publication"
        if node.has_attr("usemap") or node.has_attr("ismap") or (resolved and "mapclip" in resolved.lower()):
            role = "navigation"
        elif node.has_attr("background") and node.name != "img":
            role = "background"
        parent_link = node.find_parent("a", href=True)
        link = urljoin(url, parent_link["href"]) if parent_link else None
        if link and urlsplit(link).scheme not in ("http", "https"):
            link = None
        position = len(rows)+1
        rows.append({"position": position, "tag": node.name, "url": resolved,
                     "role": role, "attrs": dict(node.attrs), "linked_url": link,
                     "comment_number": None})
        if media_positions is not None and role in ("comment", "publication"):
            media_positions[id(node)] = position
    return rows


def parse_page(page_id: str, url: str, html: str) -> ParsedPage:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    images, documents, links = [], [], []
    for img in soup.find_all("img", src=True):
        u = urljoin(url, img["src"].strip())
        if u not in images:
            images.append(u)
    for a in soup.find_all("a", href=True):
        u = urljoin(url, a["href"].strip())
        if u.lower().endswith(".pdf"):
            documents.append(u)
        elif urlsplit(u).hostname in HOSTS and u not in links:
            links.append(u)

    media_positions = {}
    meta = inspect_media(soup, url, media_positions)
    events = linearize((soup.body or soup).children, media_positions)
    marker = next((i for i, (_, t) in enumerate(events) if CLUES_MARKER.search(t)), None)
    submit = next((i for i, (_, t) in enumerate(events) if SUBMIT_MARKER.search(t)), None)
    cut = marker if marker is not None else submit
    start = None
    # Some newer pages place the submission link after the actual discussion.
    # A dated bold author header followed by preformatted prose identifies the
    # discussion start independently of the placement of the submission link.
    limit = cut if cut is not None else len(events)
    for i, (kind, txt) in enumerate(events[:limit]):
        if kind != "bold":
            continue
        following = next((t.strip() for k,t in events[i+1:min(i+5,limit)] if t.strip() and k != "attachment"), "")
        if (HEADER.match(txt) or DATE_ONLY.match(following)) and any(k.startswith("pre") and t.strip() for k,t in events[i+1:limit]):
            start = i
            break
    if start is not None:
        before, area = events[:start], events[start:]
    elif submit is not None and marker is not None and submit < marker:
        before, area = events[:submit], events[submit+1:]
    elif cut is not None:
        before, area = events[:cut], events[cut+1:]
        rest = (CLUES_MARKER.split(events[cut][1], 1) + [""])[1].lstrip(" :")
        if rest.strip():
            area.insert(0, (events[cut][0], rest))
    else:
        before, area = events, []
    area = [(k,t) for k,t in area if not SUBMIT_MARKER.search(t) and not CLUES_MARKER.search(t)]
    while area and (area[0][0] == "hr" or (area[0][0] == "line" and not area[0][1].strip(" :. !"))):
        area.pop(0)
    # Image roles follow the recovered discussion region, not just the link.
    for k,t in before:
        if k == "attachment":
            meta[int(t)-1]["role"] = "publication"
    for k,t in area:
        if k == "attachment":
            meta[int(t)-1]["role"] = "comment"
    body_text = "\n".join(t for k, t in before if k not in ("hr", "attachment") and t.strip()
                          and not SUBMIT_MARKER.search(t)).strip()
    events = area
    raw = segment(events)
    header_like = sum(1 for k, t in events if k in ("line", "bold") and HEADER.match(t))

    comments = []
    for i, c in enumerate(raw, 1):
        text = c.text
        reply = re.search(r"^\s*re(?:ply)?\s*(?:to)?\s*[:\-]?\s*(.{1,60})$", text.split("\n", 1)[0], re.I)
        comments.append({
            "page_id": page_id,
            "n": i,
            "author": c.author or None,
            "date_raw": c.date_raw or None,
            "date": norm_date(c.date_raw),
            "text": text,
            "words": len(text.split()),
            "is_reply": bool(reply and "reply" in text.split("\n", 1)[0].lower()),
            "split_by": ",".join(sorted(c.signals)),
            "attachment_positions": c.attachments,
        })
        for position in c.attachments:
            meta[position-1]["comment_number"] = i
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    audit = {"comment_marker": cut is not None,
             "discussion_before_marker": start is not None,
             "pre_tags": len(soup.find_all("pre")),
             "horizontal_rules": len(soup.find_all("hr")),
             "unattributed": sum(not c["author"] for c in comments),
             "undated": sum(not c["date"] for c in comments),
             "header_candidates": header_like,
             "unassigned_comment_images": sum(m["role"] == "comment" and m["comment_number"] is None for m in meta)}
    return ParsedPage(page_id, title, body_text, images, documents, links, comments, header_like, meta, audit)


# ---------------------------------------------------------------- cross references

MONTH_NAMES = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
MENTION = re.compile(MONTH_NAMES + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+'?(\d{2,4})\b", re.I)
ID_MENTION = re.compile(r"\b(\d{2}-[a-z]{3,5}\d{1,2}(?:-\d)?)\b", re.I)


def find_refs(text: str, by_date: dict[str, list[str]], ids: set[str]) -> set[str]:
    hits = set()
    for m in MENTION.finditer(text):
        y = int(m[3])
        y = y + (2000 if y < 50 else 1900) if y < 100 else y
        try:
            d = date(y, MONTHS[m[1][:3].lower()], int(m[2])).isoformat()
        except ValueError:
            continue
        hits.update(by_date.get(d, []))
    for m in ID_MENTION.finditer(text):
        if m[1].lower() in ids:
            hits.add(m[1].lower())
    return hits


# ---------------------------------------------------------------- storage

SCHEMA = """
DROP TABLE IF EXISTS pages; DROP TABLE IF EXISTS comments; DROP TABLE IF EXISTS images;
DROP TABLE IF EXISTS refs; DROP TABLE IF EXISTS comments_fts;
CREATE TABLE pages (id TEXT PRIMARY KEY, label TEXT, date TEXT, updated TEXT, url TEXT,
                    title TEXT, body_text TEXT, n_comments INTEGER, n_images INTEGER,
                    documents TEXT, parse_warning TEXT);
CREATE TABLE comments (page_id TEXT, n INTEGER, author TEXT, date_raw TEXT, date TEXT,
                       text TEXT, words INTEGER, is_reply INTEGER, split_by TEXT,
                       PRIMARY KEY (page_id, n));
CREATE TABLE images (page_id TEXT, n INTEGER, url TEXT, role TEXT, comment_number INTEGER);
CREATE TABLE refs (src_page TEXT, src_comment INTEGER, dst_page TEXT);
CREATE VIRTUAL TABLE comments_fts USING fts5(page_id UNINDEXED, n UNINDEXED, author, text);
"""


def save(pages: list[dict], parsed: dict[str, ParsedPage]) -> None:
    DATA.mkdir(exist_ok=True)
    db = sqlite3.connect(DATA / "mayday.sqlite")
    db.executescript(SCHEMA)
    by_date: dict[str, list[str]] = {}
    for p in pages:
        if p["date"]:
            by_date.setdefault(p["date"], []).append(p["id"])
    ids = {p["id"].lower() for p in pages}
    all_comments = []
    for p in pages:
        pp = parsed.get(p["id"])
        warn = None
        if pp is None:
            warn = "not fetched"
        elif pp.header_like_lines > len(pp.comments):
            warn = f"{pp.header_like_lines} header-like lines but {len(pp.comments)} comments"
        db.execute("INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            p["id"], p["label"], p["date"], p["updated"], p["url"],
            pp.title if pp else None, pp.body_text if pp else None,
            len(pp.comments) if pp else None, len(pp.images) if pp else None,
            json.dumps(pp.documents) if pp else None, warn))
        if pp is None:
            continue
        for m in pp.image_properties:
            if m["url"]:
                db.execute("INSERT INTO images VALUES (?,?,?,?,?)", (p["id"], m["position"], m["url"], m["role"], m["comment_number"]))
        for c in pp.comments:
            db.execute("INSERT INTO comments VALUES (?,?,?,?,?,?,?,?,?)", (
                c["page_id"], c["n"], c["author"], c["date_raw"], c["date"],
                c["text"], c["words"], int(c["is_reply"]), c["split_by"]))
            db.execute("INSERT INTO comments_fts VALUES (?,?,?,?)",
                       (c["page_id"], c["n"], c["author"] or "", c["text"]))
            for dst in find_refs(c["text"], by_date, ids):
                if dst != p["id"]:
                    db.execute("INSERT INTO refs VALUES (?,?,?)", (p["id"], c["n"], dst))
            all_comments.append(c)
    db.commit()
    db.close()
    with open(DATA / "comments.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(all_comments[0].keys()) if all_comments else ["page_id"])
        w.writeheader()
        w.writerows(all_comments)
    with open(DATA / "pages.jsonl", "w", encoding="utf-8") as f:
        for p in pages:
            pp = parsed.get(p["id"])
            f.write(json.dumps({**p, **(asdict(pp) if pp else {})}, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="parse cached HTML only; no network")
    ap.add_argument("--refresh", action="store_true", help="re-download pages already cached")
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between requests (default 2)")
    ap.add_argument("--only", nargs="*", help="limit to these page ids, e.g. 81-may1 83-nov22")
    args = ap.parse_args(argv)

    fetcher = None if args.offline else Fetcher(args.delay)
    index_html = cached(fetcher, INDEX, RAW / "index.html", args.refresh)
    if index_html is None:
        print("No cached index. Run once without --offline.", file=sys.stderr)
        return 1
    pages = parse_index(index_html)
    unknown = set(args.only or []) - {p["id"] for p in pages}
    if unknown:
        ap.error(f"unknown publication IDs: {', '.join(sorted(unknown))}")
    todo = pages
    print(f"{len(pages)} publications in the index; processing {len(todo)}")

    parsed: dict[str, ParsedPage] = {}
    failures = []
    for i, p in enumerate(todo, 1):
        try:
            selected = not args.only or p["id"] in args.only
            html = cached(fetcher if selected else None, p["url"],
                          RAW / f"{p['id']}.html", args.refresh and selected)
        except Exception as e:  # keep going; report at the end
            failures.append((p["id"], repr(e)))
            print(f"  [{i}/{len(todo)}] {p['id']}: FAILED {e}")
            continue
        if html is None:
            print(f"  [{i}/{len(todo)}] {p['id']}: not cached (skipped in --offline mode)")
            continue
        try:
            pp = parse_page(p["id"], p["url"], html)
        except Exception as e:
            failures.append((p["id"], repr(e)))
            print(f"  [{i}/{len(todo)}] {p['id']}: PARSE FAILED {e}")
            continue
        parsed[p["id"]] = pp
        flag = "  <- check" if pp.header_like_lines > len(pp.comments) else ""
        print(f"  [{i}/{len(todo)}] {p['id']}: {len(pp.comments)} comments, {len(pp.images)} images{flag}")

    save(pages, parsed)
    total = sum(len(pp.comments) for pp in parsed.values())
    print(f"\nSaved {len(parsed)} pages and {total} comments to {DATA/'mayday.sqlite'}")
    print(f"Also wrote {DATA/'comments.csv'} and {DATA/'pages.jsonl'}")
    if failures:
        print(f"{len(failures)} pages failed; rerun to retry just those (cached pages are skipped):")
        for pid, err in failures:
            print("  ", pid, err)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
