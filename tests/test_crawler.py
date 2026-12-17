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


if __name__ == "__main__":
    unittest.main()
