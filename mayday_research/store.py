"""Shared storage: data/research.sqlite plus a cached, rate-limited HTTP client.

research.sqlite is separate from mayday.sqlite on purpose. scrape.py rebuilds
mayday.sqlite from scratch on every run; everything here (and especially your
review decisions) has to survive that.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "raw"
MEDIA = DATA / "media"
sys.path.insert(0, str(ROOT / "mayday_notebook"))

AGENT = "mayday-research/1.0 (personal research project; contact via github.com/Sleekice)"

SCHEMA = """
CREATE TABLE IF NOT EXISTS http_cache (url TEXT PRIMARY KEY, status INTEGER, body BLOB,
    content_type TEXT, fetched_at REAL);

-- Links, images and hidden links found inside comments
CREATE TABLE IF NOT EXISTS attachments (
    page_id TEXT, comment_n INTEGER, k INTEGER, kind TEXT, url TEXT, anchor_text TEXT,
    source TEXT,            -- anchor | img | bare_url | mention
    host TEXT, wayback_url TEXT, wayback_checked INTEGER DEFAULT 0, live_status INTEGER,
    note TEXT, meta TEXT, PRIMARY KEY (page_id, comment_n, k));

-- Publication scans and what OCR read from them
CREATE TABLE IF NOT EXISTS scans (
    page_id TEXT, position INTEGER, url TEXT, local_path TEXT, width INTEGER, height INTEGER,
    sha256 TEXT, ocr_done INTEGER DEFAULT 0, PRIMARY KEY (page_id, position));
CREATE TABLE IF NOT EXISTS ocr_blocks (
    page_id TEXT, position INTEGER, block INTEGER, text TEXT, conf REAL,
    x INTEGER, y INTEGER, w INTEGER, h INTEGER, language TEXT,
    PRIMARY KEY (page_id, position, block));
-- A transcription you typed always wins over OCR for that scan
CREATE TABLE IF NOT EXISTS transcriptions (
    page_id TEXT, position INTEGER, text TEXT, language TEXT, PRIMARY KEY (page_id, position));

-- Language of each comment, and non-English stretches inside comments
CREATE TABLE IF NOT EXISTS languages (
    page_id TEXT, comment_n INTEGER, scope TEXT, language TEXT, confidence REAL, snippet TEXT);

-- Things mentioned, and where
CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY, kind TEXT, name TEXT, qid TEXT, lat REAL, lon REAL,
    status TEXT DEFAULT 'proposed',   -- proposed | confirmed | rejected
    data TEXT,                        -- Wikidata facts as JSON
    UNIQUE (kind, name));
CREATE TABLE IF NOT EXISTS mentions (
    id INTEGER PRIMARY KEY, entity_id INTEGER, page_id TEXT, comment_n INTEGER,
    source TEXT,                      -- comment | ocr | transcription | body
    span_start INTEGER, span_end INTEGER, quote TEXT,
    scan_position INTEGER, x INTEGER, y INTEGER, w INTEGER, h INTEGER,
    method TEXT, confidence REAL, status TEXT DEFAULT 'proposed',
    UNIQUE (entity_id, page_id, comment_n, source, span_start, scan_position));

-- Historical dates of linked entities that share a month/day with a publication
CREATE TABLE IF NOT EXISTS echoes (
    page_id TEXT, entity_id INTEGER, property TEXT, event_date TEXT, label TEXT,
    PRIMARY KEY (page_id, entity_id, property, event_date));
"""


def connect(path=None) -> sqlite3.Connection:
    if path is None:
        DATA.mkdir(exist_ok=True)
        path = DATA / "research.sqlite"
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    _migrate(db)
    return db


def _migrate(db):
    """Add columns introduced after a database was first created (safe to run repeatedly)."""
    have = {r[1] for r in db.execute("PRAGMA table_info(attachments)")}
    if "meta" not in have:
        db.execute("ALTER TABLE attachments ADD COLUMN meta TEXT")
    have = {r[1] for r in db.execute("PRAGMA table_info(entities)")}
    for col, typ in (("alternatives", "TEXT"), ("category", "TEXT"), ("coord_source", "TEXT")):
        if col not in have:
            db.execute(f"ALTER TABLE entities ADD COLUMN {col} {typ}")
    db.commit()


class Http:
    """GET with a permanent cache and a per-host delay. Pass offline=True to never hit the network."""

    def __init__(self, db: sqlite3.Connection, offline: bool = False, delays: dict | None = None):
        self.db, self.offline = db, offline
        self.delays = {"nominatim.openstreetmap.org": 1.1, "maydaymystery.org": 2.0,
                       "www.maydaymystery.org": 2.0, "archive.org": 1.0,
                       "www.wikidata.org": 0.2, "query.wikidata.org": 1.0, **(delays or {})}
        self.last: dict[str, float] = {}
        self._session = None

    @property
    def session(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
            self._session.headers["User-Agent"] = AGENT
        return self._session

    def get(self, url: str, *, binary: bool = False, refresh: bool = False, timeout: int = 30):
        row = self.db.execute("SELECT status, body, content_type FROM http_cache WHERE url=?", (url,)).fetchone()
        if row and not refresh:
            return row["status"], (row["body"] if binary else _text(row["body"])), row["content_type"]
        if self.offline:
            return None, None, None
        host = urlsplit(url).hostname or ""
        wait = self.delays.get(host, 0.5) - (time.monotonic() - self.last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        try:
            r = self.session.get(url, timeout=timeout)
            status, body, ctype = r.status_code, r.content, r.headers.get("Content-Type", "")
        except Exception as e:  # dead hosts are data, not errors
            status, body, ctype = -1, str(e).encode(), "error"
        finally:
            self.last[host] = time.monotonic()
        self.db.execute("INSERT OR REPLACE INTO http_cache VALUES (?,?,?,?,?)",
                        (url, status, body, ctype, time.time()))
        self.db.commit()
        return status, (body if binary else _text(body)), ctype

    def json(self, url: str, **kw):
        status, body, _ = self.get(url, **kw)
        if status != 200 or not body:
            return None
        try:
            return json.loads(body)
        except ValueError:
            return None


def _text(body) -> str:
    if body is None:
        return ""
    if isinstance(body, str):
        return body
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("cp1252", errors="replace")


def load_pages():
    """Parse every cached publication with the project's own parser, so comment
    numbers here always match the ones in mayday.sqlite."""
    from scrape import parse_index, parse_page, decode
    index = parse_index(decode((RAW / "index.html").read_bytes()))
    out = []
    for rec in index:
        path = RAW / f"{rec['id']}.html"
        if path.exists():
            html = decode(path.read_bytes())
            out.append((rec, html, parse_page(rec["id"], rec["url"], html)))
    return out


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()
