import unittest

from shopkit import catalog
from shopkit.api import Api
from shopkit.storage import JsonStore


class Validation(unittest.TestCase):
    def post(self, body):
        store = JsonStore()
        catalog.seed(store)
        return Api(store).handle("POST", "/orders", body)

    def test_bad_qty(self):
        status, body = self.post({"user_id": "u", "items": [{"product_id": "p1", "qty": 0}]})
        self.assertEqual((status, body["error"]["field"]), (400, "items[0].qty"))

    def test_missing_user(self):
        self.assertEqual(self.post({})[1]["error"]["field"], "user_id")
