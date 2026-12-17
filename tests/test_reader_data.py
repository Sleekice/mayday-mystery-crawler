"""Checks for the static gallery and public discussion datasets."""
import base64
import json
import re
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent

class ReaderData(unittest.TestCase):
    def test_all_source_images_have_gallery_assets(self):
        pubs=json.loads((ROOT/"publications.json").read_text())["publications"]
        folder=ROOT/"media/gallery"
        index=json.loads((folder/"index.json").read_text())
        entries={}
        for name in index["packs"]:
            pack=json.loads((folder/name).read_text())
            for url, item in pack.items():
                self.assertEqual(index["images"][url],name)
                self.assertTrue(item["url"].startswith("data:image/webp;base64,"))
                blob=base64.b64decode(item["url"].split(",",1)[1],validate=True)
                self.assertEqual(blob[:4],b"RIFF")
                self.assertEqual(blob[8:12],b"WEBP")
                self.assertLessEqual(max(item["width"],item["height"]),1000)
                entries[url]=item
        for p in pubs:
            cached={m.get("sourceUrl") for m in p.get("images",[])}
            for m in p["imageProperties"]:
                if m["role"] in ("publication","comment") and m.get("url"):
                    self.assertTrue(m["url"] in cached or m["url"] in entries or m["url"] in index["failures"],m["url"])
    def test_public_previews_cover_metadata_without_full_bodies(self):
        pubs=json.loads((ROOT/"publications.json").read_text())["publications"]
        previews=json.loads((ROOT/"research/comment-public.json").read_text())
        for p in pubs:
            for c in p["comments"]:
                if c["kind"].startswith("Source comment metadata"):
                    entry=previews[p["id"]][str(c["number"])]
                    self.assertLessEqual(len(entry["excerpt"].split()),10)
                    self.assertNotRegex(entry["excerpt"],r"[\w.+-]+@[\w-]+\.[a-z]{2,}")
                    self.assertNotRegex(entry["excerpt"],r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
                    self.assertNotIn("reachcircuit.php",entry["excerpt"])
if __name__=="__main__":unittest.main()
