import unittest

from shopkit import catalog
from shopkit.api import Api
from shopkit.storage import JsonStore


class History(unittest.TestCase):
    def test_history_route(self):
        store = JsonStore()
        catalog.seed(store)
        api = Api(store)
        oid = api.handle("POST", "/orders", {"user_id": "u", "items": [{"product_id": "p1", "qty": 1}]})[1]["order"]["id"]
        api.handle("POST", f"/orders/{oid}/cancel")
        status, body = api.handle("GET", f"/orders/{oid}/history")
        self.assertEqual([h["status"] for h in body["history"]], ["placed", "cancelled"])
