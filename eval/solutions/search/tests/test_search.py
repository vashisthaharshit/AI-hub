import unittest

from shopkit import catalog
from shopkit.storage import JsonStore


class Search(unittest.TestCase):
    def setUp(self):
        self.store = JsonStore()
        catalog.seed(self.store)

    def names(self, query):
        return [p["name"] for p in catalog.search(self.store, query)]

    def test_case_and_tags(self):
        self.assertEqual(self.names("audio"), ["Wireless Headphones"])
        self.assertEqual(self.names("usb desk"), ["USB Hub"])

    def test_blank(self):
        self.assertEqual(self.names("  "), [])
