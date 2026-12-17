"""Write the public-safe research dataset used by the GitHub Pages frontend.

    python -m mayday_research export        ->  research/research-public.json, research/crops/*.jpg

What is published, and what never is:
  published   comment *positions* of names/places (page, comment number, character offsets),
              attachment links found in comments, machine OCR of the publications (labelled
              unverified), entity profiles from Wikidata/Open Library, connections with evidence
              classes, colour profiles, review statuses
  never       comment text or quotes from comments, e-mail addresses, IP addresses, the anti-spam
              honeypot URLs, "lost link" snippets, your typed transcriptions, private notes,
              the research database itself
The frontend shows quotes only after you load your private archive in your own browser.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .store import connect, load_pages, ROOT

OUT = ROOT / "research"
SCHEMA_ID = "leitmotiv-research/1"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
PUBLIC_ATTACHMENT_KINDS = {"image", "page", "pdf", "map", "audio", "video", "archive", "document", "internal"}


def clean(s, n=300):
    """Free text: remove e-mail addresses and IP addresses (a submitter's IP must never be published)."""
    if s is None:
        return None
    s = str(s)
    urls = re.findall(r"(?:https?|ftp)://\S+", s)       # a server address inside a link is not personal data
    for k, u in enumerate(urls):
        s = s.replace(u, f"\x00{k}\x00", 1)
    s = IP.sub("[ip removed]", EMAIL.sub("[email removed]", s))
    for k, u in enumerate(urls):
        s = s.replace(f"\x00{k}\x00", EMAIL.sub("[email removed]", u), 1)
    return s[:n]


def clean_url(u, n=600):
    """Links stay intact (they are the attachment), minus any e-mail address embedded in them."""
    if not u:
        return None
    return None if EMAIL.search(u.split("?")[0].rsplit("/", 1)[-1]) else u[:n]


def _public_media_path(path):
    """A scan cached in the repository's media/ folder can be shown on GitHub Pages; others cannot."""
    if not path:
        return None
    try:
        rel = Path(path).resolve().relative_to(ROOT.resolve())
    except ValueError:
        return None
    rel = rel.as_posix()
    return rel if rel.startswith("media/") else None


def _crop(src_path, box, dest, pad=0.5, width=320):
    from PIL import Image
    x, y, w, h = box
    with Image.open(src_path) as im:
        p = int(max(w, h) * pad) + 12
        c = im.crop((max(0, x - p), max(0, y - p), min(im.width, x + w + p), min(im.height, y + h + p))).convert("RGB")
        if c.width != width:
            c = c.resize((width, max(1, int(c.height * width / c.width))))
        c.save(dest, quality=82)


def build(db=None, pages=None, out=None):
    db = db or connect()
    pages = pages if pages is not None else load_pages()
    out = Path(out or OUT)
    (out / "crops").mkdir(parents=True, exist_ok=True)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    pubs = {}
    for rec, _, parsed in pages:
        pubs[rec["id"]] = {"id": rec["id"], "label": rec["label"], "date": rec.get("date"),
                           "hidden_submissions": len(getattr(parsed, "hidden_comments", []) or []),
                           "comments": {}, "page_attachments": [], "ocr": [], "colours": []}

    # attachments
    for a in db.execute("SELECT * FROM attachments ORDER BY page_id, comment_n, k"):
        p = pubs.get(a["page_id"])
        if not p:
            continue
        if a["kind"] == "hidden_link":
            p["page_attachments"].append({"kind": "hidden_link", "note": "Invisible anti-spam honeypot link on the page "
                                          "(not puzzle content). URL withheld so crawlers do not follow it."})
            continue
        if a["kind"] not in PUBLIC_ATTACHMENT_KINDS:
            if a["kind"] == "lost_link":
                p["comments"].setdefault(str(a["comment_n"]), {}).setdefault("flags", []).append("mentions_missing_link")
            continue
        meta = json.loads(a["meta"]) if a["meta"] else None
        item = {"kind": a["kind"], "url": clean_url(a["url"]), "host": a["host"], "text": clean(a["anchor_text"], 160),
                "source": a["source"], "wayback": a["wayback_url"], "checked": bool(a["wayback_checked"]),
                "note": clean(a["note"], 200)}
        if meta:
            item["filename"] = meta.get("filename")
            attrs = {k: v for k, v in (meta.get("attrs") or {}).items() if k in ("width", "height", "alt", "border", "align")}
            if attrs:
                item["attrs"] = {k: clean(v, 80) for k, v in attrs.items()}
        if a["comment_n"]:
            p["comments"].setdefault(str(a["comment_n"]), {}).setdefault("attachments", []).append(item)
        else:
            item["owner"] = "unassigned: needs review"
            p["page_attachments"].append(item)

    # comment languages (no snippets)
    if "languages" in tables:
        for l in db.execute("SELECT page_id, comment_n, language, confidence FROM languages WHERE scope='comment'"):
            if l["page_id"] in pubs and l["language"] != "English":
                pubs[l["page_id"]]["comments"].setdefault(str(l["comment_n"]), {})["language"] = l["language"]

    # OCR (machine output of the publications themselves)
    runs = {}
    if "ocr_runs" in tables:
        for r in db.execute("SELECT * FROM ocr_runs WHERE chosen=1"):
            runs[(r["page_id"], r["position"])] = {"variant": r["variant"], "psm": r["psm"], "langs": r["langs"],
                                                   "engine": r["engine"], "words": r["words"], "mean_conf": r["mean_conf"],
                                                   "scripts": json.loads(r["scripts"] or "{}")}
    scans = {(s["page_id"], s["position"]): s for s in db.execute("SELECT * FROM scans")}
    blocks = {}
    for b in db.execute("SELECT * FROM ocr_blocks ORDER BY page_id, position, block"):
        blocks.setdefault((b["page_id"], b["position"]), []).append(
            {"t": b["text"], "c": round(b["conf"] or 0), "x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"], "lang": b["language"]})
    for key, bl in blocks.items():
        s = scans.get(key)
        if not s or key[0] not in pubs:
            continue
        pubs[key[0]]["ocr"].append({"scan": key[1], "src": _public_media_path(s["local_path"]), "source_url": s["url"],
                                    "width": s["width"], "height": s["height"], "status": "machine OCR, unverified",
                                    "run": runs.get(key), "blocks": bl})

    if "colour_profiles" in tables:
        for c in db.execute("SELECT * FROM colour_profiles"):
            if c["page_id"] in pubs:
                pubs[c["page_id"]]["colours"].append({"scan": c["position"], "palette": json.loads(c["palette"]),
                                                      "red": c["red"], "green": c["green"], "blue": c["blue"], "saturated": c["saturated"]})

    # entities and mentions
    entities, mentions, crop_n = [], [], 0
    ents = {e["id"]: e for e in db.execute("SELECT * FROM entities WHERE status != 'rejected'")}
    for m in db.execute("SELECT * FROM mentions WHERE status != 'rejected' ORDER BY id"):
        if m["entity_id"] not in ents or m["page_id"] not in pubs:
            continue
        item = {"id": m["id"], "e": m["entity_id"], "p": m["page_id"], "c": m["comment_n"], "src": m["source"],
                "s": m["span_start"], "end": m["span_end"], "method": m["method"], "conf": round(m["confidence"] or 0, 2),
                "status": m["status"]}
        if m["source"] in ("ocr", "body"):
            item["quote"] = clean(m["quote"], 220)          # text of the publication itself
        if m["source"] == "attachment":
            item["quote"] = clean(m["quote"], 220)          # a map-link URL
        if m["x"] is not None:
            item.update(scan=m["scan_position"], box=[m["x"], m["y"], m["w"], m["h"]])
            s = scans.get((m["page_id"], m["scan_position"]))
            if s and _public_media_path(s["local_path"]):
                name = f"{m['page_id']}_{m['scan_position']}_{m['x']}_{m['y']}.jpg"
                dest = out / "crops" / name
                if not dest.exists():
                    try:
                        _crop(s["local_path"], (m["x"], m["y"], m["w"], m["h"]), dest)
                        crop_n += 1
                    except Exception:
                        dest = None
                if dest:
                    item["crop"] = f"research/crops/{name}"
        if m["source"] == "comment" and m["comment_n"]:
            pubs[m["page_id"]]["comments"].setdefault(str(m["comment_n"]), {}).setdefault("mentions", []).append(m["id"])
        mentions.append(item)
    mention_ids = {}
    for m in mentions:
        mention_ids.setdefault(m["e"], []).append(m["id"])
    for eid, e in ents.items():
        if eid not in mention_ids:
            continue
        d = json.loads(e["data"]) if e["data"] else {}
        alt = json.loads(e["alternatives"]) if e["alternatives"] else None
        entities.append({
            "id": eid, "kind": e["kind"], "name": e["name"], "status": e["status"], "qid": e["qid"],
            "lat": e["lat"], "lon": e["lon"], "coord_source": e["coord_source"], "reading": d.get("reading"),
            "alternatives": alt, "description": d.get("description"), "image": d.get("image"),
            "wikipedia": d.get("wikipedia"), "facts": d.get("facts"), "dates": d.get("dates"), "places": d.get("places"),
            "works": (d.get("works") or [])[:40], "inventions": (d.get("inventions") or [])[:40],
            "books": (d.get("books") or [])[:10], "computed": {k: d[k] for k in ("utc", "note", "kind") if k in d} or None,
            "mentions": mention_ids[eid]})

    # connections
    connections = []
    if "connections" in tables:
        for c in db.execute("SELECT * FROM connections WHERE public=1"):
            ev = json.loads(c["evidence"]) if c["evidence"] else None
            connections.append({"id": c["id"], "kind": c["kind"], "class": c["evidence_class"], "src": c["src_page"],
                                "dst": c["dst_page"], "entity": c["entity_id"], "label": clean(c["label"], 200),
                                "score": c["score"], "evidence": ev})
            if c["kind"] == "similar_image_region":
                for side in ("a", "b"):
                    s = scans.get((ev[side]["page"], ev[side]["scan"]))
                    if s and _public_media_path(s["local_path"]):
                        name = f"vm_{ev[side]['page']}_{ev[side]['scan']}_{'_'.join(map(str, ev[side]['box']))}.jpg"
                        if not (out / "crops" / name).exists():
                            _crop(s["local_path"], ev[side]["box"], out / "crops" / name, pad=0.1)
                        ev[side]["crop"] = f"research/crops/{name}"

    for p in pubs.values():
        p["comments"] = {k: v for k, v in p["comments"].items() if v}
    data = {"schema": SCHEMA_ID, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "notice": ("Public research index. Comment text is not included; positions refer to the original source. "
                       "Machine-detected items are proposals until reviewed. Date coincidences are not evidence of intent."),
            "counts": {"publications": len(pubs), "entities": len(entities), "mentions": len(mentions),
                       "connections": len(connections), "ocr_scans": sum(len(p["ocr"]) for p in pubs.values())},
            "publications": pubs, "entities": entities, "mentions": mentions, "connections": connections}
    path = out / "research-public.json"
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"export: {path} ({os.path.getsize(path) // 1024} KB); {len(entities)} entities, {len(mentions)} mentions, "
          f"{len(connections)} connections, {crop_n} new crops")
    return data
