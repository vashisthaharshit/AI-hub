import unittest

from shopkit.pricing import CouponError, order_total


class Coupons(unittest.TestCase):
    def test_percent(self):
        t = order_total([{"price_cents": 1000, "qty": 2}], {"code": "S", "kind": "percent", "value": 10})
        self.assertEqual(t["coupon"], 200)

    def test_minimum(self):
        coupon = {"code": "M", "kind": "fixed", "value": 1, "min_subtotal_cents": 9}
        with self.assertRaises(CouponError):
            order_total([{"price_cents": 1, "qty": 1}], coupon)
