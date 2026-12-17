"""Regression tests for public-only masking; private source values remain unchanged."""
import unittest
from update_public_inventory import mask_email_label, public_image_properties


class PublicPrivacy(unittest.TestCase):
    def test_email_label(self):
        self.assertEqual(mask_email_label("john@example.com"), "j****n@****.com")
        self.assertEqual(mask_email_label("Carlos"), "Carlos")
        self.assertEqual(mask_email_label("a@example.org"), "a****@****.org")

    def test_hidden_image_metadata(self):
        original = {"role": "hidden", "position": 3, "url": "http://example.com/hidden.gif",
                    "linked_url": "http://example.com/trap", "attrs": {"src": "hidden.gif", "width": "1"}}
        public = public_image_properties(original)
        self.assertIsNone(public["url"])
        self.assertIsNone(public["linked_url"])
        self.assertEqual(public["attrs"], {"width": "1"})
        self.assertEqual(original["linked_url"], "http://example.com/trap")
        self.assertEqual(original["attrs"]["src"], "hidden.gif")
