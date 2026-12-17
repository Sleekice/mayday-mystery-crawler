"""Download publication scans, OCR them with word positions, and tag languages.

Needs the Tesseract program (not just the Python package):
  macOS:  brew install tesseract tesseract-lang
  Ubuntu: sudo apt install tesseract-ocr tesseract-ocr-all
  Windows: https://github.com/UB-Mannheim/tesseract/wiki
"""
from __future__ import annotations

import io
import re
from pathlib import Path

from .store import connect, Http, load_pages, MEDIA, sha256

# Languages that plausibly appear in the ads. Only the ones installed are used.
WANTED = ["eng", "deu", "lat", "fra", "ita", "spa", "nld", "swe", "dan", "nor", "pol", "ces",
          "rus", "ell", "heb", "ara", "chi_sim", "chi_tra", "jpn", "kor"]
# Tesseract codes -> names used in the UI
NAMES = {"eng": "English", "deu": "German", "lat": "Latin", "fra": "French", "ita": "Italian",
         "spa": "Spanish", "nld": "Dutch", "swe": "Swedish", "dan": "Danish", "nor": "Norwegian",
         "pol": "Polish", "ces": "Czech", "rus": "Russian", "ell": "Greek", "heb": "Hebrew",
         "ara": "Arabic", "chi_sim": "Chinese", "chi_tra": "Chinese", "jpn": "Japanese", "kor": "Korean"}


def download(db=None, http=None, pages=None):
    db = db or connect()
    http = http or Http(db)
    pages = pages if pages is not None else load_pages()
    n_new = 0
    for rec, _, parsed in pages:
        pos = 0
        for m in parsed.image_properties:
            if m.get("role") != "publication" or not m.get("url"):
                continue
            pos += 1
            if db.execute("SELECT 1 FROM scans WHERE page_id=? AND position=? AND local_path IS NOT NULL",
                          (rec["id"], pos)).fetchone():
                continue
            status, body, ctype = http.get(m["url"], binary=True)
            if status != 200 or not body or not (ctype or "").startswith("image"):
                db.execute("INSERT OR REPLACE INTO scans (page_id, position, url) VALUES (?,?,?)",
                           (rec["id"], pos, m["url"]))
                continue
            ext = Path(m["url"]).suffix.lower() or ".jpg"
            path = MEDIA / rec["id"] / f"{pos:02d}{ext}"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            w = h = None
            try:
                from PIL import Image
                with Image.open(io.BytesIO(body)) as im:
                    w, h = im.size
            except Exception:
                pass
            db.execute("INSERT OR REPLACE INTO scans (page_id, position, url, local_path, width, height, sha256) VALUES (?,?,?,?,?,?,?)",
                       (rec["id"], pos, m["url"], str(path), w, h, sha256(body)))
            n_new += 1
        db.commit()
    total = db.execute("SELECT COUNT(*), SUM(local_path IS NOT NULL) FROM scans").fetchone()
    print(f"scans: {n_new} downloaded now; {total[1] or 0}/{total[0]} available locally")


def installed_langs():
    import pytesseract
    have = set(pytesseract.get_languages(config=""))
    return [l for l in WANTED if l in have] or ["eng"]


def ocr(db=None, redo=False, langs=None):
    import pytesseract
    from PIL import Image, ImageOps
    db = db or connect()
    langs = langs or installed_langs()
    print(f"ocr: languages {'+'.join(langs)}")
    rows = db.execute("SELECT * FROM scans WHERE local_path IS NOT NULL" + ("" if redo else " AND ocr_done=0")).fetchall()
    for i, s in enumerate(rows, 1):
        im = Image.open(s["local_path"])
        im = ImageOps.exif_transpose(im).convert("L")
        scale = 2 if max(im.size) < 1600 else 1     # small scans read much better upscaled
        if scale > 1:
            im = im.resize((im.width * scale, im.height * scale))
        d = pytesseract.image_to_data(im, lang="+".join(langs), output_type=pytesseract.Output.DICT, config="--psm 3")
        blocks: dict[tuple, dict] = {}
        for j, word in enumerate(d["text"]):
            if not word.strip() or float(d["conf"][j]) < 0:
                continue
            key = (d["block_num"][j], d["par_num"][j], d["line_num"][j])
            b = blocks.setdefault(key, {"words": [], "conf": [], "x0": 1e9, "y0": 1e9, "x1": 0, "y1": 0})
            b["words"].append(word)
            b["conf"].append(float(d["conf"][j]))
            x, y, w, h = (d[k][j] for k in ("left", "top", "width", "height"))
            b["x0"], b["y0"] = min(b["x0"], x), min(b["y0"], y)
            b["x1"], b["y1"] = max(b["x1"], x + w), max(b["y1"], y + h)
        db.execute("DELETE FROM ocr_blocks WHERE page_id=? AND position=?", (s["page_id"], s["position"]))
        for k, (key, b) in enumerate(sorted(blocks.items()), 1):
            text = " ".join(b["words"])
            conf = sum(b["conf"]) / len(b["conf"])
            if conf < 30 and len(text) < 4:      # specks and border noise
                continue
            db.execute("INSERT INTO ocr_blocks VALUES (?,?,?,?,?,?,?,?,?,?)", (
                s["page_id"], s["position"], k, text, conf,
                int(b["x0"] / scale), int(b["y0"] / scale), int((b["x1"] - b["x0"]) / scale),
                int((b["y1"] - b["y0"]) / scale), _confident(text)))
        db.execute("UPDATE scans SET ocr_done=1 WHERE page_id=? AND position=?", (s["page_id"], s["position"]))
        db.commit()
        if i % 10 == 0 or i == len(rows):
            print(f"  {i}/{len(rows)} scans read")


# ------------------------------------------------------------ language detection

def _confident(text):
    lang, conf = detect(text)
    return lang if conf >= 0.5 else None

_detector = None


def detect(text: str):
    """(language name, confidence) or (None, 0). Uses lingua if installed."""
    global _detector
    letters = re.sub(r"[^\w]", "", text)
    if len(letters) < 12:
        # Scripts are unambiguous even for a single word
        if re.search(r"[\u4e00-\u9fff]", text): return "Chinese", 0.9
        if re.search(r"[\u0590-\u05ff]", text): return "Hebrew", 0.9
        if re.search(r"[\u0370-\u03ff]", text): return "Greek", 0.9
        if re.search(r"[\u0400-\u04ff]", text): return "Russian", 0.7
        if re.search(r"[\u0600-\u06ff]", text): return "Arabic", 0.9
        return None, 0.0
    try:
        from lingua import LanguageDetectorBuilder
    except ImportError:
        return None, 0.0
    if _detector is None:
        from lingua import Language as L
        _detector = LanguageDetectorBuilder.from_languages(*[getattr(L, n) for n in (
            "ENGLISH", "GERMAN", "LATIN", "FRENCH", "ITALIAN", "SPANISH", "PORTUGUESE", "DUTCH",
            "SWEDISH", "DANISH", "BOKMAL", "POLISH", "RUSSIAN", "GREEK", "HEBREW",
            "ARABIC", "CHINESE", "JAPANESE", "KOREAN") if hasattr(L, n)]).build()
    vals = _detector.compute_language_confidence_values(text)
    if not vals:
        return None, 0.0
    top = vals[0]
    return top.language.name.title(), float(top.value)


def comment_languages(db=None, pages=None):
    """Language of each comment, plus quoted or line-level stretches that are not English."""
    db = db or connect()
    pages = pages if pages is not None else load_pages()
    db.execute("DELETE FROM languages")
    found = 0
    for rec, _, parsed in pages:
        for c in parsed.comments:
            lang, conf = detect(c["text"])
            if lang:
                db.execute("INSERT INTO languages VALUES (?,?,?,?,?,?)", (rec["id"], c["n"], "comment", lang, conf, None))
            pieces = re.findall(r'"([^"]{6,200})"|\u201c([^\u201d]{6,200})\u201d', c["text"])
            pieces = [a or b for a, b in pieces] + [ln for ln in c["text"].split("\n") if len(ln.strip()) >= 6]
            seen = set()
            for p in pieces:
                l2, c2 = detect(p)
                if l2 and l2 != "English" and c2 >= 0.3 and p not in seen:
                    seen.add(p)
                    found += 1
                    db.execute("INSERT INTO languages VALUES (?,?,?,?,?,?)", (rec["id"], c["n"], "span", l2, c2, p.strip()[:200]))
    db.commit()
    print(f"languages: {found} non-English stretches found in comments")
