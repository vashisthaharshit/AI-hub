"""Order pricing. All amounts are integer paise (cents)."""

TAX_RATE = 0.18          # GST
BULK_QUANTITY = 10       # buying this many items or more gives a bulk discount
BULK_DISCOUNT = 0.10     # 10% off


class CouponError(Exception):
    pass


def coupon_amount(coupon, amount):
    """Paise taken off amount by the coupon (never more than amount)."""
    if coupon["kind"] == "percent":
        off = (amount * coupon["value"] * 2 + 100) // 200
    elif coupon["kind"] == "fixed":
        off = coupon["value"]
    else:
        raise CouponError(f"unknown coupon kind {coupon['kind']}")
    return max(0, min(off, amount))


def line_total(price_cents, qty):
    return price_cents * qty


def bulk_discount(subtotal_cents, total_qty):
    if total_qty > BULK_QUANTITY:
        return int(subtotal_cents * BULK_DISCOUNT)
    return 0


def order_total(lines, coupon=None):
    """lines: [{"price_cents": int, "qty": int}] -> {"subtotal", "discount", "tax", "total"}"""
    subtotal = sum(line_total(line["price_cents"], line["qty"]) for line in lines)
    total_qty = sum(line["qty"] for line in lines)
    discount = bulk_discount(subtotal, total_qty)
    off = 0
    if coupon is not None:
        if subtotal < coupon.get("min_subtotal_cents", 0):
            raise CouponError(f"coupon {coupon['code']} needs a subtotal of at least {coupon['min_subtotal_cents']}")
        off = coupon_amount(coupon, subtotal - discount)
    taxable = subtotal - discount - off
    tax = int(taxable * TAX_RATE)
    return {"subtotal": subtotal, "discount": discount, "coupon": off, "tax": tax, "total": taxable + tax}
