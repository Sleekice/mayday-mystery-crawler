"""Run: python -m unittest mayday_notebook/test_scrape.py

Fixtures mimic the markup styles seen across the site's history. When a real
page parses wrongly, save it in data/raw/ and add a trimmed copy here.
"""
import unittest

from scrape import parse_index, parse_page, find_refs, norm_date, page_date

URL = "http://maydaymystery.org/mayday/texts/x.html"

# Old style: bold name/date header, body in <pre>.
BOLD_PRE = """<html><body><img src="../offsite/81-may1.jpg">
<p>Some page text.</p>
<a href="../submitclue.php?p=81-may1">Click here</a> to submit a clue for this page.<br><br>
Clues people have sent in:<br>
<b>ashton: 01.10.01</b><pre>See also: May 1, 1982 &amp; more
second line</pre>
<b>Bob: 10.03.01</b><pre>clue: 10,000 years, etc.

It was 12.25.99 when I noticed this.</pre>
<b>near a terminal: 11.16.01</b><pre>clue: For what it is worth</pre>
</body></html>"""

# Rule-separated: <hr> between entries, name in bold, date inside the text.
HR_STYLE = """<html><body>Click here to submit a clue for this page.<br>
Clues people have sent in:<hr>
<b>Cynic</b><br>6/16/00<br>clue=Since they asked, here's mine.<br><br>Second paragraph.<hr>
<b>Juls: 08.27.2003</b><br>Why 'final transmission for '83'?<hr>
<hr>
Unsigned thought with no header at all.<hr>
</body></html>"""

# Newer style: plain text with <br>, header line "Name MM/DD/YYYY".
PLAIN_BR = """<html><body>Click here to submit a clue for this page.<br><br>
Clues people have sent in:<br><br>
Frustum sapientiae 06/21/2022<br>
Comments: The central part of this ad<br>
mentions 05/01/1981 in passing.<br><br>
woodford 04/22/2023<br>
There is precious little content in the Ad.<br>
</body></html>"""


class ParseTests(unittest.TestCase):
    def test_bold_pre(self):
        p = parse_page("81-may1", URL, BOLD_PRE)
        self.assertEqual([c["author"] for c in p.comments], ["ashton", "Bob", "near a terminal"])
        self.assertEqual(p.comments[0]["date"], "2001-01-10")
        # a date inside <pre> must not split the comment
        self.assertIn("12.25.99", p.comments[1]["text"])
        self.assertIn("Some page text.", p.body_text)
        self.assertNotIn("submit a clue", p.body_text)
        self.assertEqual(p.images, ["http://maydaymystery.org/mayday/offsite/81-may1.jpg"])

    def test_hr(self):
        p = parse_page("83-nov22", URL, HR_STYLE)
        self.assertEqual(len(p.comments), 3)
        self.assertEqual(p.comments[0]["author"], "Cynic")
        self.assertEqual(p.comments[0]["date"], "2000-06-16")
        self.assertIn("Second paragraph.", p.comments[0]["text"])
        self.assertEqual(p.comments[1]["date"], "2003-08-27")
        self.assertIsNone(p.comments[2]["author"])

    def test_plain_br(self):
        p = parse_page("81-may1", URL, PLAIN_BR)
        self.assertEqual([c["author"] for c in p.comments], ["Frustum sapientiae", "woodford"])
        # date in the middle of a body line is not a header
        self.assertIn("05/01/1981 in passing", p.comments[0]["text"])

    def test_nested_pre_legacy(self):
        html = """<body>Clues people have sent in:<hr>
        <pre>Anonymous thought<hr><b>First</b>: 08.29.01
        <pre>First body, 12.25.99</pre><hr>
        <b>Second</b> - 04.11.03<pre>Second body</pre><hr>
        <b>Third</b><pre>Third body</pre></body>"""
        p = parse_page("83-nov22", URL, html)
        self.assertEqual(len(p.comments), 4)
        self.assertEqual(p.comments[1]["author"], "First")
        self.assertEqual(p.comments[1]["date"], "2001-08-29")
        self.assertIn("12.25.99", p.comments[1]["text"])
        self.assertEqual(p.comments[2]["date"], "2003-04-11")

    def test_undated_comment_and_source_media_roles(self):
        html = """<body><img src="scan.jpg" width="500" alt="scan">
        <a href="javascript:open_window('submitclue.php?page=x')">Click here to submit a clue for this page</a>
        <b>Clues people have sent in</b>:<pre>Carlos:
        First observation.</pre><b>Webmaster:</b> Reply.
        <pre>Carlos:
        Second observation.</pre><b>Webmaster:</b> Response.
        <b>OK</b> More response. <img src="analysis.gif">
        <img src="mapclip.gif" ismap usemap="#links"></body>"""
        p = parse_page("81-aug24", URL, html)
        self.assertEqual([c["author"] for c in p.comments], ["Carlos", "Webmaster", "Carlos", "Webmaster"])
        self.assertEqual([x["role"] for x in p.image_properties], ["publication", "comment", "navigation"])
        self.assertEqual(p.image_properties[0]["attrs"]["width"], "500")

    def test_discussion_before_submission_link(self):
        html = """<body><img src="scan.jpg"><hr>
        <b>First</b> 04/21/2022<br><pre>First note <img src="reply.jpg"></pre><hr>
        <b>Second</b> 05/02/2022<br><pre>Second note</pre><hr>
        <a href="submitclue.php">Click here to submit a clue for this page</a>
        <img src="mapclip.gif" usemap="#nav"></body>"""
        p = parse_page("22-apr1", URL, html)
        self.assertEqual([c["author"] for c in p.comments], ["First", "Second"])
        self.assertTrue(p.audit["discussion_before_marker"])
        self.assertEqual([m["role"] for m in p.image_properties], ["publication", "comment", "navigation"])
        self.assertEqual(p.comments[0]["attachment_positions"], [2])

    def test_comment_attachments_by_occurrence(self):
        html = """<body><img src="scan.jpg"><p>Clues people have sent in:</p><hr>
        <b>First</b>: 06.27.02<br><pre>First note <img src="same.gif"></pre>
        <img src="after.jpg"><hr><img src="unknown.jpg"><hr>
        <b>Second</b>: 06.24.2004<br><pre>Second note</pre>
        <b>-hance</b> follow-up comparison:<img src="same.gif">
        <hr><img src="mapclip.gif" usemap="#links"></body>"""
        p = parse_page("81-aug24", URL, html)
        self.assertEqual([c["author"] for c in p.comments], ["First", "Second", "hance"])
        self.assertEqual([m["comment_number"] for m in p.image_properties], [None, 1, 1, None, 3, None])
        self.assertEqual(p.comments[0]["attachment_positions"], [2, 3])
        self.assertEqual(p.comments[2]["attachment_positions"], [5])
        self.assertEqual(p.audit["unassigned_comment_images"], 1)

    def test_helpers(self):
        self.assertEqual(norm_date("6/16/00"), "2000-06-16")
        self.assertEqual(norm_date("08.27.97"), "1997-08-27")
        self.assertEqual(page_date("90-dec5-2").isoformat(), "1990-12-05")
        self.assertEqual(page_date("02-sept26").isoformat(), "2002-09-26")
        self.assertEqual(page_date("10-april30").isoformat(), "2010-04-30")
        by_date = {"1982-05-01": ["82-may1"]}
        self.assertEqual(find_refs("See also: May 1, 1982 and 83-nov22", by_date, {"83-nov22"}),
                         {"82-may1", "83-nov22"})

    def test_index(self):
        html = """<ul><li><a href="81-may1.html">May 1, 1981</a> (updated: Jan. 12, 2026)</li>
        <li><a href="90-dec5-2.html">#2 Dec 5, 1990</a></li><li><a href="../about.html">About</a></li></ul>"""
        rows = parse_index(html)
        self.assertEqual([r["id"] for r in rows], ["81-may1", "90-dec5-2"])
        self.assertEqual(rows[0]["updated"], "Jan. 12, 2026")


if __name__ == "__main__":
    unittest.main()
