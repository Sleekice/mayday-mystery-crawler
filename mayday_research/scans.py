"""Download publication scans, OCR them with word positions, and tag languages.

Needs the Tesseract program (not just the Python package):
  macOS:  brew install tesseract tesseract-lang
  Ubuntu: sudo apt install tesseract-ocr tesseract-ocr-all
  Windows: https://github.com/UB-Mannheim/tesseract/wiki
"""
from __future__ import annotations

import io
import json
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


SCRIPTS = {"Greek": r"[\u0370-\u03ff\u1f00-\u1fff]", "Hebrew": r"[\u0590-\u05ff]", "Cyrillic": r"[\u0400-\u04ff]",
           "Arabic": r"[\u0600-\u06ff]", "CJK": r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]",
           "Cuneiform": r"[\U00012000-\U000123ff]", "Latin": r"[A-Za-z\u00c0-\u024f]"}
MATH = re.compile(r"[\u2200-\u22ff\u2190-\u21ff\u00b1\u00d7\u00f7\u00b0\u221a\u221e\u2248\u2260\u03c0\u03c6\u03a3]|\d\s*[\^=+\u00d7/]\s*\d")


def script_profile(text: str) -> dict:
    """Characters per writing system, plus math notation, in an OCR result."""
    prof = {k: len(re.findall(rx, text)) for k, rx in SCRIPTS.items()}
    prof = {k: v for k, v in prof.items() if v}
    m = len(MATH.findall(text))
    if m:
        prof["math"] = m
    return prof


def _variants(im):
    """Clean-ups of the same scan. The original file is never modified."""
    from PIL import ImageOps, ImageFilter
    g = ImageOps.exif_transpose(im).convert("L")
    scale = 2 if max(g.size) < 1600 else 1
    big = g.resize((g.width * scale, g.height * scale)) if scale > 1 else g
    yield "gray", big, scale
    contrast = ImageOps.autocontrast(big, cutoff=1)
    yield "autocontrast", contrast, scale
    hist = contrast.histogram()
    total = sum(hist)
    mean = sum(i * h for i, h in enumerate(hist)) / max(total, 1)
    yield "binary", contrast.filter(ImageFilter.MedianFilter(3)).point(lambda v: 255 if v > mean * 0.9 else 0), scale


def _blocks(d, scale):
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
    out = []
    for key, b in sorted(blocks.items()):
        text = " ".join(b["words"])
        conf = sum(b["conf"]) / len(b["conf"])
        if conf < 30 and len(text) < 4:
            continue
        out.append({"text": text, "conf": conf, "x": int(b["x0"] / scale), "y": int(b["y0"] / scale),
                    "w": int((b["x1"] - b["x0"]) / scale), "h": int((b["y1"] - b["y0"]) / scale)})
    return out


def ocr(db=None, redo=False, langs=None):
    """OCR every local scan with several clean-ups and page-layout modes; keep the best run's
    blocks in ocr_blocks and log every run in ocr_runs. All of it is machine output, never verified."""
    import pytesseract
    from PIL import Image
    db = db or connect()
    db.execute("""CREATE TABLE IF NOT EXISTS ocr_runs (page_id TEXT, position INTEGER, variant TEXT, psm INTEGER,
                  langs TEXT, words INTEGER, mean_conf REAL, chosen INTEGER, scripts TEXT, engine TEXT)""")
    langs = langs or installed_langs()
    engine = f"tesseract {pytesseract.get_tesseract_version()}"
    print(f"ocr: {engine}; languages {'+'.join(langs)}")
    rows = db.execute("SELECT * FROM scans WHERE local_path IS NOT NULL" + ("" if redo else " AND ocr_done=0")).fetchall()
    for i, s in enumerate(rows, 1):
        im = Image.open(s["local_path"])
        def read(img, scale, psm, lang):
            d = pytesseract.image_to_data(img, lang=lang, config=f"--psm {psm}", output_type=pytesseract.Output.DICT)
            blocks = _blocks(d, scale)
            words = sum(len(b["text"].split()) for b in blocks)
            conf = (sum(b["conf"] * len(b["text"].split()) for b in blocks) / words) if words else 0.0
            return blocks, words, conf

        # 1) choose the clean-up and layout mode with fast single-language passes
        probe = "eng" if "eng" in langs else langs[0]
        runs, images = [], {}
        for name, variant, scale in _variants(im):
            images[name] = (variant, scale)
            for psm in (3, 11):             # automatic layout; sparse text (ads scatter text around images)
                blocks, words, conf = read(variant, scale, psm, probe)
                runs.append({"variant": name, "psm": psm, "lang": probe, "blocks": blocks, "words": words, "conf": conf})
        pick = max(runs, key=lambda r: r["conf"] * min(1.0, r["words"] / 8))
        # 2) read the chosen version once with every installed language
        variant, scale = images[pick["variant"]]
        blocks, words, conf = read(variant, scale, pick["psm"], "+".join(langs))
        best = {"variant": pick["variant"], "psm": pick["psm"], "lang": "+".join(langs), "blocks": blocks,
                "words": words, "conf": conf}
        if words == 0 and pick["words"]:
            best = pick                     # the multilingual pass found nothing; keep the probe result
        runs.append(best)
        db.execute("DELETE FROM ocr_runs WHERE page_id=? AND position=?", (s["page_id"], s["position"]))
        for r in runs:
            text = " ".join(b["text"] for b in r["blocks"])
            db.execute("INSERT INTO ocr_runs VALUES (?,?,?,?,?,?,?,?,?,?)", (
                s["page_id"], s["position"], r["variant"], r["psm"], r["lang"], r["words"], round(r["conf"], 1),
                int(r is best), json.dumps(script_profile(text)), engine))
        db.execute("DELETE FROM ocr_blocks WHERE page_id=? AND position=?", (s["page_id"], s["position"]))
        for k, b in enumerate(best["blocks"], 1):
            db.execute("INSERT INTO ocr_blocks VALUES (?,?,?,?,?,?,?,?,?,?)", (
                s["page_id"], s["position"], k, b["text"], b["conf"], b["x"], b["y"], b["w"], b["h"], _confident(b["text"])))
        db.execute("UPDATE scans SET ocr_done=1 WHERE page_id=? AND position=?", (s["page_id"], s["position"]))
        db.commit()
        if i % 5 == 0 or i == len(rows):
            print(f"  {i}/{len(rows)} scans read")


def register_local_media(db=None, manifest=None):
    """Use scans already cached in the repository (media/source-manifest.json) without downloading."""
    from PIL import Image
    db = db or connect()
    manifest = manifest or (MEDIA.parent.parent / "media" / "source-manifest.json")
    if not Path(manifest).exists():
        print("scans: no media/source-manifest.json")
        return 0
    n = 0
    for m in json.loads(Path(manifest).read_text(encoding="utf-8")):
        path = Path(manifest).parent.parent / m["path"]
        if not path.exists():
            continue
        exists = db.execute("SELECT local_path FROM scans WHERE page_id=? AND position=?", (m["id"], m["n"])).fetchone()
        if exists and exists[0]:
            continue
        with Image.open(path) as im:
            w, h = im.size
        db.execute("INSERT OR REPLACE INTO scans (page_id, position, url, local_path, width, height, sha256) VALUES (?,?,?,?,?,?,?)",
                   (m["id"], m["n"], m["url"], str(path), w, h, sha256(path.read_bytes())))
        n += 1
    db.commit()
    print(f"scans: {n} cached repository images registered")
    return n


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


ENGLISH_COMMON = set("""the of and to in is it that was for on are as with his they at be this have from or one had by
word but not what all were we when your can said there use an each which she do how their if will up other about out many
then them these so some her would make like him into time has look two more write go see number no way could people my
than first been call who its now find long down day did get come made may part i you me he our us here just very also
does seems looks think know because only where why any those after before again same really maybe perhaps another""".split())


def _foreign_candidate(text: str) -> bool:
    """Worth asking the language detector? Skips URLs, key=value lines and mostly-English text."""
    t = text.strip()
    if "://" in t or "www." in t or re.match(r"^\s*\w+\s*=", t):
        return False
    words = re.findall(r"[^\W\d_]+", t.lower())
    if len(words) < 3:
        return False
    return sum(w in ENGLISH_COMMON for w in words) / len(words) < 0.2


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
                if not _foreign_candidate(p):
                    continue
                l2, c2 = detect(p)
                if l2 and l2 != "English" and c2 >= 0.55 and p not in seen:
                    seen.add(p)
                    found += 1
                    db.execute("INSERT INTO languages VALUES (?,?,?,?,?,?)", (rec["id"], c["n"], "span", l2, c2, p.strip()[:200]))
    db.commit()
    print(f"languages: {found} non-English stretches found in comments")
