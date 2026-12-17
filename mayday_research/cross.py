"""Connections between publications, each with its evidence and an evidence class.

Evidence classes (shown everywhere a connection appears):
  explicit     the source itself points at another publication (a commenter, the webmaster
               or the ad names its date, its page id, or links to it)
  verified     a connection whose entity a person confirmed in the Review tab
  machine      found by software (shared names, repeated wording, similar image regions,
               colour use). A pattern, not a conclusion.
  speculative  date coincidences ("anniversaries"). Shown with how often chance alone would
               produce as many matches. A coincidence is never evidence of intent.

    python -m mayday_research cross
"""
from __future__ import annotations

import json
import random
import re
from collections import defaultdict, Counter
from datetime import date

from .store import connect, load_pages

SCHEMA = """
CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY, kind TEXT, evidence_class TEXT, src_page TEXT, dst_page TEXT,
    entity_id INTEGER, label TEXT, score REAL, evidence TEXT, public INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS visual_matches (
    page_a TEXT, pos_a INTEGER, page_b TEXT, pos_b INTEGER, inliers INTEGER,
    box_a TEXT, box_b TEXT, PRIMARY KEY (page_a, pos_a, page_b, pos_b));
CREATE TABLE IF NOT EXISTS colour_profiles (
    page_id TEXT, position INTEGER, palette TEXT, red REAL, green REAL, blue REAL, saturated REAL,
    PRIMARY KEY (page_id, position));
"""
STOP = set("""a an and are as at be but by for from had has have he her his i if in into is it its of on or our
so that the their them then there these they this to was we were what when which who will with would you your not
all any can do does did no one some such than too very just about also more most other only over same may might""".split())
BOILERPLATE = re.compile(r"submit a clue|click here|clues people have sent|full text available", re.I)


def _year(pid):
    m = re.match(r"(\d{2})-", pid)
    return (1900 + int(m[1]) if int(m[1]) >= 50 else 2000 + int(m[1])) if m else None


def explicit_references(db, pages):
    """Comment/OCR/body text naming another publication's date or id, and links to other publication pages."""
    from scrape import find_refs
    ids = {rec["id"].lower() for rec, _, _ in pages}
    by_date = defaultdict(list)
    for rec, _, _ in pages:
        if rec.get("date"):
            by_date[rec["date"]].append(rec["id"])
    found = defaultdict(list)
    for rec, _, parsed in pages:
        for c in parsed.comments:
            for dst in find_refs(c["text"], by_date, ids):
                if dst != rec["id"]:
                    found[(rec["id"], dst)].append({"source": "comment", "page": rec["id"], "comment": c["n"], "via": "date or id"})
        if parsed.body_text:
            for dst in find_refs(parsed.body_text, by_date, ids):
                if dst != rec["id"]:
                    found[(rec["id"], dst)].append({"source": "page text", "page": rec["id"], "via": "date or id"})
    for b in db.execute("SELECT page_id, position, text FROM ocr_blocks"):
        for dst in find_refs(b["text"], by_date, ids):
            if dst != b["page_id"]:
                found[(b["page_id"], dst)].append({"source": "ocr", "page": b["page_id"], "scan": b["position"], "via": "date in ad (machine OCR)"})
    for a in db.execute("SELECT page_id, comment_n, url FROM attachments WHERE kind='internal' AND url IS NOT NULL"):
        stem = a["url"].rsplit("/", 1)[-1].split("#")[0].removesuffix(".html").lower()
        if stem in ids and stem != a["page_id"]:
            found[(a["page_id"], stem)].append({"source": "link", "page": a["page_id"], "comment": a["comment_n"] or None, "via": "hyperlink"})
    n = 0
    for (src, dst), ev in found.items():
        db.execute("INSERT INTO connections (kind, evidence_class, src_page, dst_page, label, score, evidence) VALUES (?,?,?,?,?,?,?)",
                   ("explicit_reference", "explicit", src, dst, f"{src} refers to {dst}", len(ev), json.dumps(ev)))
        n += 1
    return n


def shared_entities(db):
    """Entities that appear in two or more publications."""
    n = 0
    rows = db.execute("""SELECT e.id, e.kind, e.name, e.status, m.page_id, m.comment_n, m.source, m.id AS mid
                         FROM entities e JOIN mentions m ON m.entity_id=e.id
                         WHERE e.status!='rejected' AND m.status!='rejected'""").fetchall()
    by_entity = defaultdict(list)
    meta = {}
    for r in rows:
        by_entity[r["id"]].append({"page": r["page_id"], "comment": r["comment_n"], "source": r["source"], "mention": r["mid"]})
        meta[r["id"]] = (r["kind"], r["name"], r["status"])
    for eid, ev in by_entity.items():
        pages = sorted({x["page"] for x in ev}, key=lambda p: (_year(p) or 0, p))
        if len(pages) < 2:
            continue
        kind, name, status = meta[eid]
        cls = "verified" if status == "confirmed" else "machine"
        db.execute("""INSERT INTO connections (kind, evidence_class, src_page, dst_page, entity_id, label, score, evidence)
                      VALUES (?,?,?,?,?,?,?,?)""",
                   ("shared_" + kind, cls, pages[0], pages[-1], eid, f"{name} ({len(pages)} publications)", len(pages),
                    json.dumps({"pages": pages, "mentions": ev[:300]})))
        n += 1
    return n


def _shingles(text, k=5):
    words = [w for w in re.findall(r"[^\W\d_]+(?:'[a-z]+)?", text.lower())]
    for i in range(len(words) - k + 1):
        gram = words[i:i + k]
        if sum(w in STOP for w in gram) > 2 or len(set(gram)) < k - 1:
            continue
        yield " ".join(gram)


def repeated_phrases(db, pages, k=5):
    """Five-word phrases repeated across publications. Phrases from the ads (OCR, page text) are public;
    phrases that occur only in reader comments are kept private (short fragments of others' writing)."""
    where = defaultdict(lambda: defaultdict(set))   # phrase -> page -> {sources}
    for rec, _, parsed in pages:
        if parsed.body_text and not BOILERPLATE.search(parsed.body_text):
            for g in set(_shingles(parsed.body_text, k)):
                where[g][rec["id"]].add("page text")
        for c in parsed.comments:
            for g in set(_shingles(c["text"], k)):
                where[g][rec["id"]].add("comment")
    for b in db.execute("SELECT page_id, text FROM ocr_blocks WHERE conf >= 70"):
        for g in set(_shingles(b["text"], k)):
            where[g][b["page_id"]].add("ocr")
    n = 0
    for g, pages_ in where.items():
        if len(pages_) < 2 or BOILERPLATE.search(g):
            continue
        from_ads = any(src & {"ocr", "page text"} for src in pages_.values())
        if not from_ads and len(pages_) < 3:
            continue
        ordered = sorted(pages_, key=lambda p: (_year(p) or 0, p))
        db.execute("""INSERT INTO connections (kind, evidence_class, src_page, dst_page, label, score, evidence, public)
                      VALUES (?,?,?,?,?,?,?,?)""",
                   ("repeated_phrase", "machine", ordered[0], ordered[-1], g, len(pages_),
                    json.dumps({"pages": {p: sorted(s) for p, s in pages_.items()}}), int(from_ads)))
        n += 1
    return n


def visual_matches(db, min_inliers=18):
    """Similar image regions between scans (ORB features + RANSAC homography): candidate recurring symbols."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        print("cross: OpenCV not installed; skipping visual matches (pip install opencv-python-headless)")
        return 0
    scans = db.execute("SELECT page_id, position, local_path FROM scans WHERE local_path IS NOT NULL").fetchall()
    orb = cv2.ORB_create(nfeatures=1500)
    feats, images = [], {}
    for s in scans:
        img = cv2.imread(s["local_path"], cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        images[(s["page_id"], s["position"])] = img
        kp, des = orb.detectAndCompute(img, None)
        if des is not None and len(kp) >= 20:
            feats.append((s["page_id"], s["position"], kp, des))

    def verified(H, a_img, b_img, bb):
        """Warp image A onto B and require the pixels to correlate inside the matched box
        (feature matches alone are fooled by dense print texture)."""
        det = H[0, 0] * H[1, 1] - H[0, 1] * H[1, 0]
        if not 0.25 < abs(det) < 4:
            return 0.0
        warped = cv2.warpPerspective(a_img, H, (b_img.shape[1], b_img.shape[0]))
        x, y, w, h = bb
        pa = warped[y:y + h, x:x + w].astype("float32")
        pb = b_img[y:y + h, x:x + w].astype("float32")
        if pa.size < 400 or pa.std() < 5 or pb.std() < 5:
            return 0.0
        return float(((pa - pa.mean()) * (pb - pb.mean())).mean() / (pa.std() * pb.std()))
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    db.execute("DELETE FROM visual_matches")
    n = 0
    for i in range(len(feats)):
        for j in range(i + 1, len(feats)):
            pa, qa, kpa, da = feats[i]
            pb, qb, kpb, dbb = feats[j]
            if pa == pb:
                continue
            pairs = bf.knnMatch(da, dbb, k=2)
            good = [m for m, *rest in pairs if rest and m.distance < 0.75 * rest[0].distance]
            if len(good) < min_inliers:
                continue
            src = np.float32([kpa[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
            dst = np.float32([kpb[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
            H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
            if H is None:
                continue
            inl = int(mask.sum())
            if inl < min_inliers:
                continue
            ia = src[mask.ravel() == 1].reshape(-1, 2)
            ib = dst[mask.ravel() == 1].reshape(-1, 2)
            box = lambda pts: [int(pts[:, 0].min()), int(pts[:, 1].min()), int(np.ptp(pts[:, 0])), int(np.ptp(pts[:, 1]))]
            ba, bb = box(ia), box(ib)
            if min(ba[2], ba[3], bb[2], bb[3]) < 15:
                continue        # matches collapsed onto a point: a degenerate fit, not a shared region
            ncc = verified(H, images[(pa, qa)], images[(pb, qb)], bb)
            if ncc < 0.45:
                continue
            db.execute("INSERT OR REPLACE INTO visual_matches VALUES (?,?,?,?,?,?,?)",
                       (pa, qa, pb, qb, inl, json.dumps(box(ia)), json.dumps(box(ib))))
            db.execute("""INSERT INTO connections (kind, evidence_class, src_page, dst_page, label, score, evidence)
                          VALUES (?,?,?,?,?,?,?)""",
                       ("similar_image_region", "machine", pa, pb, f"{inl} matching image features", inl,
                        json.dumps({"a": {"page": pa, "scan": qa, "box": ba}, "b": {"page": pb, "scan": qb, "box": bb},
                                    "pixel_correlation": round(ncc, 2)})))
            n += 1
    return n


def colour_profiles(db):
    """Share of red, green, blue and saturated ink per scan (the ads use coloured lettering in some years)."""
    from PIL import Image
    db.execute("DELETE FROM colour_profiles")
    n = 0
    for s in db.execute("SELECT page_id, position, local_path FROM scans WHERE local_path IS NOT NULL").fetchall():
        try:
            im = Image.open(s["local_path"]).convert("RGB")
        except Exception:
            continue
        im.thumbnail((300, 300))
        px = list(im.getdata())
        hsv = list(im.convert("HSV").getdata())
        sat = [(h, sv, v) for h, sv, v in hsv if sv > 90 and v > 60]
        total = len(px)
        red = sum(1 for h, _, _ in sat if h < 15 or h > 235) / total
        green = sum(1 for h, _, _ in sat if 50 < h < 120) / total
        blue = sum(1 for h, _, _ in sat if 130 < h < 190) / total
        q = im.quantize(colors=5)
        pal = q.getpalette()[:15]
        counts = sorted(q.getcolors(), reverse=True)
        palette = [{"rgb": "#%02x%02x%02x" % tuple(pal[i * 3:i * 3 + 3]), "share": round(c / total, 3)} for c, i in counts]
        db.execute("INSERT INTO colour_profiles VALUES (?,?,?,?,?,?,?)",
                   (s["page_id"], s["position"], json.dumps(palette), round(red, 4), round(green, 4), round(blue, 4),
                    round(len(sat) / total, 4)))
        n += 1
    return n


def anniversaries(db, pages, trials=365):
    """Date echoes with a chance baseline. For each entity, how many publication dates share a
    month/day with one of its day-precise dates; then the same count when every publication date is
    shifted by the same random number of days (preserving the calendar pattern). p = share of shifts
    doing at least as well."""
    pub_days = []
    for rec, _, _ in pages:
        if rec.get("date"):
            d = date.fromisoformat(rec["date"])
            pub_days.append((rec["id"], d.timetuple().tm_yday if not (d.month == 2 and d.day == 29) else 59))
    rows = db.execute("SELECT id, name, data FROM entities WHERE data IS NOT NULL AND status!='rejected'").fetchall()
    rng = random.Random(17)
    n = 0
    for r in rows:
        try:
            dates = [x for x in json.loads(r["data"]).get("dates", []) if x.get("precision", 0) >= 11]
        except (ValueError, AttributeError):
            continue
        days = set()
        for x in dates:
            try:
                y, m, d = (int(v) for v in x["date"].lstrip("-").split("-")[:3])
                days.add(date(2001, m, d).timetuple().tm_yday)
            except ValueError:
                continue
        if not days:
            continue
        hits = [(pid, yd) for pid, yd in pub_days if yd in days]
        if not hits:
            continue
        shifts = [rng.randrange(1, 365) for _ in range(trials)]
        as_good = sum(1 for s in shifts if sum(((yd - 1 + s) % 365) + 1 in days for _, yd in pub_days) >= len(hits))
        p = (as_good + 1) / (trials + 1)
        expected = len(pub_days) * len(days) / 365
        for pid, _ in hits:
            db.execute("""INSERT INTO connections (kind, evidence_class, src_page, dst_page, entity_id, label, score, evidence)
                          VALUES (?,?,?,?,?,?,?,?)""",
                       ("date_echo", "speculative", pid, pid, r["id"], f"{r['name']}: shares a month/day with this publication",
                        round(p, 3), json.dumps({"matches": len(hits), "expected_by_chance": round(expected, 2),
                                                 "p_shift": round(p, 3), "entity_dates": dates[:6],
                                                 "note": "A coincidence of dates is not evidence of intent."})))
        n += len(hits)
    return n


def run(db=None, pages=None):
    db = db or connect()
    db.executescript(SCHEMA)
    pages = pages if pages is not None else load_pages()
    db.execute("DELETE FROM connections")
    counts = {"explicit_references": explicit_references(db, pages), "shared_entities": shared_entities(db),
              "repeated_phrases": repeated_phrases(db, pages), "visual_matches": visual_matches(db),
              "colour_profiles": colour_profiles(db), "date_echoes": anniversaries(db, pages)}
    db.commit()
    print("cross:", counts)
    return counts
