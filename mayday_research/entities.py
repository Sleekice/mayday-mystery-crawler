"""Find people, places, groups, events, works and Bible references in comments,
in OCR text from the scans, in your transcriptions, and in each page's own text.

Three methods, all recorded on each mention:
  gazetteer  names from gazetteer.json (add your own; it is just a list)
  scripture  Bible references like "Daniel 7:25", "Rev. 12:14", "Dan 12"
  spacy      general named-entity recognition, if spaCy is installed:
             pip install spacy && python -m spacy download en_core_web_sm

Every entity and mention starts as "proposed". Your decisions in the explorer's
Review tab are what make something "confirmed" or "rejected", and re-running
this never overwrites a decision.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .store import connect, load_pages

GAZ = json.loads((Path(__file__).with_name("gazetteer.json")).read_text(encoding="utf-8"))

BOOKS = {  # canonical: variants
    "Genesis": "Gen|Gn", "Exodus": "Exod|Ex", "Leviticus": "Lev", "Numbers": "Num", "Deuteronomy": "Deut|Dt",
    "Joshua": "Josh", "Judges": "Judg", "Ruth": "", "1 Samuel": "1 Sam", "2 Samuel": "2 Sam", "1 Kings": "1 Kgs",
    "2 Kings": "2 Kgs", "1 Chronicles": "1 Chr", "2 Chronicles": "2 Chr", "Ezra": "", "Nehemiah": "Neh",
    "Esther": "Esth", "Job": "", "Psalms": "Psalm|Ps|Psa", "Proverbs": "Prov", "Ecclesiastes": "Eccl|Eccles",
    "Song of Solomon": "Song of Songs|Canticles", "Isaiah": "Isa", "Jeremiah": "Jer", "Lamentations": "Lam",
    "Ezekiel": "Ezek", "Daniel": "Dan", "Hosea": "Hos", "Joel": "", "Amos": "", "Obadiah": "Obad", "Jonah": "",
    "Micah": "Mic", "Nahum": "Nah", "Habakkuk": "Hab", "Zephaniah": "Zeph", "Haggai": "Hag", "Zechariah": "Zech",
    "Malachi": "Mal", "Matthew": "Matt|Mt", "Mark": "Mk", "Luke": "Lk", "John": "Jn", "Acts": "",
    "Romans": "Rom", "1 Corinthians": "1 Cor", "2 Corinthians": "2 Cor", "Galatians": "Gal", "Ephesians": "Eph",
    "Philippians": "Phil", "Colossians": "Col", "1 Thessalonians": "1 Thess", "2 Thessalonians": "2 Thess",
    "1 Timothy": "1 Tim", "2 Timothy": "2 Tim", "Titus": "", "Philemon": "Philem", "Hebrews": "Heb",
    "James": "Jas", "1 Peter": "1 Pet", "2 Peter": "2 Pet", "1 John": "1 Jn", "2 John": "", "3 John": "",
    "Jude": "", "Revelation": "Rev|Revelations|Apocalypse", "Tobit": "Tob", "Judith": "Jdt", "Wisdom": "Wis",
    "Sirach": "Ecclus|Sir", "Baruch": "Bar", "1 Maccabees": "1 Macc", "2 Maccabees": "2 Macc",
}
_variants = {}
for canon, alts in BOOKS.items():
    names = [canon] + [a for a in alts.split("|") if a]
    for n in names:
        _variants[n.lower()] = canon
        num = re.match(r"([1-3]) (.+)", n)
        if num:  # "1 Cor", "1Cor", "I Cor", "First Corinthians"
            roman = ["I", "II", "III"][int(num[1]) - 1]
            ordinal = ["First", "Second", "Third"][int(num[1]) - 1]
            for alt in (f"{num[1]}{num[2]}", f"{roman} {num[2]}", f"{ordinal} {num[2]}"):
                _variants[alt.lower()] = canon
_book_rx = "|".join(sorted((re.escape(v) for v in _variants), key=len, reverse=True))
# Chapter required. "John 3:16", "Dan. 7:25-27", "Revelation 12", "Daniel chapter 7"
SCRIPTURE = re.compile(rf"\b({_book_rx})\.?\s+(?:chapter\s+|ch\.?\s*)?(\d{{1,3}})(?:\s*[:.,]\s*(\d{{1,3}})(?:\s*[-\u2013]\s*(\d{{1,3}}))?)?\b", re.I)
# Words that are also book names and need a verse to count
NEED_VERSE = {"Job", "Acts", "Mark", "John", "James", "Jude", "Numbers", "Ruth", "Amos", "Joel", "Titus",
              "Wisdom", "Lamentations", "Judges"}


def scripture_refs(text: str):
    for m in SCRIPTURE.finditer(text):
        canon = _variants.get(re.sub(r"\s+", " ", m[1].lower().rstrip(".")))
        if not canon:
            continue
        capitalized = re.search(r"[A-Za-z]", m[1])[0].isupper()
        if not m[3] and (canon in NEED_VERSE or not capitalized):
            continue
        ref = f"{canon} {int(m[2])}" + (f":{int(m[3])}" if m[3] else "") + (f"-{int(m[4])}" if m[4] else "")
        yield m.start(), m.end(), ref


# ------------------------------------------------------------------ coordinates, numbers, dates

_NS = r"(?P<{0}h>[NS]|North|South)"
_EW = r"(?P<{0}h>[EW]|East|West)"
COORD_DECIMAL = re.compile(
    r"(?<![\d.])(?P<lat>\d{1,2}(?:\.\d+)?)\s*(?:°|deg\.?)?\s*" + _NS.format("lat") + r"\.?\s*,?\s*(?:and\s+|by\s+)?"
    r"(?P<lon>\d{1,3}(?:\.\d+)?)\s*(?:°|deg\.?)?\s*" + _EW.format("lon") + r"\b", re.I)
COORD_DMS = re.compile(
    r"(?P<la>\d{1,2})\s*°\s*(?P<lam>\d{1,2})\s*['\u2032]\s*(?:(?P<las>\d{1,2}(?:\.\d+)?)\s*[\"\u2033])?\s*(?P<lah>[NS])\.?,?\s*"
    r"(?P<lo>\d{1,3})\s*°\s*(?P<lom>\d{1,2})\s*['\u2032]\s*(?:(?P<los>\d{1,2}(?:\.\d+)?)\s*[\"\u2033])?\s*(?P<loh>[EW])\b", re.I)
COORD_URL = re.compile(r"(?:latitude|lat|mlat)=(?P<lat>-?\d{1,2}\.\d+).{0,80}?(?:longitude|lon|lng|mlon)=(?P<lon>-?\d{1,3}\.\d+)"
                       r"|(?:@|[?&](?:ll|sll|cbll|q|center|daddr|saddr)=)(?P<lat2>-?\d{1,2}\.\d{3,}),\+?(?P<lon2>-?\d{1,3}\.\d{3,})", re.I)
COORD_INFO: dict[str, dict] = {}     # entity name -> {"lat","lon","alternatives","source"}


def _signed(v, h):
    return -v if h[0].upper() in "SW" else v


def coordinates(text: str, source: str = "text"):
    """Explicit coordinates. Decimal-looking values like '40.40 N, 73.50 W' are ambiguous
    (decimal degrees, or 40°40'?): the decimal reading is primary, the other kept as an alternative."""
    for m in COORD_DECIMAL.finditer(text):
        lat, lon = float(m["lat"]), float(m["lon"])
        if lat > 90 or lon > 180:
            continue
        la, lo = _signed(lat, m["lath"]), _signed(lon, m["lonh"])
        name = f"{m['lat']} {m['lath'][0].upper()}, {m['lon']} {m['lonh'][0].upper()}"
        alts = []
        fl, fo = m["lat"].partition(".")[2], m["lon"].partition(".")[2]
        if fl and fo and len(fl) <= 2 and len(fo) <= 2 and int(fl) < 60 and int(fo) < 60:
            dm = (_signed(int(lat) + int(fl.ljust(2, "0")) / 60, m["lath"]), _signed(int(lon) + int(fo.ljust(2, "0")) / 60, m["lonh"]))
            alts.append({"reading": "degrees and minutes", "lat": round(dm[0], 5), "lon": round(dm[1], 5)})
        COORD_INFO[name] = {"lat": la, "lon": lo, "reading": "decimal degrees", "alternatives": alts, "source": source}
        yield m.start(), m.end(), name
    for m in COORD_DMS.finditer(text):
        lat = int(m["la"]) + int(m["lam"]) / 60 + float(m["las"] or 0) / 3600
        lon = int(m["lo"]) + int(m["lom"]) / 60 + float(m["los"] or 0) / 3600
        name = " ".join(m.group(0).split())
        COORD_INFO[name] = {"lat": _signed(lat, m["lah"]), "lon": _signed(lon, m["loh"]), "reading": "degrees, minutes, seconds",
                            "alternatives": [], "source": source}
        yield m.start(), m.end(), name
    for m in COORD_URL.finditer(text):
        lat, lon = float(m["lat"] or m["lat2"]), float(m["lon"] or m["lon2"])
        if abs(lat) > 90 or abs(lon) > 180 or (abs(lat) < 0.5 and abs(lon) < 0.5):
            continue
        name = f"{lat:.4f}, {lon:.4f}"
        COORD_INFO[name] = {"lat": lat, "lon": lon, "reading": "map link parameters", "alternatives": [], "source": "url"}
        yield m.start(), m.end(), name


CONSTANTS = [(r"3\.14159\d*|3\.1415(?!\d)|3\.141(?!\d)", "π (pi)"), (r"1\.6180\d*|1\.618(?!\d)", "φ (golden ratio)"),
             (r"0\.6180\d*|0\.618(?!\d)", "1/φ (golden ratio conjugate)"), (r"2\.71828\d*|2\.718(?!\d)", "e (Euler's number)"),
             (r"1\.41421\d*|1\.414(?!\d)", "√2"), (r"1\.73205\d*", "√3"), (r"0\.57721\d*", "Euler–Mascheroni constant γ"),
             (r"0\.91596\d*|0\.9159(?!\d)", "Catalan's constant G"), (r"1\.20205\d*", "Apéry's constant ζ(3)"),
             (r"6\.674\d*", "gravitational constant G (×10⁻¹¹)"), (r"299,?792,?458", "speed of light (m/s)")]
_CONST_RX = [(re.compile(r"(?<![\d.])(?:" + rx + r")"), name) for rx, name in CONSTANTS]
JULIAN = re.compile(r"(?<![\d.])(2[34]\d{5}(?:\.\d+)?)(?![\d.])")
NUMBER_INFO: dict[str, dict] = {}


def jd_to_utc(jd: float) -> str:
    """Julian Day -> proleptic Gregorian date and time (UTC), Fliegel & Van Flandern."""
    z = int(jd + 0.5)
    f = jd + 0.5 - z
    a = z
    if z >= 2299161:
        alpha = int((z - 1867216.25) / 36524.25)
        a = z + 1 + alpha - alpha // 4
    b = a + 1524
    c = int((b - 122.1) / 365.25)
    d = int(365.25 * c)
    e = int((b - d) / 30.6001)
    day = b - d - int(30.6001 * e)
    month = e - 1 if e < 14 else e - 13
    year = c - 4716 if month > 2 else c - 4715
    minutes = round(f * 1440)
    return f"{year:04d}-{month:02d}-{day:02d} {minutes // 60:02d}:{minutes % 60:02d} UTC"


def numbers(text: str):
    for rx, name in _CONST_RX:
        for m in rx.finditer(text):
            NUMBER_INFO[name] = {"kind": "constant"}
            yield m.start(), m.end(), name
    for m in JULIAN.finditer(text):
        jd = float(m[1])
        utc = jd_to_utc(jd)
        name = f"JD {m[1]}"
        NUMBER_INFO[name] = {"kind": "julian_day", "utc": utc,
                             "note": "a 7-digit number starting 23/24 read as a Julian Day; it may be something else"}
        yield m.start(), m.end(), name


def _gaz_patterns():
    pats = []
    for kind, items in GAZ.items():
        for it in items:
            for alias in [it["name"]] + it.get("aliases", []):
                # case-sensitive so "worms" (the animal) or "mark" (verb) never match
                forms = [alias] + ([alias.upper()] if len(alias) >= 4 and alias.upper() != alias else [])
                body = "|".join(re.escape(f).replace(r"\ ", r"\s+") for f in forms)
                rx = re.compile(r"(?<![\w-])(?:" + body + r")(?![\w-])")
                conf = 0.8 if alias == it["name"] or " " in alias else 0.55
                pats.append((kind, it["name"], rx, conf))
    return pats


_PATS = _gaz_patterns()
SPACY_KINDS = {"PERSON": "person", "GPE": "place", "LOC": "place", "FAC": "place", "ORG": "group",
               "NORP": "group", "EVENT": "event", "WORK_OF_ART": "work"}
# kinds that are matched to Wikidata; coordinates, numbers and Bible references are computed locally
LINKABLE = ("person", "place", "group", "event", "work", "concept")
_nlp = None


def _spacy():
    global _nlp
    if _nlp is None:
        try:
            import spacy
            for model in ("en_core_web_trf", "en_core_web_lg", "en_core_web_md", "en_core_web_sm"):
                try:
                    _nlp = spacy.load(model)
                    print(f"entities: using spaCy {model}")
                    break
                except OSError:
                    continue
        except ImportError:
            pass
        if _nlp is None:
            _nlp = False
            print("entities: spaCy not installed; using gazetteer + scripture only")
    return _nlp or None


def _clean(name: str) -> str:
    name = re.sub(r"['\u2019]s$", "", name.strip(" .,;:\"'()[]"))
    return re.sub(r"^(the|The)\s+", "", re.sub(r"\s+", " ", name))


def find(text: str, use_spacy: bool = True):
    """Yield (kind, name, start, end, method, confidence)."""
    taken = []
    for s, e, ref in scripture_refs(text):
        taken.append((s, e))
        yield "scripture", ref, s, e, "scripture", 0.9
    for s, e, name in coordinates(text):
        if not any(a < e and s < b for a, b in taken):
            taken.append((s, e))
            yield "coordinate", name, s, e, "coordinate", 0.9
    for s, e, name in numbers(text):
        if not any(a < e and s < b for a, b in taken):
            taken.append((s, e))
            yield "number", name, s, e, "number", 0.6 if name.startswith("JD") else 0.75
    hits = []
    for kind, name, rx, conf in _PATS:
        for m in rx.finditer(text):
            hits.append((m.end() - m.start(), m.start(), m.end(), kind, name, conf))
    for _, s, e, kind, name, conf in sorted(hits, key=lambda h: (-h[0], h[1])):   # longest match wins
        if any(a < e and s < b for a, b in taken):
            continue
        taken.append((s, e))
        yield kind, name, s, e, "gazetteer", conf
    nlp = _spacy() if use_spacy else None
    if nlp and len(text) > 3:
        for ent in nlp(text[:100000]).ents:
            kind = SPACY_KINDS.get(ent.label_)
            if not kind or any(s <= ent.start_char < e or ent.start_char <= s < ent.end_char for s, e in taken):
                continue
            name = _clean(ent.text)
            if len(name) < 3 or not re.search(r"[A-Z]", name) or re.fullmatch(r"[\d\W]+", name):
                continue
            yield kind, name, ent.start_char, ent.end_char, "spacy", 0.4


def _entity_id(db, kind, name):
    db.execute("INSERT OR IGNORE INTO entities (kind, name) VALUES (?,?)", (kind, name))
    return db.execute("SELECT id FROM entities WHERE kind=? AND name=?", (kind, name)).fetchone()[0]


def _quote(text, s, e, pad=90):
    a, b = max(0, s - pad), min(len(text), e + pad)
    return ("…" if a else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else "")


def run(db=None, pages=None, use_spacy=True):
    db = db or connect()
    pages = pages if pages is not None else load_pages()
    # Drop unreviewed machine mentions; keep anything you've decided on.
    db.execute("DELETE FROM mentions WHERE status='proposed'")
    n = 0

    def add(kind, name, page_id, comment_n, source, s, e, quote, method, conf, scan=None, box=(None,) * 4):
        nonlocal n
        eid = _entity_id(db, kind, name)
        cur = db.execute("""INSERT OR IGNORE INTO mentions (entity_id, page_id, comment_n, source, span_start, span_end,
                     quote, scan_position, x, y, w, h, method, confidence) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (eid, page_id, comment_n, source, s, e, quote, scan, *box, method, conf))
        n += cur.rowcount

    for rec, _, parsed in pages:
        if parsed.body_text:
            for kind, name, s, e, method, conf in find(parsed.body_text, use_spacy):
                add(kind, name, rec["id"], None, "body", s, e, _quote(parsed.body_text, s, e), method, conf)
        for c in parsed.comments:
            for kind, name, s, e, method, conf in find(c["text"], use_spacy):
                add(kind, name, rec["id"], c["n"], "comment", s, e, _quote(c["text"], s, e), method, conf)
    # Scans: prefer your transcription; otherwise OCR blocks (which carry a box for the evidence crop)
    for t in db.execute("SELECT * FROM transcriptions").fetchall():
        for kind, name, s, e, method, conf in find(t["text"], use_spacy):
            add(kind, name, t["page_id"], None, "transcription", s, e, _quote(t["text"], s, e), method, conf, t["position"])
    transcribed = {(r[0], r[1]) for r in db.execute("SELECT page_id, position FROM transcriptions")}
    for b in db.execute("SELECT * FROM ocr_blocks").fetchall():
        if (b["page_id"], b["position"]) in transcribed:
            continue
        for kind, name, s, e, method, conf in find(b["text"], use_spacy):
            add(kind, name, b["page_id"], None, "ocr", s + b["block"] * 10000, e + b["block"] * 10000,
                b["text"], method, conf * min(1, (b["conf"] or 50) / 80), b["position"], (b["x"], b["y"], b["w"], b["h"]))
    # Coordinates found in attachment URLs (map links), owned by their comment
    try:
        att = db.execute("SELECT page_id, comment_n, url FROM attachments WHERE url IS NOT NULL AND kind != 'hidden_link'").fetchall()
    except Exception:
        att = []
    for a in att:
        for s, e, name in coordinates(a["url"], source="url"):
            add("coordinate", name, a["page_id"], a["comment_n"] or None, "attachment", None, None,
                a["url"][:200], "coordinate-url", 0.9)
    for name, info in COORD_INFO.items():
        db.execute("""UPDATE entities SET lat=?, lon=?, coord_source=?, alternatives=?,
                      data=COALESCE(data, ?) WHERE kind='coordinate' AND name=?""",
                   (info["lat"], info["lon"], "explicit:" + info["source"], json.dumps(info["alternatives"]),
                    json.dumps({"reading": info["reading"]}), name))
    for name, info in NUMBER_INFO.items():
        db.execute("UPDATE entities SET data=? WHERE kind='number' AND name=?", (json.dumps(info), name))
    for kind in ("coordinate", "number", "scripture"):
        db.execute("UPDATE entities SET category=? WHERE kind=? AND category IS NULL", (kind, kind))
    # Forget entities that no longer have any mention and were never reviewed
    db.execute("""DELETE FROM entities WHERE status='proposed'
                  AND id NOT IN (SELECT DISTINCT entity_id FROM mentions)""")
    db.commit()
    by_kind = dict(db.execute("""SELECT e.kind, COUNT(DISTINCT e.id) FROM entities e JOIN mentions m ON m.entity_id=e.id
                                 WHERE e.status!='rejected' GROUP BY e.kind""").fetchall())
    print(f"entities: {n} new mentions; entities by kind {by_kind}")


def apply_review(path, db=None):
    """Import decisions exported from the explorer's Review tab."""
    db = db or connect()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for d in data.get("entities", []):
        db.execute("UPDATE entities SET status=? WHERE kind=? AND name=?", (d["status"], d["kind"], d["name"]))
        if d.get("qid") is not None:
            db.execute("UPDATE entities SET qid=?, data=NULL, lat=NULL, lon=NULL WHERE kind=? AND name=? AND IFNULL(qid,'')!=?",
                       (d["qid"] or None, d["kind"], d["name"], d["qid"] or ""))
    for d in data.get("mentions", []):
        db.execute("UPDATE mentions SET status=? WHERE id=?", (d["status"], d["id"]))
    for d in data.get("transcriptions", []):
        db.execute("INSERT OR REPLACE INTO transcriptions VALUES (?,?,?,?)",
                   (d["page_id"], d["position"], d["text"], d.get("language")))
    db.commit()
    print(f"review applied: {len(data.get('entities', []))} entities, {len(data.get('mentions', []))} mentions, "
          f"{len(data.get('transcriptions', []))} transcriptions")
