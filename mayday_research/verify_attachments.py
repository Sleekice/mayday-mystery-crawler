"""Independent check of link and image ownership against the raw HTML.

For every attachment assigned to a comment, find the link in the raw source and
check that the owning comment's header (name or date, as written) appears between
the nearest <hr> above the link and the link itself. Comments with no header at all
are checked by their first words instead.

    python -m mayday_research.verify_attachments
Writes data/attachment-verification.json.
"""
from __future__ import annotations

import html as H
import json
import re

from .store import connect, load_pages, DATA


def _norm(s):
    return " ".join(H.unescape(re.sub(r"<[^>]+>", " ", s or "")).split()).lower()


def run(db=None, pages=None):
    db = db or connect()
    pages = pages if pages is not None else load_pages()
    by_id = {rec["id"]: (html, parsed) for rec, html, parsed in pages}
    results = {"agree": 0, "disagree": [], "not_located": []}
    for r in db.execute("SELECT * FROM attachments WHERE comment_n > 0 AND source IN ('anchor', 'img')"):
        html, parsed = by_id.get(r["page_id"], (None, None))
        if html is None:
            continue
        c = parsed.comments[r["comment_n"] - 1]
        needle = r["url"].split("/")[-1][:60] or r["url"]
        positions = [m.start() for m in re.finditer(re.escape(needle), html)]
        if not positions:
            results["not_located"].append([r["page_id"], r["comment_n"], r["url"]])
            continue
        markers = [x for x in (c.get("header_raw"), c.get("author"), c.get("date_raw")) if x]
        markers = [_norm(m).strip(" :") for m in markers if len(_norm(m).strip(" :")) >= 2]
        opening = _norm(" ".join(c["text"].split()[:5]))
        if len(opening) >= 8:
            markers.append(opening)       # the comment's own first words also identify it
        ok = False
        for pos in positions:
            hr = max(html.rfind("<hr", 0, pos), html.rfind("<HR", 0, pos))
            # the owning header sits between the <hr> that opens this chunk and the link
            chunk = _norm(html[hr if hr >= 0 else max(0, pos - 20000):pos + len(needle)])
            if any(m and m in chunk for m in markers):
                ok = True
                break
        if ok:
            results["agree"] += 1
        else:
            results["disagree"].append([r["page_id"], r["comment_n"], (c.get("header_raw") or c.get("date_raw") or "")[:40], r["url"]])
    DATA.mkdir(exist_ok=True)
    (DATA / "attachment-verification.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"attachment ownership: {results['agree']} agree, {len(results['disagree'])} to review, "
          f"{len(results['not_located'])} not located literally")
    return results


if __name__ == "__main__":
    run()
