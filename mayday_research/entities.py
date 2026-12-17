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
