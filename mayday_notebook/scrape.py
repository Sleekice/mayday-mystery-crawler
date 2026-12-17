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
DATE_ONLY = re.compile(rf"^\s*(?:[:\-]|\(\s*!+\s*\))*\s*(?P<date>{DATE_RX})\s*[:\-\u2013]*\s*$")
# A malformed date as typed ("10/123/2019"): kept as written, never normalised
LOOSE_DATE = re.compile(r"^\s*(?:\(\s*!+\s*\))?\s*(?P<date>\d{1,3}[./-]\d{1,3}[./-]\d{2,4})\s*$")
# Text before a bold run that still lets the bold start a line (lead-ins, a date, broken-tag debris)
LINE_START_DEBRIS = re.compile(r"\s*(?:from|by|name\s*:)?\s*|\s*\W{0,4}\s*|\s*\w{0,3}>\s*"
                               r"|\s*IP\s*:\s*(?:\d{1,3}\.){3}\d{1,3}\s*", re.I)
# The submission form's own output: "Name: Cythère  12/17/2011" (always a new submission)
NAME_FORM = re.compile(rf"^\s*Name\s*:\s*(?P<author>\S.{{0,40}}?)\s+(?P<date>{DATE_RX})\s*$", re.I)
IP_LINE = re.compile(r"^\s*IP\s*:\s*(?:\d{1,3}\.){3}\d{1,3}\s*$", re.I)
PRE_NAME = re.compile(r"^\s*([\w][\w ._@\-]{0,45}):\s*$", re.UNICODE)
CLUES_MARKER = re.compile(r"clues?\s+people\s+have\s+sent\s+in\s*:?", re.I)
SUBMIT_MARKER = re.compile(r"submit\s+a\s+clue", re.I)
# A line that is *only* navigation. Comment text that happens to say "submit a clue" is kept.
NAV_LINE = re.compile(r"^\W*(?:click\s+here\s+to\s+)?submit\s+a\s+clue(?:\s+for\s+this\s+page)?\W*$"
                      r"|^\W*(?:what\s+people\s+have\s+submit+ed\s+for\s+this\s+page|clues?\s+people\s+have\s+sent\s+in(?:\s+for\s+this\s+page)?)\W*$", re.I)
# Header inside a <pre> that holds several submissions ("near a terminal: 06.26.02" then "clue: ...")
SUBMISSION_START = re.compile(r"^\s*(?:clue|comments?)\s*[:=]", re.I)
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
IP_RX = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
WEBMASTER_NAMES = {"webmaster", "the webmaster", "from the webmaster", "bhance", "hance", "bh", "b. hance", "bill hance", "bh."}
NOT_NAMES = {"ok", "note", "update", "clue", "comments", "comment", "ps", "p.s", "re", "nb", "edit", "added",
             "correction", "hint", "answer", "question", "yes", "no", "see", "also", "more", "supra", "????"}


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
    header_raw: str = ""     # the header exactly as written in the source
    ip_line: str = ""        # "IP: n.n.n.n" printed above some submissions (private data)

    @property
    def text(self) -> str:
        return "\n".join(self.lines).strip("\n")


def linearize(nodes, media_positions=None, hidden_log=None) -> list[tuple[str, str]]:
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
        if HIDDEN_STYLE.search(n.get("style", "") or "") or n.has_attr("hidden"):
            # Invisible to readers (e.g. anti-spam honeypot links). Logged for the audit, never comment text.
            if hidden_log is not None:
                link = n if n.name == "a" else n.find("a", href=True)
                hidden_log.append({"tag": n.name, "text": n.get_text(" ", strip=True)[:200],
                                   "href": link.get("href") if link is not None else None})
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
                    if isinstance(child, Tag) and (HIDDEN_STYLE.search(child.get("style", "") or "") or child.has_attr("hidden")):
                        flush_pre()
                        walk(child)          # walk() logs it as hidden and emits nothing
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
                lines = n.get_text().replace("\r", "").split("\n")
                for i, ln in enumerate(lines):
                    if first and ln.strip():
                        match = PRE_NAME.fullmatch(ln)
                        first = False
                        if match:
                            out.append(("pre-author", match[1]))
                            continue
                    h = HEADER.match(ln)
                    earlier_text = any(x.strip() for x in lines[:i])
                    if (h and earlier_text and len(h["author"].strip()) <= 40 and _name_like(h["author"].strip(" :-,"))
                            and not ln.lstrip().startswith((">", "-", "*"))):
                        nxt = next((x for x in lines[i + 1:] if x.strip()), "")
                        if SUBMISSION_START.match(nxt):
                            out.append(("pre-header", ln))
                            continue
                    out.append(("pre", ln))
            out.append(("line", ""))
            return
        if name in ("td", "th"):
            for c in n.children:
                walk(c)
            buf.append("\t")      # keep table cells apart ("Date", "Time" not "DateTime")
            return
        if name in ("b", "strong") and not n.find(["pre", "img", "source"]):
            line_so_far = "".join(buf).split("\n")[-1]
            if (line_so_far.strip() and not DATE_ONLY.match(line_so_far)
                    and not LINE_START_DEBRIS.fullmatch(line_so_far)):
                # Bold in the middle of a sentence ("<b>V</b>alley <b>N</b>ational") is emphasis, kept inline
                buf.append(re.sub(r"\s+", " ", n.get_text()))
                return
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


def _submission_shape(events, i):
    """True when the bold run at i is followed by an optional date line and then a <pre> body:
    the site's own submission format (<b>name</b> date<br><pre>text</pre>)."""
    seen_date = False
    for kind, txt in events[i + 1:i + 8]:
        if kind in ("line", "pre-boundary") and not txt.strip():
            continue
        if kind == "line" and (DATE_ONLY.match(txt) or LOOSE_DATE.match(txt)) and not seen_date:
            seen_date = True
            continue
        return kind in ("pre", "pre-author", "pre-header")
    return False


def segment(events: list[tuple[str, str]]) -> list[Comment]:
    comments: list[Comment] = []
    cur: Comment | None = None
    prev_blank = True

    def start(signal: str) -> Comment:
        nonlocal cur
        carried, carried_ip, debris = None, None, ""
        if (cur is not None and not cur.author and not cur.date_raw and cur.text.strip()
                and len(cur.text.strip()) <= 6 and LINE_START_DEBRIS.fullmatch(cur.text.strip())):
            debris = cur.text.strip()       # broken-tag leftovers like "hr>" before a header
        elif cur is not None and cur.date_raw and not cur.author and not cur.text.strip():
            carried = cur.date_raw          # a lone date line just before this header belongs to it
        elif cur is not None and not cur.author and cur.text.strip() and IP_LINE.match(cur.text.strip()):
            carried_ip = cur.text.strip()   # the site printed the submitter's IP above some headers
        elif cur is not None and (cur.text or cur.author):
            comments.append(cur)
        cur = Comment(signals={signal})
        if carried:
            cur.date_raw = carried
            cur.signals.add("date-before-header")
        if carried_ip:
            cur.ip_line = carried_ip
            cur.signals.add("ip-before-header")
        if debris:
            cur.signals.add("debris:" + debris)
        return cur

    def set_author(c, raw, whole=None):
        c.header_raw = whole if whole is not None else raw
        debris = next((x[7:] for x in c.signals if x.startswith("debris:")), "")
        if debris:
            c.header_raw = debris + " " + c.header_raw
        a = re.sub(r"^\s*name\s*:\s*", "", raw, flags=re.I).strip(" :-,")
        m = re.match(r"^from\s+(?!the\s+webmaster)(.{1,40})$", a, re.I)
        if m and len(m[1].split()) <= 3:
            a = m[1].strip(" :-,")
            c.signals.add("from-prefix")
        c.author = a

    for idx, (kind, txt) in enumerate(events):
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
        if kind == "pre-header":
            h = HEADER.match(txt)
            c = start("pre-header")
            set_author(c, h["author"], txt.strip())
            c.date_raw = h["date"]
            prev_blank = False
            continue
        if kind == "pre-author":
            # Only promote a stand-alone name where context supports a new
            # contribution; prose headings inside an existing comment stay text.
            if (len(txt.split()) <= 2 and not any(ch.isdigit() for ch in txt)
                    and (cur is None or (not cur.author and not cur.text.strip(" :"))
                         or cur.author.lower() == "webmaster"
                         or cur.author.casefold() == txt.casefold())):
                c = start("pre-author"); c.author = txt; c.header_raw = txt + ":"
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
            d = DATE_ONLY.match(txt)
            if d:   # a bold date with no name
                if cur is not None and cur.author and not cur.date_raw and not cur.text.strip():
                    cur.date_raw = d["date"]
                else:
                    start("bold-date").date_raw = d["date"]
                prev_blank = False
                continue
            prev = events[idx - 1] if idx else ("hr", "")
            # Is this bold run at the start of a line (or preceded only by a date)?
            lead_in = prev[0] == "line" and re.fullmatch(r"\s*(?:from|by|name\s*:)\s*", prev[1], re.I)
            at_line_start = bool(lead_in) or not (prev[0] == "line" and prev[1].strip() and not DATE_ONLY.match(prev[1])
                                                  and not LINE_START_DEBRIS.fullmatch(prev[1]))
            shaped = at_line_start and len(txt) <= 150 and _submission_shape(events, idx)
            if (cur is not None and cur.date_raw and not cur.author and not cur.text.strip()
                    and not shaped and not h):
                # "10/8/00 - <b>yeah, right</b> - like I have..." : emphasis inside a dated note
                cur.lines.append(txt)
                prev_blank = False
                continue
            # A bold run is a header when it holds a date, when it introduces a <pre> body
            # (the submission format), or when it is short and arrives at a boundary.
            if at_line_start and (h or shaped or (len(txt) <= 60 and (cur is None or prev_blank or not cur.lines))):
                prefix = ""
                if lead_in and cur is not None and cur.lines and re.fullmatch(r"\s*(?:from|by|name\s*:)\s*", cur.lines[-1], re.I):
                    prefix = cur.lines.pop().strip() + " "      # "From <b>repubgirl:</b>" belongs to the header
                c = start("bold")
                if shaped:
                    c.signals.add("submission-shape")
                if h:
                    set_author(c, h["author"], prefix + txt)
                    c.date_raw = h["date"]
                else:
                    set_author(c, txt, (prefix + txt) if prefix else None)
                prev_blank = False
                continue
            if cur is None:
                cur = Comment(signals={"text"})
            cur.lines.append(txt)
            prev_blank = False
            continue
        if kind in ("line", "pre", "pre-boundary"):
            nf = NAME_FORM.match(txt)
            if nf:
                c = start("name-form")
                set_author(c, nf["author"], txt.strip())
                c.date_raw = nf["date"]
                prev_blank = False
                continue
        if kind == "line" or (kind == "pre-boundary" and cur is None):
            h = HEADER.match(txt)
            if h and prev_blank and len(h["author"]) <= 60 and not h["author"].lower().startswith(("see", "on ", "in ")):
                c = start("header-line")
                c.author, c.date_raw = h["author"].strip(" :-,"), h["date"]
                c.header_raw = txt.strip()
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
        if not cur.lines and not cur.date_raw and cur.author and LOOSE_DATE.match(txt):
            cur.date_raw = LOOSE_DATE.match(txt)["date"]      # malformed; flagged later as unparsed
            continue
        # "<b>03.22.2006</b> dthomasson (multiple emails)": a bold date followed by the name
        if (not cur.lines and not cur.author and cur.date_raw and "bold-date" in cur.signals
                and txt.strip() and len(txt.strip()) <= 40):
            set_author(cur, txt, txt.strip())
            cur.signals.add("name-after-date")
            continue
        if not txt.strip() and (not cur.lines or not cur.lines[-1].strip()):
            prev_blank = True
            continue
        cur.lines.append(txt.rstrip())
        prev_blank = not txt.strip()
    if cur is not None and (cur.text or cur.author):
        comments.append(cur)
    return comments


SIGNATURE = re.compile(r"^\s*(?:-{1,2}|~|\u2014)\s*([A-Za-z][\w .'@-]{1,30}?)\s*\.?\s*$")
REPLY = re.compile(r"^\s*(?:re\s*:|@\s*(\w[\w .-]{0,25})|in\s+reply\s+to|reply\s+to|response\s+to)\s*(.{0,40})", re.I)
REPLY_REF = re.compile(r"(?:agree|disagree|responding|replying|re)\b[^.\n]{0,40}?\b([A-Z][\w-]{1,20})'s\s+(?:post|remarks?|comment|clue)\s+(?:of|on|from)\s+(" + DATE_RX + ")")


def _name_like(a: str) -> bool:
    if not a or a.lower().strip(" .:?") in NOT_NAMES:
        return False
    if not re.search(r"[A-Za-z\u00C0-\u024F\u0400-\u04FF]", a):
        return False
    return len(a.split()) <= 4 and not re.search(r"[\"\u201c\u201d?=+]|\d{3,}", a)


def classify(c: Comment, text: str) -> dict:
    """Describe a segmented comment without inventing anything: who/what the header is,
    whether it is the webmaster, a reply, signed, or worth a second look."""
    flags, heading, author, kind = [], None, c.author or None, "none"
    if author:
        if "submission-shape" in c.signals or _name_like(author):
            kind = "name" if _name_like(author) else "pseudonym"
        else:
            kind, heading, author = "heading", author, None
    lines = [ln for ln in text.split("\n") if ln.strip()]
    signature = None
    if lines:
        m = SIGNATURE.match(lines[-1])
        if m and len(lines) > 1:
            signature = m[1].strip()
        m2 = re.search(r"(?:^|\s)-{1,2}\s?(bhance|bh|hance)\s*$", text.strip(), re.I)
        if m2:
            signature = m2[1]
    # Early submissions carry the form's own fields: "clue=...", "email=...", "name=Josh"
    if not author and not heading:
        nf = re.search(r"^\s*name\s*=\s*(\S[^\n]{0,40}?)\s*$", text, re.I | re.M)
        if nf:
            author, kind = nf[1].strip(), "name"
            flags.append("author_from_name_field")
    role, basis = "reader", None
    low = (author or "").lower().strip(" :.")
    if low in WEBMASTER_NAMES or low.startswith("webmaster"):
        role, basis = "webmaster", "author"
    elif heading and heading.lower().startswith(("webmaster", "from the webmaster")):
        role, basis = "webmaster", "heading"
    elif re.search(r"-\s*(?:bh|bhance)\s*$", (author or heading or ""), re.I):
        role, basis = "webmaster", "header-signature"
    elif signature and signature.lower() in WEBMASTER_NAMES:
        role, basis = "webmaster", "signature"
    elif not author and not heading:
        role = "unknown"
    reply_to, is_reply = None, False
    if lines:
        m = REPLY.match(lines[0])
        if m:
            is_reply, reply_to = True, (m[1] or m[2] or "").strip(" :.,") or None
    m = REPLY_REF.search(text)
    if m:
        is_reply, reply_to = True, reply_to or f"{m[1]} {m[2]}"
    d = norm_date(c.date_raw)
    if d and not ("1980-01-01" <= d <= date.today().isoformat()):
        flags.append(f"implausible_date:{c.date_raw}")
        d = None
    if c.date_raw and not d and not any(f.startswith("implausible") for f in flags):
        flags.append(f"unparsed_date:{c.date_raw}")
    if IP_RX.search(text) or c.ip_line:
        flags.append("contains_ip_address")
    if "pre-header" in c.signals:
        flags.append("split_inside_pre")
    if "date-before-header" in c.signals or "name-after-date" in c.signals:
        flags.append("date_written_before_name")
    if kind == "pseudonym":
        flags.append("long_or_unusual_name")
    if not text.strip():
        flags.append("empty_body")
    for ln in lines[1:]:
        h = HEADER.match(ln)
        if h and len(ln.strip()) < 60 and _name_like(h["author"].strip(" :-,")) and not ln.lstrip().startswith((">", "-", "*")):
            flags.append(f"possible_merge:{ln.strip()[:60]}")
            break
    return {"author": author, "author_kind": kind, "heading": heading, "role": role, "role_basis": basis,
            "signature": signature, "reply_to": reply_to, "is_reply": is_reply, "date": d, "flags": flags}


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
    # Content inside <!-- --> in the source: not visible on the live site (private research only)
    hidden_comments: list[dict] = field(default_factory=list)
    source_html_comments: list[dict] = field(default_factory=list)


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
        tiny = str(node.get("width", "")).strip() in ("0", "1") and str(node.get("height", "")).strip() in ("0", "1")
        if node.has_attr("usemap") or node.has_attr("ismap") or (resolved and "mapclip" in resolved.lower()):
            role = "navigation"
        elif tiny or (resolved and "sulky" in resolved.lower()):
            role = "hidden"      # 1x1 image link: anti-spam honeypot (see <!-- see notes about PH -->), not content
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


def _html_comments(soup, page_id):
    """Substantial <!-- --> blocks. Submissions inside them were hidden by the webmaster."""
    notes, hidden = [], []
    for k, node in enumerate(soup.find_all(string=lambda x: isinstance(x, HtmlComment)), 1):
        body = str(node)
        if len(body.strip()) <= 40:
            continue
        inner = BeautifulSoup(body, "html.parser")
        note = inner.find(string=True)
        notes.append({"n": k, "chars": len(body), "has_markup": "<" in body,
                      "lead_text": " ".join(str(note or "").split())[:160]})
        if re.search(r"<pre|<b>|<hr", body, re.I):
            for c in segment(linearize(inner.children)):
                text = c.text
                if not (text.strip() or c.author):
                    continue
                info = classify(c, text)
                hidden.append({"page_id": page_id, "html_comment": k, "author": info["author"],
                               "header_raw": c.header_raw or None, "date_raw": c.date_raw or None,
                               "date": info["date"], "text": text, "heading": info["heading"],
                               "role": info["role"], "visibility": "hidden_in_source_html_comment",
                               "context_note": notes[-1]["lead_text"]})
    return notes, hidden


def parse_page(page_id: str, url: str, html: str) -> ParsedPage:
    soup = BeautifulSoup(html, "html.parser")
    html_notes, hidden_comments = _html_comments(soup, page_id)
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
    hidden_log: list[dict] = []
    events = linearize((soup.body or soup).children, media_positions, hidden_log)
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
    # Remove navigation lines only. A comment that *mentions* submitting a clue keeps its text.
    area = [(k, t) for k, t in area
            if not (k in ("line", "bold") and NAV_LINE.match(t))
            and not (k in ("line", "bold") and CLUES_MARKER.match(t.strip()) and len(t.strip()) < 45)]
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
        info = classify(c, text)
        comments.append({
            "page_id": page_id,
            "n": i,
            "author": info["author"],
            "header_raw": c.header_raw or None,
            "ip_line": c.ip_line or None,
            "date_raw": c.date_raw or None,
            "date": info["date"],
            "text": text,
            "words": len(text.split()),
            "is_reply": info["is_reply"] or bool(reply and "reply" in text.split("\n", 1)[0].lower()),
            "split_by": ",".join(sorted(c.signals)),
            "attachment_positions": c.attachments,
            "role": info["role"],
            "role_basis": info["role_basis"],
            "author_kind": info["author_kind"],
            "heading": info["heading"],
            "signature": info["signature"],
            "reply_to": info["reply_to"],
            "flags": info["flags"],
        })
        for position in c.attachments:
            meta[position-1]["comment_number"] = i
    seen_text = {}
    for c in comments:
        key = re.sub(r"\s+", " ", c["text"].strip().lower())
        if len(key) > 30:
            if key in seen_text:
                c["flags"].append(f"duplicate_of:{seen_text[key]}")
            else:
                seen_text[key] = c["n"]
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    audit = {"comment_marker": cut is not None,
             "discussion_before_marker": start is not None,
             "pre_tags": len(soup.find_all("pre")),
             "horizontal_rules": len(soup.find_all("hr")),
             "unattributed": sum(not c["author"] for c in comments),
             "undated": sum(not c["date"] for c in comments),
             "header_candidates": header_like,
             "unassigned_comment_images": sum(m["role"] == "comment" and m["comment_number"] is None for m in meta),
             "hidden_elements": hidden_log,
             "webmaster_entries": sum(c["role"] == "webmaster" for c in comments),
             "headings": sum(c["author_kind"] == "heading" for c in comments),
             "flagged": sum(bool(c["flags"]) for c in comments)}
    audit["hidden_submissions"] = len(hidden_comments)
    return ParsedPage(page_id, title, body_text, images, documents, links, comments, header_like, meta, audit,
                      hidden_comments, html_notes)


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
