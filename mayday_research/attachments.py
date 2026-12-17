"""Find everything attached to a comment: links, images, hidden links, bare URLs,
and "here's a link" mentions whose URL was lost. Then look dead links up in the
Wayback Machine.

How links get assigned to comments: every <a> in the page is replaced by its
text plus an invisible marker, and the page goes through the project's own
parse_page(). Whichever comment ends up holding the marker owns the link. That
way the comment boundaries are exactly the same as everywhere else. If adding
markers changes the comment count, the page is left alone and reported.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlsplit, quote

from bs4 import BeautifulSoup

from .store import connect, Http, load_pages

MARK = "\u2063L{}\u2063"           # invisible separator around the link number
MARK_RX = re.compile("\u2063L(\\d+)\u2063")
BARE_URL = re.compile(r"""(?:(?:https?|ftp)://|www\.)[^\s<>"'\])]+|\b[a-z0-9-]+\.(?:geocities|tripod|angelfire|photobucket|imageshack|tinypic|imgur|flickr)\.[a-z]{2,4}/[^\s<>"']*""", re.I)
LOST_LINK = re.compile(r"(here(?:'s| is)? (?:a |the )?link|click here|see (?:this|the) (?:link|page|site)|attached|you can get (?:it|them) here|\[link\]|\[url\])", re.I)
DEAD_HOSTS = ("geocities", "tripod", "angelfire", "photobucket", "imageshack", "tinypic",
              "xoom", "fortunecity", "aol.com", "homestead", "freeservers", "webs.com")

KINDS = [("image", r"\.(jpe?g|gif|png|bmp|tiff?|webp)$"), ("pdf", r"\.pdf$"),
         ("audio", r"\.(mp3|wav|mid|midi|ogg|m4a|ra|ram)$"), ("video", r"\.(mp4|mov|avi|mpe?g|wmv)$"),
         ("archive", r"\.(zip|rar|7z|tar|gz)$"), ("document", r"\.(docx?|txt|rtf|xls)$")]


def kind_of(url: str) -> str:
    path = urlsplit(url).path.lower()
    if re.search(r"[\w.+-]+@[\w-]+\.[\w.]+$", path) or url.lower().startswith("mailto:"):
        return "email"          # a mistyped mailto: link in the source; private, never fetched or published
    for k, rx in KINDS:
        if re.search(rx, path):
            return k
    host = (urlsplit(url).hostname or "").lower()
    if "maps." in host or "/maps" in path or "mapquest" in host or "nima" in host:
        return "map"
    if host.endswith("maydaymystery.org"):
        return "internal"
    return "page"


HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)


def _is_hidden(tag) -> bool:
    for t in [tag] + list(tag.parents):
        if getattr(t, "attrs", None) and (HIDDEN.search(t.get("style", "") or "") or t.has_attr("hidden")):
            return True
    return False


def mark_links(html: str, page_url: str, hidden_out: list | None = None):
    """Return (marked_html, links) where links[k] = (url, anchor_text).
    Hidden anchors (display:none honeypots) are left untouched and reported in hidden_out."""
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if _is_hidden(a):
            if hidden_out is not None:
                hidden_out.append((urljoin(page_url, href), a.get_text(" ", strip=True)))
            continue
        if not href or href.lower().startswith(("mailto:", "javascript:", "#")) or "submitclue" in href.lower():
            # empty href="" (99-may1 wraps constants in links that go nowhere), in-page anchors, scripts
            continue
        if a.find("img"):                       # image links are handled via image_properties
            continue
        if a.find_parent(["b", "strong"]):      # a linked name in a header; leave headers intact
            continue
        url = urljoin(page_url, href)
        k = len(links)
        links.append((url, " ".join(a.get_text(" ").split())))
        a.append(MARK.format(k))
        a.unwrap()
    return str(soup), links


def extract_page(rec, html, parsed):
    """Rows for the attachments table for one page, plus a warning or None."""
    from scrape import parse_page
    rows, warning = [], None
    hidden_links: list = []
    marked_html, links = mark_links(html, rec["url"], hidden_links)
    owner = {}
    if links:
        marked = parse_page(rec["id"], rec["url"], marked_html)
        if len(marked.comments) != len(parsed.comments):
            warning = f"link markers changed comment count ({len(parsed.comments)} -> {len(marked.comments)}); links left unassigned"
        else:
            for c in marked.comments:
                for m in MARK_RX.finditer(c["text"]):
                    owner[int(m[1])] = c["n"]
    per_comment: dict[int, list] = {}

    def add(n, row):
        per_comment.setdefault(n, []).append(row)

    for k, (url, text) in enumerate(links):
        if k in owner:
            add(owner[k], dict(kind=kind_of(url), url=url, anchor_text=text, source="anchor"))
        elif warning:
            add(0, dict(kind=kind_of(url), url=url, anchor_text=text, source="anchor", note="unassigned"))

    honeypot_note = ("invisible link (1x1 image or display:none) next to '<!-- see notes about PH -->': "
                     "an anti-spam honeypot, not puzzle content. Never fetch it.")
    seen_hidden = set()
    for url, text in hidden_links:
        if url not in seen_hidden:
            seen_hidden.add(url)
            add(0, dict(kind="hidden_link", url=url, anchor_text=text, source="hidden_anchor", note=honeypot_note))
    for m in parsed.image_properties:
        if not m.get("url") or m.get("role") not in ("comment", "hidden"):
            continue
        attrs = m.get("attrs") or {}
        meta = {"position": m.get("position"), "filename": urlsplit(m["url"]).path.rsplit("/", 1)[-1],
                "attrs": attrs, "linked_url": m.get("linked_url")}
        if m.get("role") == "hidden":
            if (m.get("linked_url") or m["url"]) not in seen_hidden:
                add(0, dict(kind="hidden_link", url=m.get("linked_url") or m["url"], anchor_text=meta["filename"],
                            source="img", note=honeypot_note, meta=meta))
            continue
        n = m.get("comment_number") or 0
        add(n, dict(kind="image", url=m["url"], anchor_text=attrs.get("alt", ""), source="img", meta=meta,
                    note=("links to " + m["linked_url"]) if m.get("linked_url") else
                         (None if n else "image sits between comments; owner not established")))

    for c in parsed.comments:
        known = {r["url"] for r in per_comment.get(c["n"], [])}
        for u in BARE_URL.findall(c["text"]):
            u = u.rstrip(".,;:!?")
            full = u if "://" in u else "http://" + u
            if full not in known:
                add(c["n"], dict(kind=kind_of(full), url=full, anchor_text=u, source="bare_url"))
                known.add(full)
        if not known:
            m = LOST_LINK.search(c["text"])
            if m:
                s, e = max(0, m.start() - 60), min(len(c["text"]), m.end() + 80)
                snippet = c["text"][s:e]
                if s: snippet = "…" + snippet.split(" ", 1)[-1]
                if e < len(c["text"]): snippet = snippet.rsplit(" ", 1)[0] + "…"
                add(c["n"], dict(kind="lost_link", url=None, anchor_text=" ".join(snippet.split()),
                                 source="mention", note="comment refers to a link or attachment that is not in the page"))

    for n, items in per_comment.items():
        for k, r in enumerate(items, 1):
            rows.append(dict(page_id=rec["id"], comment_n=n, k=k, host=(urlsplit(r["url"]).hostname if r["url"] else None),
                             note=r.get("note"), meta=json.dumps(r.get("meta")) if r.get("meta") else None,
                             **{x: r[x] for x in ("kind", "url", "anchor_text", "source")}))
    return rows, warning


def run(db=None, pages=None):
    db = db or connect()
    pages = pages if pages is not None else load_pages()
    db.execute("CREATE TEMP TABLE keep AS SELECT page_id, comment_n, url, wayback_url, wayback_checked, live_status FROM attachments")
    db.execute("DELETE FROM attachments")
    warnings = []
    for rec, html, parsed in pages:
        rows, warning = extract_page(rec, html, parsed)
        if warning:
            warnings.append((rec["id"], warning))
        for r in rows:
            db.execute("""INSERT INTO attachments (page_id, comment_n, k, kind, url, anchor_text, source, host, note, meta)
                          VALUES (:page_id,:comment_n,:k,:kind,:url,:anchor_text,:source,:host,:note,:meta)""", r)
    # keep earlier Wayback lookups
    db.execute("""UPDATE attachments SET wayback_url=(SELECT wayback_url FROM keep k WHERE k.url=attachments.url LIMIT 1),
                  wayback_checked=COALESCE((SELECT wayback_checked FROM keep k WHERE k.url=attachments.url LIMIT 1),0),
                  live_status=(SELECT live_status FROM keep k WHERE k.url=attachments.url LIMIT 1)""")
    db.execute("DROP TABLE keep")
    db.commit()
    counts = dict(db.execute("SELECT kind, COUNT(*) FROM attachments GROUP BY kind").fetchall())
    print(f"attachments: {sum(counts.values())} found {counts}")
    for pid, w in warnings:
        print(f"  ! {pid}: {w}")
    return warnings


def wayback(db=None, http=None, check_live=False):
    """Find an archived copy of every external attachment (and optionally test if it is still live)."""
    db = db or connect()
    http = http or Http(db)
    rows = db.execute("""SELECT DISTINCT url, host FROM attachments
                         WHERE url IS NOT NULL AND wayback_checked=0 AND kind NOT IN ('internal', 'hidden_link', 'email')""").fetchall()
    print(f"wayback: checking {len(rows)} urls")
    for i, r in enumerate(rows, 1):
        live = None
        if check_live and not any(h in (r["host"] or "") for h in DEAD_HOSTS):
            live, _, _ = http.get(r["url"], binary=True, timeout=15)
        data = http.json("https://archive.org/wayback/available?url=" + quote(r["url"], safe=""))
        snap = (((data or {}).get("archived_snapshots") or {}).get("closest") or {})
        wb = snap.get("url") if snap.get("available") else None
        if wb and kind_of(r["url"]) in ("image", "pdf", "audio", "video", "archive", "document"):
            wb = re.sub(r"/web/(\d+)/", r"/web/\1id_/", wb)   # raw file, no Wayback toolbar
        db.execute("UPDATE attachments SET wayback_url=?, wayback_checked=1, live_status=? WHERE url=?",
                   (wb, live, r["url"]))
        if i % 25 == 0:
            db.commit()
            print(f"  {i}/{len(rows)}")
    db.commit()
