import unittest

from shopkit import catalog
from shopkit.orders import OrderError, cancel_order, place_order
from shopkit.storage import JsonStore


class StockTickets(unittest.TestCase):
    def setUp(self):
        self.store = JsonStore()
        catalog.seed(self.store)

    def test_cancel_restores_stock(self):
        order = place_order(self.store, "u", [("p1", 5)])
        cancel_order(self.store, order["id"])
        self.assertEqual(self.store.get_product("p1")["stock"], 40)

    def test_duplicate_lines(self):
        with self.assertRaises(OrderError):
            place_order(self.store, "u", [("p3", 5), ("p3", 5)])
        self.assertEqual(self.store.get_product("p3")["stock"], 8)

    def test_double_cancel(self):
        order = place_order(self.store, "u", [("p2", 1)])
        cancel_order(self.store, order["id"])
        with self.assertRaises(OrderError):
            cancel_order(self.store, order["id"])
        self.assertEqual(self.store.get_product("p2")["stock"], 12)
