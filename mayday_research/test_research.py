"""End-to-end test with fake pages and fake web responses (no network).

    python -m unittest mayday_research/test_research.py
OCR is tested too when Tesseract is installed; otherwise that part is skipped.
"""
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mayday_research import store, attachments, scans, entities, wikidata, explorer

URL = "http://maydaymystery.org/mayday/texts/{}.html"

PAGE_A = """<html><body><img src="../offsite/83-nov22.jpg"><p>An advertisement.</p>
<a href="../submitclue.php?p=83-nov22">Click here</a> to submit a clue for this page.<br><br>
Clues people have sent in:<br>
<b>Cynic: 06.16.00</b><pre>"a time, two times, and half a time" is Daniel 7:25 and Rev. 12:14.
Luther nailed the theses at Wittenberg. Map: <a href="http://www.geocities.com/area51/map.jpg">my map</a>
Also see www.example.org/notes.html for more.</pre>
<b>Juls: 08.27.03</b><pre>Here's a link with address info. Gustavus Adolphus died at Lutzen.
That ties to the Confessio Augustana.</pre>
<b>near a terminal: 11.16.01</b><pre><a href="http://www.maydaymystery.org/mayday/stick/reachcircuit.php"><img src="sulky.gif" width="1" height="1" border="0"></a>Ein feste Burg ist unser Gott, ein gute Wehr und Waffen.</pre>
</body></html>"""

PAGE_B = """<html><body><img src="../offsite/30-jun25.jpg">
<a href="../submitclue.php">Click here</a> to submit a clue for this page.<br>Clues people have sent in:<br>
</body></html>"""

INDEX = '<ul><li><a href="83-nov22.html">Nov. 22, 1983</a></li><li><a href="21-jun25.html">June 25, 2021</a></li></ul>'


def scan_png(text):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (900, 300), "white")
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", 54)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(im).text((40, 110), text, fill="black", font=font)
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()


def ent(qid, label, desc, claims=None, enwiki=None):
    return {"id": qid, "labels": {"en": {"value": label}}, "descriptions": {"en": {"value": desc}},
            "claims": claims or {}, "sitelinks": {"enwiki": {"title": enwiki}} if enwiki else {}}


def item(q): return [{"mainsnak": {"datavalue": {"value": {"id": q}}}}]
def coord(lat, lon): return [{"mainsnak": {"datavalue": {"value": {"latitude": lat, "longitude": lon}}}}]
def when(t, p=11, julian=False):
    cm = "http://www.wikidata.org/entity/" + ("Q1985786" if julian else "Q1985727")
    return [{"mainsnak": {"datavalue": {"value": {"time": t, "precision": p, "calendarmodel": cm}}}}]


WD = {
    # a decoy first, so the hint ("reformer") has to do the choosing
    "Q900": ent("Q900", "Martin Luther", "American civil rights leader", {"P31": item("Q5")}),
    "Q901": ent("Q901", "Martin Luther", "German reformer and theologian",
                {"P31": item("Q5"), "P569": when("+1483-11-10T00:00:00Z", julian=True), "P19": item("Q910"),
                 "P20": item("Q910"), "P800": item("Q930")}, "Martin Luther"),
    "Q910": ent("Q910", "Eisleben", "town in Germany", {"P625": coord(51.53, 11.55)}),
    "Q920": ent("Q920", "Wittenberg", "town in Germany", {"P625": coord(51.87, 12.65)}),
    "Q921": ent("Q921", "Lützen", "town in Germany", {"P625": coord(51.26, 12.14)}),
    "Q922": ent("Q922", "Gustavus Adolphus", "king of Sweden", {"P31": item("Q5"), "P570": when("+1632-11-16T00:00:00Z")}),
    "Q930": ent("Q930", "Ninety-five Theses", "disputation", {}),
    "Q940": ent("Q940", "Augsburg Confession", "confession of faith", {"P577": when("+1530-06-25T00:00:00Z")}),
}
SEARCH = {"Martin Luther": ["Q900", "Q901"], "Wittenberg": ["Q920"], "Lützen": ["Q921"],
          "Gustavus Adolphus": ["Q922"], "Augsburg Confession": ["Q940"]}


class FakeHttp:
    def __init__(self, png): self.png, self.calls = png, []

    def get(self, url, binary=False, **kw):
        self.calls.append(url)
        if url.endswith(".jpg"):
            return 200, self.png, "image/png"
        return 404, b"", "text/html"

    def json(self, url, **kw):
        self.calls.append(url)
        from urllib.parse import unquote, urlsplit, parse_qs
        q = parse_qs(urlsplit(url).query)
        if "wayback/available" in url:
            u = q["url"][0]
            return {"archived_snapshots": {"closest": {"available": True, "url": f"http://web.archive.org/web/2001/{u}"}}} if "geocities" in u else {}
        if "wbsearchentities" in url:
            return {"search": [{"id": i} for i in SEARCH.get(q["search"][0], [])]}
        if "wbgetentities" in url:
            return {"entities": {i: WD[i] for i in q["ids"][0].split("|") if i in WD}}
        if "query.wikidata.org" in url:
            return {"results": {"bindings": [{"x": {"value": "http://www.wikidata.org/entity/Q950"},
                    "xLabel": {"value": "Small Catechism"}, "kind": {"value": "written"}, "date": {"value": "1529-01-01T00:00:00Z"}}]}}
        if "openlibrary" in url:
            return {"docs": [{"title": "Here I Stand", "author_name": ["Roland Bainton"], "first_publish_year": 1950, "key": "/works/OL1W"}]}
        if "nominatim" in url:
            return [{"lat": "48.37", "lon": "10.89"}]
        return None


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scrape import parse_index, parse_page
        cls.tmp = Path(tempfile.mkdtemp())
        cls.db = store.connect(cls.tmp / "research.sqlite")
        recs = parse_index(INDEX)
        htmls = {"83-nov22": PAGE_A, "21-jun25": PAGE_B}
        cls.pages = [(r, htmls[r["id"]], parse_page(r["id"], r["url"], htmls[r["id"]])) for r in recs]
        cls.http = FakeHttp(scan_png("WITTENBERG 1517"))
        cls.patches = [mock.patch.object(scans, "MEDIA", cls.tmp / "media"), mock.patch.object(explorer, "OUT", cls.tmp / "explorer"),
                       mock.patch.object(wikidata, "_hints", lambda: {("person", "Martin Luther"): "reformer"})]
        for p in cls.patches: p.start()
        mock.patch("mayday_research.store.load_pages", lambda: cls.pages).start()
        mock.patch("mayday_research.explorer.DATA", cls.tmp).start()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        mock.patch.stopall()
        import os
        if os.environ.get("MAYDAY_KEEP"):      # keep the built explorer to look at
            shutil.copytree(cls.tmp, os.environ["MAYDAY_KEEP"], dirs_exist_ok=True)
        shutil.rmtree(cls.tmp)

    def test_pipeline(self):
        db, http, pages = self.db, self.http, self.pages
        self.assertEqual(len(pages[0][2].comments), 3)

        attachments.run(db, pages)
        att = {(r["comment_n"], r["kind"]): dict(r) for r in db.execute("SELECT * FROM attachments")}
        self.assertEqual(att[(1, "image")]["url"], "http://www.geocities.com/area51/map.jpg")
        self.assertEqual(att[(1, "image")]["source"], "anchor")
        self.assertIn((2, "lost_link"), att)
        self.assertEqual(att[(1, "page")]["url"], "http://www.example.org/notes.html")
        # the 1x1 honeypot belongs to the page, never to a comment
        self.assertEqual(att[(0, "hidden_link")]["url"], "http://www.maydaymystery.org/mayday/stick/reachcircuit.php")
        self.assertNotIn((3, "hidden_link"), att)

        attachments.wayback(db, http)
        wb = db.execute("SELECT wayback_url FROM attachments WHERE url LIKE '%geocities%'").fetchone()[0]
        self.assertTrue(wb.startswith("http://web.archive.org/web/2001id_/"))

        scans.download(db, http, pages)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM scans WHERE local_path IS NOT NULL").fetchone()[0], 2)
        ocr_ok = shutil.which("tesseract") is not None
        if ocr_ok:
            scans.ocr(db, langs=["eng"])
            text = " ".join(r[0] for r in db.execute("SELECT text FROM ocr_blocks"))
            self.assertIn("WITTENBERG", text.upper())

        scans.comment_languages(db, pages)
        langs = [r["language"] for r in db.execute("SELECT * FROM languages WHERE scope='span'")]
        self.assertIn("German", langs)

        entities.run(db, pages, use_spacy=False)
        names = {(r["kind"], r["name"]) for r in db.execute("SELECT kind, name FROM entities")}
        for want in [("scripture", "Daniel 7:25"), ("scripture", "Revelation 12:14"), ("person", "Martin Luther"),
                     ("place", "Wittenberg"), ("place", "Lützen"), ("person", "Gustavus Adolphus"),
                     ("work", "Augsburg Confession"), ("work", "A Mighty Fortress Is Our God")]:
            self.assertIn(want, names)
        if ocr_ok:  # the OCR'd word carries a box, for the evidence crop
            self.assertTrue(db.execute("SELECT COUNT(*) FROM mentions WHERE source='ocr' AND x IS NOT NULL").fetchone()[0])

        wikidata.link(db, http)
        q = dict(db.execute("SELECT name, qid FROM entities WHERE qid IS NOT NULL").fetchall())
        self.assertEqual(q["Martin Luther"], "Q901")          # the hint beat the decoy
        wikidata.enrich(db, http)
        luther = json.loads(db.execute("SELECT data FROM entities WHERE name='Martin Luther'").fetchone()[0])
        self.assertEqual(luther["places"][0]["label"], "Eisleben")
        self.assertEqual(luther["works"][0]["label"], "Ninety-five Theses")
        self.assertEqual(luther["books"][0]["title"], "Here I Stand")
        self.assertTrue(luther["dates"][0]["julian"])
        lat = db.execute("SELECT lat FROM entities WHERE name='Wittenberg'").fetchone()[0]
        self.assertAlmostEqual(lat, 51.87)

        wikidata.echoes(db)
        echo = [r["label"] for r in db.execute("SELECT * FROM echoes")]
        self.assertTrue(any("Augsburg Confession published 1530-06-25" in e for e in echo), echo)

        # Review decisions survive a re-run
        eid = db.execute("SELECT id FROM entities WHERE name='Wittenberg'").fetchone()[0]
        rev = self.tmp / "review.json"
        rev.write_text(json.dumps({"entities": [{"kind": "place", "name": "Worms", "status": "rejected"},
                                                {"kind": "place", "name": "Wittenberg", "status": "confirmed"}],
                                   "transcriptions": [{"page_id": "83-nov22", "position": 1, "text": "Meet at Wittenberg"}]}))
        entities.apply_review(rev, db)
        entities.run(db, pages, use_spacy=False)
        self.assertEqual(db.execute("SELECT status FROM entities WHERE id=?", (eid,)).fetchone()[0], "confirmed")
        self.assertTrue(db.execute("SELECT COUNT(*) FROM mentions WHERE source='transcription'").fetchone()[0])

        explorer.build(db, pages)
        js = (self.tmp / "explorer" / "data.js").read_text()
        data = json.loads(js[js.index("=") + 1:].rstrip().rstrip(";"))
        c1 = data["pages"][0]["comments"][0]
        self.assertEqual(c1["att"][0]["kind"], "image")
        self.assertTrue((self.tmp / "explorer" / "index.html").exists())
        if ocr_ok:
            self.assertTrue(list((self.tmp / "explorer" / "crops").glob("*.jpg")))
        self.__class__.explorer_dir = self.tmp / "explorer"


if __name__ == "__main__":
    unittest.main()
