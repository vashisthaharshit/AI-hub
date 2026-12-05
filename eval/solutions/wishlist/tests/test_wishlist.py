import unittest

from shopkit import catalog
from shopkit.api import Api
from shopkit.storage import JsonStore


class Wishlist(unittest.TestCase):
    def setUp(self):
        self.store = JsonStore()
        catalog.seed(self.store)

    def test_add_and_get(self):
        api = Api(self.store)
        self.assertEqual(api.handle("POST", "/users/u/wishlist", {"product_id": "p1"})[0], 201)
        self.assertEqual([p["id"] for p in api.handle("GET", "/users/u/wishlist")[1]["items"]], ["p1"])

    def test_price_drop(self):
        self.store.add_to_wishlist("u", "p2")
        self.assertEqual(catalog.update_price(self.store, "p2", 1), ["u"])
