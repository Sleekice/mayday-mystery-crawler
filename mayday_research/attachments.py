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
    for k, rx in KINDS:
        if re.search(rx, path):
            return k
    host = (urlsplit(url).hostname or "").lower()
    if "maps." in host or "/maps" in path or "mapquest" in host or "nima" in host:
        return "map"
    if host.endswith("maydaymystery.org"):
        return "internal"
    return "page"


def mark_links(html: str, page_url: str):
    """Return (marked_html, links) where links[k] = (url, anchor_text)."""
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith(("mailto:", "javascript:", "#")) or "submitclue" in href.lower():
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
    marked_html, links = mark_links(html, rec["url"])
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

    for m in parsed.image_properties:
        if m.get("role") != "comment" or not m.get("url"):
            continue
        attrs = m.get("attrs") or {}
        tiny = str(attrs.get("width", "")).strip() in ("0", "1", "2") or str(attrs.get("height", "")).strip() in ("0", "1", "2")
        n = m.get("comment_number") or 0
        if tiny and m.get("linked_url"):
            add(n, dict(kind="hidden_link", url=m["linked_url"], anchor_text=m["url"], source="img",
                        note="1x1 image wrapping a link: likely a deliberate hidden link"))
        else:
            add(n, dict(kind="image", url=m["url"], anchor_text=attrs.get("alt", ""), source="img",
                        note=f"links to {m['linked_url']}" if m.get("linked_url") else None))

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
                             note=r.get("note"), **{x: r[x] for x in ("kind", "url", "anchor_text", "source")}))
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
            db.execute("""INSERT INTO attachments (page_id, comment_n, k, kind, url, anchor_text, source, host, note)
                          VALUES (:page_id,:comment_n,:k,:kind,:url,:anchor_text,:source,:host,:note)""", r)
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
                         WHERE url IS NOT NULL AND wayback_checked=0 AND kind NOT IN ('internal')""").fetchall()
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
