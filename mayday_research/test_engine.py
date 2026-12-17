"""Tests for the research engine added in v0.7. No network is used.

    python -m unittest mayday_research.test_engine          (from the repository root)

Real-data tests run only when data/raw/ is present; they rebuild into a temporary database.
"""
import json
import random
import re
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mayday_research import store, entities, cross, export_public, attachments, verify_attachments, scans

ROOT = Path(__file__).resolve().parent.parent
RAW_OK = (ROOT / "data" / "raw" / "81-aug24.html").exists()


class Coordinates(unittest.TestCase):
    def test_decimal_with_degree_minute_alternative(self):
        found = list(entities.coordinates("V. Staging Area: 40.40 N., 73.50 W. (fourseventyfive)"))
        self.assertEqual([n for _, _, n in found], ["40.40 N, 73.50 W"])
        info = entities.COORD_INFO["40.40 N, 73.50 W"]
        self.assertEqual((info["lat"], info["lon"]), (40.4, -73.5))
        alt = info["alternatives"][0]
        self.assertAlmostEqual(alt["lat"], 40 + 40 / 60, places=4)
        self.assertAlmostEqual(alt["lon"], -(73 + 50 / 60), places=4)

    def test_words_and_dms_and_urls(self):
        names = [n for _, _, n in entities.coordinates("6.20 North, 9.13 West; 33°56'S 18°28'E")]
        self.assertEqual(names, ["6.20 N, 9.13 W", "33°56'S 18°28'E"])
        url = "http://www.mapquest.com/maps/map.adp?latlongtype=decimal&latitude=-33.56&longitude=18.28"
        self.assertEqual([n for _, _, n in entities.coordinates(url, "url")], ["-33.5600, 18.2800"])
        self.assertEqual(list(entities.coordinates("values x=0.0011,0.0038 and 3.141, 1.618")), [])

    def test_out_of_range_is_ignored(self):
        self.assertEqual(list(entities.coordinates("95.00 N, 200.00 W")), [])


class Numbers(unittest.TestCase):
    def test_julian_day(self):
        self.assertEqual(entities.jd_to_utc(2451545.0), "2000-01-01 12:00 UTC")
        self.assertEqual(entities.jd_to_utc(2451355.166), "1999-06-25 15:59 UTC")   # the webmaster's "June 25, 1999 4pm"

    def test_constants(self):
        names = [n for _, _, n in entities.numbers("pi 3.14159 and phi 1.618 and 2451721.49166")]
        self.assertEqual(names, ["π (pi)", "φ (golden ratio)", "JD 2451721.49166"])
        self.assertEqual(list(entities.numbers("13.141 and 21.618 are not constants")), [])

    def test_find_orders_and_does_not_overlap(self):
        kinds = [k for k, *_ in entities.find("Dan. 7:25 at 30.03 N., 31.15 E. near Cairo; Luther; 3.141", use_spacy=False)]
        self.assertEqual(sorted(kinds), sorted(["scripture", "coordinate", "number", "place", "person"]))


def _db():
    tmp = Path(tempfile.mkdtemp())
    return tmp, store.connect(tmp / "r.sqlite")


class Cross(unittest.TestCase):
    def test_anniversary_baseline_is_reported_not_asserted(self):
        tmp, db = _db()
        db.executescript(cross.SCHEMA)
        db.execute("INSERT INTO entities (id, kind, name, data) VALUES (1, 'work', 'Augsburg Confession', ?)",
                   (json.dumps({"dates": [{"prop": "P577", "label": "published", "date": "1530-06-25", "precision": 11}]}),))
        pages = [({"id": f"{y % 100:02d}-jun25", "date": f"{y}-06-25", "label": ""}, "", None) for y in (2014, 2021, 2022, 2023)]
        pages += [({"id": f"{y % 100:02d}-may1", "date": f"{y}-05-01", "label": ""}, "", None) for y in range(1981, 2027)]
        n = cross.anniversaries(db, pages)
        self.assertEqual(n, 4)
        row = db.execute("SELECT evidence_class, evidence FROM connections WHERE kind='date_echo'").fetchone()
        ev = json.loads(row[1])
        self.assertEqual(row[0], "speculative")
        self.assertIn("not evidence", ev["note"])
        self.assertGreater(ev["expected_by_chance"], 0)
        self.assertLessEqual(ev["p_shift"], 1)
        shutil.rmtree(tmp)

    def test_visual_match_finds_the_same_symbol_and_rejects_texture(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV not installed")
        from PIL import Image
        scan = ROOT / "media" / "83-nov22" / "page-01.webp"
        if not scan.exists():
            self.skipTest("media/83-nov22 not present")
        tmp, db = _db()
        db.executescript(cross.SCHEMA)
        smiley = Image.open(scan).convert("L").crop((160, 620, 250, 695)).resize((180, 150))   # the recurring face
        for k, (bg, at, scale) in enumerate([("26-dec6/page-01.webp", (300, 500), 1.0), ("22-may1/page-03.webp", (100, 80), 1.2)]):
            im = Image.open(ROOT / "media" / bg).convert("L")
            im.paste(smiley.resize((int(180 * scale), int(150 * scale))), at)
            im.save(tmp / f"{k}.png")
            db.execute("INSERT INTO scans (page_id, position, url, local_path) VALUES (?,?,?,?)", (f"P{k}", 1, "u", str(tmp / f"{k}.png")))
        self.assertEqual(cross.visual_matches(db, min_inliers=12), 1)
        ev = json.loads(db.execute("SELECT evidence FROM connections").fetchone()[0])
        self.assertGreater(ev["pixel_correlation"], 0.45)
        shutil.rmtree(tmp)


@unittest.skipUnless(RAW_OK, "data/raw not present")
class RealData(unittest.TestCase):
    """Rebuild everything offline from the cached HTML into a temporary database, then check the
    public export for privacy and schema."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.db = store.connect(cls.tmp / "r.sqlite")
        cls.pages = store.load_pages()
        attachments.run(cls.db, cls.pages)
        entities.run(cls.db, cls.pages, use_spacy=False)
        cross.run(cls.db, cls.pages)
        cls.data = export_public.build(cls.db, cls.pages, out=cls.tmp / "research")
        cls.blob = (cls.tmp / "research" / "research-public.json").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        shutil.rmtree(cls.tmp)

    def test_counts(self):
        self.assertEqual(len(self.pages), 128)
        self.assertEqual(sum(len(p.comments) for _, _, p in self.pages), 3080)

    def test_honeypot_is_page_level_and_never_published(self):
        owned = self.db.execute("SELECT COUNT(*) FROM attachments WHERE kind='hidden_link' AND comment_n>0").fetchone()[0]
        self.assertEqual(owned, 0)
        self.assertNotIn("reachcircuit", self.blob)
        self.assertNotIn("sulky", self.blob)

    def test_no_personal_data_or_comment_text_in_public_export(self):
        # Addresses inside links (e.g. a public mailing-list archive URL) are part of the link and kept;
        # free text must contain no e-mail or IP address.
        without_links = re.sub(r'"(?:url|host|wayback|source_url)":"[^"]*"|(?:https?|ftp)://[^"\s]+', "", self.blob)
        self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", without_links), "e-mail address in export text")
        self.assertIsNone(re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", without_links), "IP address in export text")
        self.assertFalse(any("quote" in m for m in self.data["mentions"] if m["src"] == "comment"))
        rnd = random.Random(7)
        comments = [c["text"] for _, _, p in self.pages for c in p.comments if len(c["text"].split()) > 40]
        for text in rnd.sample(comments, 60):
            words = text.split()
            i = rnd.randrange(0, len(words) - 12)
            window = " ".join(words[i:i + 12])
            self.assertNotIn(window, self.blob, "comment text leaked into the public export")

    def test_schema(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("pip install jsonschema to validate the schema")
        schema = json.loads((ROOT / "research" / "research-public.schema.json").read_text(encoding="utf-8"))
        jsonschema.validate(self.data, schema)

    def test_frontend_reads_what_export_writes(self):
        js = (ROOT / "assets" / "research.js").read_text(encoding="utf-8")
        for key in ("publications", "entities", "mentions", "connections", "leitmotiv-research/1"):
            self.assertIn(key, js)
        sample = next(iter(self.data["publications"].values()))
        for key in ("comments", "page_attachments", "ocr", "colours", "hidden_submissions"):
            self.assertIn(key, sample)
        e = self.data["entities"][0]
        for key in ("id", "kind", "name", "status", "mentions", "lat", "lon", "coord_source", "alternatives"):
            self.assertIn(key, e)

    def test_explicit_coordinates_from_83_nov22(self):
        names = {m["e"] for m in self.data["mentions"] if m["p"] == "83-nov22"}
        coords = {e["name"] for e in self.data["entities"] if e["id"] in names and e["kind"] == "coordinate"}
        self.assertTrue({"30.03 N, 31.15 E", "33.56 S, 18.28 E"} & coords, coords)
        for e in self.data["entities"]:
            if e["kind"] == "coordinate":
                self.assertTrue(e["coord_source"].startswith("explicit:"))

    def test_attachment_ownership_mostly_verified(self):
        r = verify_attachments.run(self.db, self.pages)
        self.assertGreater(r["agree"], 600)
        self.assertLess(len(r["disagree"]), 30)

    def test_connection_classes(self):
        classes = {c["class"] for c in self.data["connections"]}
        self.assertTrue(classes <= {"explicit", "verified", "machine", "speculative"})
        self.assertIn("explicit", classes)


if __name__ == "__main__":
    unittest.main()
