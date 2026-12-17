"""Build the local explorer: data/explorer/index.html (open it directly, no server needed).

It's private by design (data/ is git-ignored) because it holds full comment text.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .store import connect, load_pages, DATA

OUT = DATA / "explorer"
HERE = Path(__file__).parent


def _crop(scan_path, box, dest):
    from PIL import Image
    x, y, w, h = box
    with Image.open(scan_path) as im:
        pad = max(20, int(max(w, h) * 0.6))
        c = im.crop((max(0, x - pad), max(0, y - pad), min(im.width, x + w + pad), min(im.height, y + h + pad)))
        if c.width < 360:
            c = c.resize((360, int(c.height * 360 / c.width)))
        c.convert("RGB").save(dest, quality=85)


def build(db=None, pages=None):
    db = db or connect()
    pages = pages if pages is not None else load_pages()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "crops").mkdir(exist_ok=True)

    scans = {}
    for s in db.execute("SELECT * FROM scans"):
        src = os.path.relpath(s["local_path"], OUT).replace(os.sep, "/") if s["local_path"] else s["url"]
        scans.setdefault(s["page_id"], {})[s["position"]] = {"pos": s["position"], "src": src, "url": s["url"],
                                                             "w": s["width"], "h": s["height"], "ocr": [], "transcription": None}
    for b in db.execute("SELECT * FROM ocr_blocks ORDER BY page_id, position, block"):
        sc = scans.get(b["page_id"], {}).get(b["position"])
        if sc:
            sc["ocr"].append({"t": b["text"], "c": round(b["conf"] or 0), "x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"], "lang": b["language"]})
    for t in db.execute("SELECT * FROM transcriptions"):
        sc = scans.get(t["page_id"], {}).get(t["position"])
        if sc:
            sc["transcription"] = t["text"]

    att = {}
    for a in db.execute("SELECT * FROM attachments ORDER BY page_id, comment_n, k"):
        att.setdefault((a["page_id"], a["comment_n"]), []).append({k: a[k] for k in a.keys() if k not in ("page_id", "comment_n")})
    langs = {}
    for l in db.execute("SELECT * FROM languages"):
        langs.setdefault((l["page_id"], l["comment_n"]), []).append({"scope": l["scope"], "lang": l["language"],
                                                                      "conf": round(l["confidence"], 2), "snippet": l["snippet"]})

    entities = {}
    for e in db.execute("SELECT * FROM entities"):
        entities[e["id"]] = {"id": e["id"], "kind": e["kind"], "name": e["name"], "qid": e["qid"], "lat": e["lat"],
                             "lon": e["lon"], "status": e["status"], "data": json.loads(e["data"]) if e["data"] else None, "m": []}
    mentions = []
    scan_paths = {(s["page_id"], s["position"]): s["local_path"] for s in db.execute("SELECT * FROM scans WHERE local_path IS NOT NULL")}
    for m in db.execute("SELECT * FROM mentions"):
        if m["entity_id"] not in entities:
            continue
        crop = None
        if m["x"] is not None and (m["page_id"], m["scan_position"]) in scan_paths:
            name = f"{m['page_id']}_{m['scan_position']}_{m['x']}_{m['y']}.jpg"
            dest = OUT / "crops" / name
            if not dest.exists():
                try:
                    _crop(scan_paths[(m["page_id"], m["scan_position"])], (m["x"], m["y"], m["w"], m["h"]), dest)
                except Exception:
                    dest = None
            crop = f"crops/{name}" if dest else None
        mentions.append({"id": m["id"], "e": m["entity_id"], "p": m["page_id"], "c": m["comment_n"], "src": m["source"],
                         "s": m["span_start"], "end": m["span_end"], "q": m["quote"], "scan": m["scan_position"],
                         "crop": crop, "method": m["method"], "conf": round(m["confidence"] or 0, 2), "status": m["status"]})
        entities[m["entity_id"]]["m"].append(len(mentions) - 1)

    flags = {}
    audit = DATA / "source-audit.json"
    if audit.exists():
        for row in json.loads(audit.read_text(encoding="utf-8")):
            flags[row["id"]] = row.get("flags", [])

    out_pages = []
    for rec, _, parsed in pages:
        out_pages.append({
            "id": rec["id"], "label": rec["label"], "date": rec["date"], "updated": rec.get("updated"), "url": rec["url"],
            "body": parsed.body_text, "flags": flags.get(rec["id"], []),
            "scans": sorted(scans.get(rec["id"], {}).values(), key=lambda s: s["pos"]),
            "docs": parsed.documents,
            "unassigned": att.get((rec["id"], 0), []),
            "comments": [{"n": c["n"], "a": c["author"], "dr": c["date_raw"], "d": c["date"], "t": c["text"],
                          "att": att.get((rec["id"], c["n"]), []), "lang": langs.get((rec["id"], c["n"]), [])}
                         for c in parsed.comments],
        })
    echoes = [dict(r) for r in db.execute("SELECT * FROM echoes ORDER BY page_id")]
    payload = {"pages": out_pages, "entities": list(entities.values()), "mentions": mentions, "echoes": echoes}
    (OUT / "data.js").write_text("window.MAYDAY = " + json.dumps(payload, ensure_ascii=False) + ";\n", encoding="utf-8")
    shutil.copy(HERE / "explorer.html", OUT / "index.html")
    n_c = sum(len(p["comments"]) for p in out_pages)
    print(f"explorer: {len(out_pages)} pages, {n_c} comments, {len(entities)} entities, {len(mentions)} mentions")
    print(f"open {OUT / 'index.html'}")
