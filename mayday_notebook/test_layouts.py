"""Regression tests for every legacy layout found while auditing the 128 cached pages.

Synthetic fixtures copy the *structure* of the real pages (cited by page id) without
reproducing their text. Real-page tests at the bottom run only when data/raw/ exists.

    cd mayday_notebook && python -m unittest test_layouts
"""
import unittest
from pathlib import Path

from scrape import parse_page, decode, RAW

U = "http://maydaymystery.org/mayday/texts/x.html"
NAV = '<h3><a href="javascript:open_window(\'submitclue.php?page=x.html\')">Click here to submit a clue for this page</a>.</h3>'


def parse(body):
    return parse_page("x", U, f"<html><body>{body}</body></html>")


def heads(p):
    return [(c["author"], c["date_raw"]) for c in p.comments]


class Layouts(unittest.TestCase):
    def test_pre_author_and_inline_webmaster(self):            # 81-aug24
        p = parse(NAV + '<hr><b>Clues people have sent in</b>:<pre>\nAlpha:\nfirst body\n</pre>'
                  '<b>Webmaster:</b> reply <a href="http://e.org/a">here</a>.<p><b>OK</b> more of the reply<p><hr>'
                  '<pre>\n12/06/00\nclue=body two\nsigned.\n</pre><hr><b>Beta</b> 05.23.01<br><pre>clue: three</pre>')
        self.assertEqual(heads(p), [("Alpha", None), ("Webmaster", None), (None, "12/06/00"), ("Beta", "05.23.01")])
        self.assertEqual(p.comments[1]["role"], "webmaster")
        self.assertIn("OK", p.comments[1]["text"])             # emphasis stays in the reply

    def test_mention_of_submit_a_clue_is_kept(self):            # 91-aug28 lost this sentence
        p = parse(NAV + '<hr><b>Gamma</b> 01.01.01<br><pre>Please allow me to submit a clue for the delivery.\nmore</pre>')
        self.assertIn("submit a clue for the delivery", p.comments[0]["text"])

    def test_date_line_before_bold_name(self):                  # 04-jun16, 92-may1
        p = parse(NAV + '<hr>06.17.2004<br><b>Delta</b><br><pre>clue: x</pre><hr>04.08.02 - <b>Eps</b>\n<pre>clue: y</pre>')
        self.assertEqual(heads(p), [("Delta", "06.17.2004"), ("Eps", "04.08.02")])
        self.assertIn("date_written_before_name", p.comments[0]["flags"])

    def test_bold_date_then_name(self):                         # 16-mar23, 91-dec4
        p = parse(NAV + '<hr><b>03/30/2016</b> Zeta<br><pre>body</pre><hr><b>04/21/2016</b> Anonymous<br><pre>b2</pre>')
        self.assertEqual(heads(p), [("Zeta", "03/30/2016"), ("Anonymous", "04/21/2016")])

    def test_from_prefix_inside_list_item(self):                # 91-jan16: repubgirl was merged into the webmaster note
        p = parse(NAV + '<hr><b>Webmaster</b><br><li>Some<a href="http://e.org">thing</a> info.'
                  '<li>From <b>eta:</b><br><pre>\nbody of eta\n</pre>')
        self.assertEqual([c["author"] for c in p.comments], ["Webmaster", "eta"])
        self.assertEqual(p.comments[1]["header_raw"], "From eta:")
        self.assertFalse(p.comments[0]["text"].rstrip().endswith("From"))

    def test_sentence_pseudonym_with_date_and_pre(self):         # 81-may1, 15-may1
        name = "What happens when a long question is used as a name?"
        p = parse(NAV + f'<hr><b>{name}</b> 10/23/17\n<pre>body</pre>')
        self.assertEqual(heads(p), [(name, "10/23/17")])
        self.assertEqual(p.comments[0]["author_kind"], "pseudonym")

    def test_inline_bold_is_emphasis(self):                     # 90-oct24, 06-may1, 92-jan22
        p = parse(NAV + '<hr><b>Theta</b><br><pre>x</pre><p>A picture of <b>V</b>alley <b>N</b>ational, see '
                  '<b>C</b>ivil liberties.<hr><b>Webmaster</b><br>"a quote" - <b>??? who ???</b>\n<pre>quoted text</pre>')
        self.assertEqual([c["author"] for c in p.comments], ["Theta", "Webmaster"])
        self.assertIn("Valley National", p.comments[0]["text"])
        self.assertIn("??? who ???", p.comments[1]["text"])

    def test_dated_note_with_bold_emphasis(self):               # 91-jan16 "10/8/00 - <b>yeah, right</b> - ..."
        p = parse(NAV + '<hr>10/8/00 - <b>yeah, right</b> - like I have <a href="http://e.org">many</a> lying around.')
        self.assertEqual(heads(p), [(None, "10/8/00")])
        self.assertIn("yeah, right", p.comments[0]["text"])

    def test_two_submissions_in_one_pre(self):                  # 91-dec4 "near a terminal: 06.26.02"
        p = parse(NAV + '<hr><b>Iota</b> 01.01.02<br><pre>first body\nnear a terminal: 06.26.02\nclue:  second body</pre>')
        self.assertEqual(heads(p), [("Iota", "01.01.02"), ("near a terminal", "06.26.02")])
        self.assertIn("split_inside_pre", p.comments[1]["flags"])

    def test_quoted_header_line_does_not_split(self):           # 91-dec4 Guy Swisek quoting a 2004 post
        p = parse(NAV + '<hr><b>Kappa</b> 01.22.2025<br><pre>\n1999/04/December, found it. leaking pen 08.01.2004\nclue:  dec 4</pre>')
        self.assertEqual(len(p.comments), 1)

    def test_submission_form_name_lines(self):                  # 88-may1 "Name: Cythère 12/17/2011"
        p = parse(NAV + '<hr><b>Lam</b> 01.01.2010<br><pre>body\n\nName: Cythère  12/17/2011\ntexte\n\nName: Cythère 01/11/2011\nComments: suite</pre>')
        self.assertEqual(heads(p), [("Lam", "01.01.2010"), ("Cythère", "12/17/2011"), ("Cythère", "01/11/2011")])

    def test_ip_line_and_broken_tag_and_bad_date(self):         # 89-may1, 00-sept20
        p = parse(NAV + '<hr>IP: 10.0.0.1\n<b>mu</b> 05/02/2014 <br><prE>body</pre><hr>hr>\n<b>Nu</b> 10/123/2019<br><pre>b</pre>')
        self.assertEqual(heads(p), [("mu", "05/02/2014"), ("Nu", "10/123/2019")])
        self.assertEqual(p.comments[0]["ip_line"], "IP: 10.0.0.1")
        self.assertNotIn("IP:", p.comments[0]["text"])
        self.assertIn("unparsed_date:10/123/2019", p.comments[1]["flags"])

    def test_hidden_honeypot_is_not_comment_content(self):     # 13 pages, "<!-- see notes about PH-->"
        p = parse(NAV + '<hr><b>Xi</b> 01.01.01<br><pre>body</pre><!-- see notes about PH-->'
                  '<a href="http://www.maydaymystery.org/mayday/stick/reachcircuit.php"><img src="sulky.gif" height="1" width="1"></a>'
                  '<a href="http://www.maydaymystery.org/mayday/stick/reachcircuit.php" style="display: none;">sulky</a>'
                  '<div style="display: none;"><a href="http://www.maydaymystery.org/mayday/stick/reachcircuit.php">sulky</a></div>')
        self.assertNotIn("sulky", p.comments[-1]["text"])
        self.assertEqual([m["role"] for m in p.image_properties], ["hidden"])
        self.assertEqual(len(p.audit["hidden_elements"]), 2)

    def test_submission_hidden_in_html_comment(self):          # 04-may1
        p = parse(NAV + '<hr><b>Omi</b> 01.01.05<br><pre>visible</pre><!-- a note from the webmaster\n<hr>'
                  '<b>Pi</b> 03.14.2005<br><pre>hidden body</pre>\n-->')
        self.assertEqual(heads(p), [("Omi", "01.01.05")])
        self.assertEqual([(h["author"], h["date_raw"]) for h in p.hidden_comments if h["author"]], [("Pi", "03.14.2005")])
        self.assertEqual(p.audit["hidden_submissions"], 2)     # the note itself + Pi

    def test_role_heading_signature_reply_duplicate(self):
        p = parse(NAV + '<hr><b>Mathematical constants found in the image:</b><br>1.426: a constant<hr>'
                  '<b>Rho</b> 01.01.01<br><pre>re: Sigma\nI agree with the reading of the map.\n- rho</pre><hr><b>Rho</b> 01.01.01<br><pre>re: Sigma\nI agree with the reading of the map.\n- rho</pre>'
                  '<hr><b>Tau</b> 02.02.02<br><pre>noted -- bhance</pre>')
        c = p.comments
        self.assertEqual((c[0]["author"], c[0]["heading"], c[0]["author_kind"]), (None, "Mathematical constants found in the image", "heading"))
        self.assertTrue(c[1]["is_reply"])
        self.assertEqual(c[1]["signature"], "rho")
        self.assertIn("duplicate_of:2", c[2]["flags"])
        self.assertEqual(c[3]["role"], "webmaster")

    def test_author_from_submission_form_field(self):             # 83-nov22 #1, 88-apr4 (name=Josh)
        p = parse(NAV + '<hr><pre>\n05/01/00\nclue=The station was where he returned.\nname=Upsilon\n</pre>')
        self.assertEqual((p.comments[0]["author"], p.comments[0]["date_raw"]), ("Upsilon", "05/01/00"))
        self.assertIn("author_from_name_field", p.comments[0]["flags"])

    def test_zero_comment_page_is_parsed_not_failed(self):      # 23-jun25, 25-may1, 26-may1, 26-dec6
        p = parse('<p>Six pages</p><img src="../offsite/a/001.JPG"><hr><hr>' + NAV +
                  '<center><img src="../images/mapclip.gif" usemap="#links"></center>')
        self.assertEqual(p.comments, [])
        self.assertTrue(p.audit["comment_marker"])


RAW_OK = (RAW / "81-aug24.html").exists()


@unittest.skipUnless(RAW_OK, "data/raw not present")
class RealPages(unittest.TestCase):
    """Counts reviewed by hand against the raw HTML on 2026-12-17."""
    def page(self, pid):
        return parse_page(pid, U, decode((RAW / f"{pid}.html").read_bytes()))

    def test_81_aug24(self):
        p = self.page("81-aug24")
        self.assertEqual(len(p.comments), 43)
        self.assertEqual([c["author"] for c in p.comments[:4]], ["Carlos", "Webmaster", "Carlos", "Webmaster"])
        self.assertEqual((p.comments[6]["author"], p.comments[6]["date_raw"]), ("kevin", "05.23.01"))

    def test_83_nov22(self):
        p = self.page("83-nov22")
        self.assertEqual(len(p.comments), 54)                       # matches the supplied transcript
        self.assertEqual((p.comments[0]["author"], p.comments[0]["date_raw"]), ("Cynic", "6/16/00"))

    def test_22_jun25(self):
        p = self.page("22-jun25")
        self.assertEqual(len(p.comments), 6)
        self.assertTrue(all(c["date_raw"] for c in p.comments))

    def test_zero_pages(self):
        for pid in ("21-may01", "23-jun25", "25-may1", "26-may1", "26-dec6"):
            self.assertEqual(self.page(pid).comments, [], pid)

    def test_fixed_pages(self):
        self.assertIn("submit a clue for the January", " ".join(c["text"] for c in self.page("91-aug28").comments))
        self.assertIn("repubgirl", [c["author"] for c in self.page("91-jan16").comments])
        self.assertIn(("Hazard J Simpson", "06.17.2004"), [(c["author"], c["date_raw"]) for c in self.page("04-jun16").comments])
        self.assertIn("Laura", [h["author"] for h in self.page("04-may1").hidden_comments])
        self.assertFalse(any("sulky" in c["text"] for c in self.page("01-dec5").comments))


if __name__ == "__main__":
    unittest.main()
