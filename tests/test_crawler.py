import unittest
from crawler import allowed_url, parse_page


class CrawlerTests(unittest.TestCase):
    def test_scope(self):
        self.assertTrue(allowed_url("https://maydaymystery.org/mayday/texts/sample.html"))
        self.assertFalse(allowed_url("https://example.org/mayday/sample.html"))
        self.assertFalse(allowed_url("https://maydaymystery.org/private/"))

    def test_parse(self):
        html = '<title>Example</title><a href="sample.html">Link</a><a href="sample.html#x">Duplicate</a><img src="sample.png"><a href="https://example.org">Offsite</a>'
        result = parse_page(html, "https://maydaymystery.org/mayday/index.html")
        self.assertEqual(result["title"], "Example")
        self.assertEqual(result["links"], ["https://maydaymystery.org/mayday/sample.html"])
        self.assertEqual(result["image_urls"], ["https://maydaymystery.org/mayday/sample.png"])

    def test_comments_and_media(self):
        html = '''<title>Archive sample</title>
        <img src="first.png" alt="Page one"><img src="first.png">
        <img src="second.jpg" title="Page two">
        <img src="https://example.org/foreign.jpg">
        <div class="comment"><span class="comment-author">Reader</span>
        <div class="comment-body">Example source comment.</div></div>
        <p>This is not a comment.</p>'''
        result = parse_page(html, "https://maydaymystery.org/mayday/texts/sample.html")
        self.assertEqual([i["position"] for i in result["images"]], [1, 2])
        self.assertEqual(result["images"][0]["alt"], "Page one")
        self.assertEqual(result["comments"][0]["author"], "Reader")
        self.assertEqual(result["comments"][0]["text"], "Example source comment.")
        self.assertEqual(result["source_status"], "retrieved")


if __name__ == "__main__":
    unittest.main()
