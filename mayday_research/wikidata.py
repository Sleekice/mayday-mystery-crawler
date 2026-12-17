"""Link entities to Wikidata and pull in what's known about them.

link    pick the best Wikidata item for each name (proposed; you can override the
        QID in the explorer's Review tab)
enrich  life facts, places (with coordinates), works, inventions, books about them
echoes  historical dates of linked entities that share a month/day with a publication

Everything is cached in research.sqlite, so re-runs are fast and offline-safe.
"""
from __future__ import annotations

import json
import re
from urllib.parse import quote

from .store import connect, Http

API = "https://www.wikidata.org/w/api.php?format=json&"
SPARQL = "https://query.wikidata.org/sparql?format=json&query="

FACT_PROPS = {  # property: label shown in the UI
    "P31": "instance of", "P106": "occupation", "P140": "religion", "P27": "citizenship",
    "P135": "movement", "P101": "field of work", "P39": "position held", "P108": "employer",
    "P69": "educated at", "P737": "influenced by", "P1066": "student of", "P802": "student",
    "P26": "spouse", "P22": "father", "P25": "mother", "P17": "country", "P131": "located in",
    "P50": "author", "P407": "language", "P361": "part of", "P710": "participant", "P1080": "from fictional universe",
}
PLACE_PROPS = {"P19": "born in", "P20": "died in", "P119": "buried at", "P551": "lived in",
               "P276": "location", "P291": "published in", "P937": "worked in", "P840": "set in"}
DATE_PROPS = {"P569": "born", "P570": "died", "P571": "founded/created", "P576": "dissolved/ended",
              "P585": "took place", "P577": "published", "P580": "began", "P582": "ended",
              "P1191": "first performed", "P575": "discovered/invented"}
WORK_PROPS = {"P800": "notable work"}


def _claims(ent, prop):
    return ent.get("claims", {}).get(prop, [])


def _val(claim):
    return ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")


def _ids(ent, prop):
    return [v["id"] for v in map(_val, _claims(ent, prop)) if isinstance(v, dict) and "id" in v]


def _coords(ent):
    for c in _claims(ent, "P625"):
        v = _val(c)
        if isinstance(v, dict) and "latitude" in v:
            return v["latitude"], v["longitude"]
    return None


def _date(v):
    """Wikidata time -> (iso string, precision). Precision 11=day, 10=month, 9=year."""
    if not isinstance(v, dict) or "time" not in v:
        return None
    m = re.match(r"([+-])0*(\d+)-(\d\d)-(\d\d)", v["time"])
    if not m:
        return None
    year = int(m[2]) * (-1 if m[1] == "-" else 1)
    p = v.get("precision", 9)
    julian = str(v.get("calendarmodel", "")).endswith("Q1985786")
    return (f"{year:04d}" + (f"-{m[3]}" if p >= 10 else "") + (f"-{m[4]}" if p >= 11 else "")), p, julian


def get_entities(http, ids, props="labels|descriptions|claims|sitelinks"):
    out = {}
    ids = [i for i in dict.fromkeys(ids) if i]
    for i in range(0, len(ids), 50):
        chunk = "|".join(ids[i:i + 50])
        data = http.json(API + f"action=wbgetentities&ids={chunk}&props={props}&languages=en&sitefilter=enwiki")
        out.update((data or {}).get("entities", {}))
    return out


def _label(ent):
    return ((ent or {}).get("labels", {}).get("en") or {}).get("value")


def _desc(ent):
    return ((ent or {}).get("descriptions", {}).get("en") or {}).get("value", "")


def _hints():
    from .entities import GAZ
    return {(k, it["name"]): it.get("hint") for k, items in GAZ.items() for it in items}


def ranked(kind, name, hint, candidates):
    """Every candidate with a score and the reasons for it, best first."""
    out = []
    words = [w.lower() for w in re.findall(r"\w+", hint or "") if len(w) > 2]
    for i, c in enumerate(candidates):
        reasons, score = [], 0.3 - 0.03 * i
        if kind == "person" and "Q5" in _ids(c, "P31"):
            score += 0.25; reasons.append("is a human")
        if kind == "place" and _coords(c):
            score += 0.25; reasons.append("has coordinates")
        if (_label(c) or "").lower() == name.lower():
            score += 0.15; reasons.append("exact label")
        if words and any(w in _desc(c).lower() for w in words):
            score += 0.3; reasons.append(f"description matches '{hint}'")
        out.append({"qid": c["id"], "label": _label(c), "description": _desc(c), "score": round(min(score, 0.99), 2),
                    "reasons": reasons})
    return sorted(out, key=lambda x: -x["score"])


def choose(kind, name, hint, candidates):
    """Pick a Wikidata item from search results. Returns (qid, confidence) or (None, 0)."""
    def ok(ent):
        if kind == "person":
            return "Q5" in _ids(ent, "P31")
        if kind == "place":
            return _coords(ent) is not None
        return True
    fits = [c for c in candidates if ok(c)]
    if not fits:
        return None, 0
    if hint:
        words = [w.lower() for w in re.findall(r"\w+", hint) if len(w) > 2]
        for c in fits:
            d = _desc(c).lower()
            if any(w in d for w in words):
                return c["id"], 0.85
    exact = [c for c in fits if (_label(c) or "").lower() == name.lower()]
    return (exact or fits)[0]["id"], 0.6 if exact else 0.45


def link(db=None, http=None):
    db = db or connect()
    http = http or Http(db)
    hints = _hints()
    rows = db.execute("""SELECT id, kind, name FROM entities WHERE qid IS NULL AND status!='rejected'
                         AND kind IN ('person','place','group','event','work','concept')""").fetchall()
    print(f"wikidata link: {len(rows)} entities to look up")
    linked = 0
    for i, r in enumerate(rows, 1):
        res = http.json(API + "action=wbsearchentities&language=en&limit=7&type=item&search=" + quote(r["name"]))
        ids = [s["id"] for s in (res or {}).get("search", [])]
        cands = get_entities(http, ids, "labels|descriptions|claims") if ids else {}
        cand_list = [cands[q] for q in ids if q in cands]
        qid, conf = choose(r["kind"], r["name"], hints.get((r["kind"], r["name"])), cand_list)
        alts = ranked(r["kind"], r["name"], hints.get((r["kind"], r["name"])), cand_list)
        # Kept even when one is chosen: the choice is a proposal, never treated as correct.
        db.execute("UPDATE entities SET alternatives=? WHERE id=?",
                   (json.dumps({"chosen": qid, "confidence": conf, "candidates": alts[:5]}), r["id"]))
        if qid:
            db.execute("UPDATE entities SET qid=? WHERE id=?", (qid, r["id"]))
            linked += 1
        if i % 25 == 0:
            db.commit()
            print(f"  {i}/{len(rows)}")
    db.commit()
    print(f"wikidata link: {linked} linked")


def enrich(db=None, http=None, books=True, refresh=False):
    db = db or connect()
    http = http or Http(db)
    rows = db.execute("SELECT * FROM entities WHERE qid IS NOT NULL AND status!='rejected' AND kind NOT IN ('coordinate','number','scripture')"
                      + ("" if refresh else " AND data IS NULL")).fetchall()
    print(f"wikidata enrich: {len(rows)} entities")
    ents = get_entities(http, [r["qid"] for r in rows])
    # labels and coordinates for everything they point at
    ref_ids = set()
    for e in ents.values():
        for p in list(FACT_PROPS) + list(PLACE_PROPS) + list(WORK_PROPS):
            ref_ids.update(_ids(e, p))
    refs = get_entities(http, list(ref_ids), "labels|descriptions|claims")
    for r in rows:
        e = ents.get(r["qid"])
        if not e:
            continue
        data = {"qid": r["qid"], "label": _label(e), "description": _desc(e),
                "wikipedia": (e.get("sitelinks", {}).get("enwiki") or {}).get("title"),
                "image": None, "facts": {}, "places": [], "dates": [], "works": [], "inventions": [], "books": []}
        img = [_val(c) for c in _claims(e, "P18")]
        if img and isinstance(img[0], str):
            data["image"] = "https://commons.wikimedia.org/wiki/Special:FilePath/" + quote(img[0].replace(" ", "_")) + "?width=480"
        for p, lab in FACT_PROPS.items():
            vals = [_label(refs.get(q)) for q in _ids(e, p)]
            vals = [v for v in vals if v]
            if vals and p != "P31":
                data["facts"][lab] = vals[:12]
        for p, lab in PLACE_PROPS.items():
            for q in _ids(e, p):
                c = _coords(refs.get(q, {}))
                data["places"].append({"role": lab, "qid": q, "label": _label(refs.get(q)),
                                       "lat": c[0] if c else None, "lon": c[1] if c else None})
        for p, lab in DATE_PROPS.items():
            for c in _claims(e, p):
                d = _date(_val(c))
                if d:
                    data["dates"].append({"prop": p, "label": lab, "date": d[0], "precision": d[1], "julian": d[2]})
        for q in _ids(e, "P800"):
            data["works"].append({"qid": q, "label": _label(refs.get(q)), "note": "notable work"})
        if r["kind"] == "person":
            _sparql_works(http, r["qid"], data)
        if books and r["kind"] in ("person", "event", "work", "group", "place", "concept"):
            data["books"] = _books(http, data["label"] or r["name"])
        latlon = _coords(e)
        if not latlon and r["kind"] == "event":
            latlon = next(((p["lat"], p["lon"]) for p in data["places"] if p["lat"] is not None), None)
        if not latlon and r["kind"] == "place":
            latlon = _nominatim(http, r["name"])
        db.execute("UPDATE entities SET data=?, lat=?, lon=?, coord_source=? WHERE id=?",
                   (json.dumps(data, ensure_ascii=False), latlon[0] if latlon else None,
                    latlon[1] if latlon else None, ("inferred:wikidata" if latlon else None), r["id"]))
    db.commit()
    print("wikidata enrich: done")


def _sparql_works(http, qid, data):
    q = f"""SELECT ?x ?xLabel ?kind (MIN(?d) AS ?date) WHERE {{
      {{ ?x wdt:P61 wd:{qid} . BIND("invention or discovery" AS ?kind) }}
      UNION {{ ?x wdt:P50 wd:{qid} . BIND("written" AS ?kind) }}
      UNION {{ ?x wdt:P86 wd:{qid} . BIND("composed" AS ?kind) }}
      UNION {{ ?x wdt:P170 wd:{qid} . BIND("created" AS ?kind) }}
      OPTIONAL {{ ?x wdt:P577|wdt:P571|wdt:P575 ?d }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }} GROUP BY ?x ?xLabel ?kind ORDER BY ?date LIMIT 80"""
    res = http.json(SPARQL + quote(q))
    seen = {w["qid"] for w in data["works"]}
    for b in ((res or {}).get("results") or {}).get("bindings", []):
        x = b["x"]["value"].rsplit("/", 1)[-1]
        label = b.get("xLabel", {}).get("value")
        if x in seen or not label or re.fullmatch(r"Q\d+", label):
            continue
        seen.add(x)
        item = {"qid": x, "label": label, "note": b["kind"]["value"],
                "date": (b.get("date", {}).get("value") or "")[:10] or None}
        (data["inventions"] if "invention" in item["note"] else data["works"]).append(item)


def _books(http, name):
    out = []
    for q in (f'subject:"{name}"', f'"{name}"'):
        res = http.json("https://openlibrary.org/search.json?limit=15&fields=title,author_name,first_publish_year,key&q=" + quote(q))
        for d in (res or {}).get("docs", []):
            out.append({"title": d.get("title"), "authors": (d.get("author_name") or [])[:3],
                        "year": d.get("first_publish_year"), "url": "https://openlibrary.org" + d.get("key", "")})
        if out:
            break
    return out


def _nominatim(http, name):
    res = http.json("https://nominatim.openstreetmap.org/search?format=json&limit=1&q=" + quote(name))
    if res:
        return float(res[0]["lat"]), float(res[0]["lon"])
    return None


def echoes(db=None):
    """Which publication dates share a month and day with a date tied to a mentioned entity?"""
    from .store import load_pages
    db = db or connect()
    db.execute("DELETE FROM echoes")
    pub = {}
    for rec, _, _ in load_pages():
        if rec.get("date"):
            pub.setdefault(rec["date"][5:], []).append(rec["id"])
    n = 0
    for r in db.execute("SELECT id, name, data FROM entities WHERE data IS NOT NULL AND status!='rejected'"):
        for d in json.loads(r["data"]).get("dates", []):
            if d["precision"] < 11:
                continue
            for pid in pub.get(d["date"][-5:], []):
                db.execute("INSERT OR IGNORE INTO echoes VALUES (?,?,?,?,?)",
                           (pid, r["id"], d["prop"], d["date"],
                            f"{r['name']} {d['label']} {d['date']}" + (" (Julian calendar)" if d.get("julian") else "")))
                n += 1
    db.commit()
    print(f"echoes: {n} date matches (hypotheses to check, not findings)")
