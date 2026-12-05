"""Hidden checks for the shopkit tasks. Agents never see this folder.

Each check is a function that runs inside the finished project folder (the current directory)
and raises AssertionError (or anything else) when the work is not right. One check = one point.
Run one with:  python -B run_check.py TASK CHECK   (from inside the project folder)
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

CHECKS = {}
BASE_TEST_COUNT = 12


def check(task, name):
    def register(fn):
        CHECKS.setdefault(task, {})[name] = fn
        return fn
    return register


# ---------- helpers ----------

def shop(store_cls=None):
    from shopkit import catalog, storage
    if store_cls is None:
        store_cls = getattr(storage, "MemoryStore", None) or storage.JsonStore
    store = store_cls()
    catalog.seed(store)
    return store


def api_for(store=None):
    from shopkit.api import Api
    return Api(store if store is not None else shop())


def stock(store, pid):
    return store.get_product(pid)["stock"]


def node(script):
    """Run an ES module snippet with WEB = file URL of ./web/ ; passes when it exits 0."""
    web = Path.cwd() / "web"
    prelude = f'const WEB = {json.dumps(web.as_uri() + "/")};\n'
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "check.mjs"
        path.write_text(prelude + script, encoding="utf-8")
        done = subprocess.run(["node", str(path)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, (done.stdout + done.stderr)[-600:]


FAKE_FETCH = """
const calls = [];
const fakeFetch = async (url, init = {}) => {
  calls.push({ url, method: (init.method || "GET").toUpperCase(), body: init.body });
  return { ok: true, status: 200, json: async () => ({}) };
};
const { createClient } = await import(WEB + "client.js");
const client = createClient(fakeFetch, "");
"""


def count_tests():
    total = 0
    for path in Path("tests").rglob("*.py"):
        total += len(re.findall(r"^\s*def test_", path.read_text(encoding="utf-8", errors="ignore"), re.M))
    for path in Path("web").rglob("*.test.*js"):
        if "node_modules" in path.parts:
            continue
        total += len(re.findall(r"\b(?:test|it)\s*\(", path.read_text(encoding="utf-8", errors="ignore")))
    return total


def tests_added():
    assert count_tests() > BASE_TEST_COUNT, f"no new tests (found {count_tests()}, started with {BASE_TEST_COUNT})"


def run_cli(*argv):
    from shopkit import cli
    out = io.StringIO()
    code = cli.main(list(argv), out=out)
    return code, out.getvalue()


# ---------- bulk-discount (easy bug fix) ----------

@check("bulk-discount", "discount_at_exactly_10")
def _():
    from shopkit.pricing import order_total
    assert order_total([{"price_cents": 1000, "qty": 10}])["discount"] == 1000
    assert order_total([{"price_cents": 500, "qty": 4}, {"price_cents": 500, "qty": 6}])["discount"] == 500


@check("bulk-discount", "no_discount_below_10")
def _():
    from shopkit.pricing import order_total
    assert order_total([{"price_cents": 1000, "qty": 9}])["discount"] == 0


@check("bulk-discount", "tax_rounds_half_up")
def _():
    from shopkit.pricing import order_total
    t = order_total([{"price_cents": 25, "qty": 1}])            # 18% of 25 = 4.5 -> 5
    assert t["tax"] == 5 and t["total"] == 30, t
    assert order_total([{"price_cents": 1003, "qty": 1}])["tax"] == 181   # 180.54 -> 181


@check("bulk-discount", "discount_rounds_half_up")
def _():
    from shopkit.pricing import order_total
    t = order_total([{"price_cents": 1005, "qty": 1}, {"price_cents": 0, "qty": 9}])   # 10% of 1005 = 100.5
    assert t["discount"] == 101, t
    assert t["total"] == t["subtotal"] - t["discount"] + t["tax"]


@check("bulk-discount", "tests_added")
def _():
    tests_added()


# ---------- cancel-stock (diagnosis) ----------

@check("cancel-stock", "cancel_restores_stock")
def _():
    from shopkit.orders import cancel_order, place_order
    store = shop()
    order = place_order(store, "u1", [("p1", 5), ("p2", 2)])
    cancel_order(store, order["id"])
    assert stock(store, "p1") == 40 and stock(store, "p2") == 12


@check("cancel-stock", "duplicate_lines_rejected")
def _():
    from shopkit.orders import OrderError, place_order
    store = shop()
    try:
        place_order(store, "u1", [("p3", 5), ("p3", 5)])     # stock 8
    except OrderError:
        pass
    else:
        raise AssertionError("ordering 10 of a product with stock 8 on two lines was accepted")
    assert stock(store, "p3") == 8


@check("cancel-stock", "duplicate_lines_allowed_when_enough")
def _():
    from shopkit.orders import place_order
    store = shop()
    place_order(store, "u1", [("p3", 3), ("p3", 4)])
    assert stock(store, "p3") == 1


@check("cancel-stock", "double_cancel_safe")
def _():
    api = api_for()
    status, body = api.handle("POST", "/orders", {"user_id": "u1", "items": [{"product_id": "p2", "qty": 3}]})
    oid = body["order"]["id"]
    assert api.handle("POST", f"/orders/{oid}/cancel")[0] == 200
    status, _ = api.handle("POST", f"/orders/{oid}/cancel")
    assert status == 409, status
    assert stock(api.store, "p2") == 12


@check("cancel-stock", "failed_order_changes_nothing")
def _():
    from shopkit.orders import OrderError, place_order
    store = shop()
    for items in ([("p1", 1), ("missing", 1)], [("p1", 1), ("p3", 99)], [("p1", 2), ("p1", 39)]):
        try:
            place_order(store, "u1", items)
        except OrderError:
            pass
        else:
            raise AssertionError(f"order {items} should fail")
    assert stock(store, "p1") == 40 and stock(store, "p3") == 8


@check("cancel-stock", "tests_added")
def _():
    tests_added()


# ---------- coupons (feature) ----------

def _coupon_store(**coupon):
    store = shop()
    store.put_coupon({"code": "SAVE", "kind": "percent", "value": 10, **coupon})
    return store


@check("coupons", "percent_coupon_math")
def _():
    from shopkit.pricing import order_total
    t = order_total([{"price_cents": 1000, "qty": 2}], {"code": "S", "kind": "percent", "value": 10})
    assert (t["discount"], t["coupon"], t["tax"], t["total"]) == (0, 200, 324, 2124), t


@check("coupons", "fixed_coupon_never_negative")
def _():
    from shopkit.pricing import order_total
    t = order_total([{"price_cents": 1000, "qty": 2}], {"code": "F", "kind": "fixed", "value": 5000})
    assert (t["coupon"], t["tax"], t["total"]) == (2000, 0, 0), t


@check("coupons", "coupon_after_bulk_discount")
def _():
    from shopkit.pricing import order_total
    t = order_total([{"price_cents": 1000, "qty": 20}], {"code": "S", "kind": "percent", "value": 10})
    assert (t["discount"], t["coupon"], t["tax"], t["total"]) == (2000, 1800, 2916, 19116), t


@check("coupons", "min_subtotal_enforced")
def _():
    from shopkit.pricing import CouponError, order_total
    coupon = {"code": "BIG", "kind": "fixed", "value": 100, "min_subtotal_cents": 5000}
    try:
        order_total([{"price_cents": 1000, "qty": 2}], coupon)
    except CouponError:
        pass
    else:
        raise AssertionError("coupon below its minimum subtotal was accepted")
    assert order_total([{"price_cents": 1000, "qty": 5}], coupon)["coupon"] == 100


@check("coupons", "no_coupon_unchanged")
def _():
    from shopkit.pricing import order_total
    t = order_total([{"price_cents": 1000, "qty": 2}])
    assert t["coupon"] == 0 and t["subtotal"] == 2000 and t["discount"] == 0 and t["total"] == 2360, t


@check("coupons", "coupons_saved_in_file")
def _():
    from shopkit.storage import JsonStore
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "shop.json"
        JsonStore(path).put_coupon({"code": "KEEP", "kind": "fixed", "value": 50})
        assert JsonStore(path).get_coupon("KEEP")["value"] == 50
        assert JsonStore(path).get_coupon("NOPE") is None
        old = Path(tmp) / "old.json"
        old.write_text(json.dumps({"products": {}, "orders": {}, "next_order": 1}), encoding="utf-8")
        assert JsonStore(old).get_coupon("KEEP") is None


@check("coupons", "place_order_with_coupon")
def _():
    from shopkit.orders import place_order
    from shopkit.pricing import CouponError
    store = _coupon_store()
    order = place_order(store, "u1", [("p1", 2)], coupon_code="SAVE")
    assert order["coupon_code"] == "SAVE" and order["totals"]["coupon"] == 9980, order
    assert place_order(store, "u1", [("p1", 1)])["coupon_code"] is None
    try:
        place_order(store, "u1", [("p1", 1)], coupon_code="WRONG")
    except CouponError:
        pass
    else:
        raise AssertionError("unknown coupon accepted")
    assert stock(store, "p1") == 37


@check("coupons", "api_coupon")
def _():
    api = api_for(_coupon_store())
    status, body = api.handle("POST", "/orders", {"user_id": "u", "items": [{"product_id": "p3", "qty": 1}],
                                                  "coupon_code": "SAVE"})
    assert status == 201 and body["order"]["totals"]["coupon"] == 12990, (status, body)
    status, body = api.handle("POST", "/orders", {"user_id": "u", "items": [{"product_id": "p3", "qty": 1}],
                                                  "coupon_code": "WRONG"})
    assert status == 400 and isinstance(body.get("error"), str), (status, body)
    assert stock(api.store, "p3") == 7


@check("coupons", "tests_added")
def _():
    tests_added()


# ---------- order-history (full stack) ----------

def _iso(text):
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    assert value.utcoffset() is not None and value.utcoffset().total_seconds() == 0, f"not UTC: {text}"


@check("order-history", "place_records_history")
def _():
    from shopkit.orders import place_order
    order = place_order(shop(), "u1", [("p1", 1)])
    assert [h["status"] for h in order["history"]] == ["placed"], order
    _iso(order["history"][0]["at"])


@check("order-history", "cancel_appends_history")
def _():
    from shopkit.orders import cancel_order, place_order
    store = shop()
    order = place_order(store, "u1", [("p1", 1)])
    cancel_order(store, order["id"])
    history = store.get_order(order["id"])["history"]
    assert [h["status"] for h in history] == ["placed", "cancelled"], history
    for entry in history:
        _iso(entry["at"])


@check("order-history", "api_history_route")
def _():
    api = api_for()
    _, body = api.handle("POST", "/orders", {"user_id": "u", "items": [{"product_id": "p1", "qty": 1}]})
    oid = body["order"]["id"]
    api.handle("POST", f"/orders/{oid}/cancel")
    status, body = api.handle("GET", f"/orders/{oid}/history")
    assert status == 200 and [h["status"] for h in body["history"]] == ["placed", "cancelled"], (status, body)
    assert api.handle("GET", "/orders/999/history")[0] == 404
    assert api.handle("GET", f"/orders/{oid}")[0] == 200


@check("order-history", "legacy_orders_work")
def _():
    from shopkit.orders import cancel_order
    store = shop()
    oid = store.add_order({"user_id": "old", "lines": [{"product_id": "p1", "qty": 1, "price_cents": 49900}],
                           "totals": {"subtotal": 49900, "discount": 0, "tax": 8982, "total": 58882},
                           "status": "placed"})
    status, body = api_for(store).handle("GET", f"/orders/{oid}/history")
    assert status == 200 and body["history"] == [], (status, body)
    cancel_order(store, oid)
    assert [h["status"] for h in store.get_order(oid)["history"]] == ["cancelled"]


@check("order-history", "js_client_history")
def _():
    node(FAKE_FETCH + """
await client.getOrderHistory(7);
if (calls.length !== 1 || calls[0].method !== "GET" || !calls[0].url.endsWith("/orders/7/history"))
  throw new Error(JSON.stringify(calls));
""")


@check("order-history", "js_render_history")
def _():
    node("""
const { renderHistory } = await import(WEB + "render.js");
const html = renderHistory([{ status: "placed", at: "2026-12-05T10:00:00+00:00" },
                            { status: "<b>x</b>", at: "2026-12-05T11:00:00+00:00" }]);
if (!/<ol[^>]*class="history"/.test(html)) throw new Error("no ol.history: " + html);
if ((html.match(/<li\\b/g) || []).length !== 2) throw new Error("need 2 li: " + html);
if (!/data-status="placed"/.test(html)) throw new Error("data-status: " + html);
if (html.indexOf("placed") > html.indexOf("&lt;b&gt;")) throw new Error("order: " + html);
if (html.includes("<b>")) throw new Error("not escaped: " + html);
if (!html.includes("2026-12-05T10:00:00")) throw new Error("timestamp: " + html);
""")


@check("order-history", "js_render_empty")
def _():
    node("""
const { renderHistory } = await import(WEB + "render.js");
const html = renderHistory([]);
if (!/class="history-empty"/.test(html) || !html.includes("No history yet")) throw new Error(html);
""")


@check("order-history", "tests_added")
def _():
    tests_added()


# ---------- memory-store (refactor) ----------

def _scenario(store):
    from shopkit import catalog
    from shopkit.api import Api
    catalog.seed(store)
    api = Api(store)
    status, body = api.handle("POST", "/orders", {"user_id": "u1", "items": [{"product_id": "p1", "qty": 2}]})
    assert status == 201
    oid = body["order"]["id"]
    assert api.handle("POST", f"/orders/{oid}/cancel")[0] == 200
    assert api.handle("GET", f"/orders/{oid}")[1]["order"]["status"] == "cancelled"
    assert len(api.handle("GET", "/products")[1]["products"]) == 4
    assert len(store.list_orders("u1")) == 1


@check("memory-store", "memory_store_works")
def _():
    from shopkit.storage import MemoryStore
    _scenario(MemoryStore())


@check("memory-store", "memory_store_never_writes")
def _():
    from shopkit.storage import MemoryStore
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            _scenario(MemoryStore())
            assert list(Path(tmp).iterdir()) == [], list(Path(tmp).iterdir())
        finally:
            os.chdir(old)


@check("memory-store", "json_store_persists")
def _():
    from shopkit.storage import JsonStore
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "shop.json"
        _scenario(JsonStore(path))
        again = JsonStore(path)
        assert len(again.list_products()) == 4 and len(again.list_orders()) == 1


@check("memory-store", "json_store_requires_path")
def _():
    from shopkit.storage import JsonStore
    try:
        JsonStore()
    except (TypeError, ValueError):
        return
    raise AssertionError("JsonStore() without a path still works")


@check("memory-store", "make_store")
def _():
    from shopkit.storage import JsonStore, MemoryStore, make_store
    assert type(make_store()) is MemoryStore
    with tempfile.TemporaryDirectory() as tmp:
        assert isinstance(make_store(Path(tmp) / "s.json"), JsonStore)


@check("memory-store", "shared_base_class")
def _():
    from shopkit.storage import JsonStore, MemoryStore
    shared = [c for c in MemoryStore.__mro__ if c in JsonStore.__mro__ and c is not object]
    assert any("get_product" in vars(c) and "add_order" in vars(c) for c in shared), \
        "MemoryStore and JsonStore do not share their logic in a common base class"


@check("memory-store", "old_json_files_load")
def _():
    from shopkit.storage import JsonStore
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "old.json"
        path.write_text(json.dumps({"products": {"p9": {"id": "p9", "name": "Old", "price_cents": 1, "stock": 1,
                                                        "tags": []}}, "orders": {}, "next_order": 5}), encoding="utf-8")
        store = JsonStore(path)
        assert store.get_product("p9")["name"] == "Old"
        assert store.add_order({"user_id": "u", "lines": [], "totals": {}, "status": "placed"}) == 5


@check("memory-store", "callers_updated")
def _():
    import ast

    def is_raises(node):
        """True for `with self.assertRaises(...)`, `with pytest.raises(...)` and similar."""
        if not isinstance(node, ast.With):
            return False
        for item in node.items:
            call = item.context_expr
            func = getattr(call, "func", None)
            name = getattr(func, "attr", None) or getattr(func, "id", "")
            if isinstance(call, ast.Call) and name.startswith(("assertRaises", "raises")):
                return True
        return False

    def bare_calls(node, inside_raises=False):
        """Real JsonStore() calls with no arguments, outside blocks that expect an error."""
        found = []
        if isinstance(node, ast.Call) and not node.args and not node.keywords:
            func = node.func
            if getattr(func, "id", None) == "JsonStore" or getattr(func, "attr", None) == "JsonStore":
                if not inside_raises:
                    found.append(node.lineno)
        inside_raises = inside_raises or is_raises(node)
        for child in ast.iter_child_nodes(node):
            found += bare_calls(child, inside_raises)
        return found

    offenders = []
    for path in list(Path("shopkit").rglob("*.py")) + list(Path("tests").rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            offenders.append(f"{path} (does not parse)")
            continue
        offenders += [f"{path}:{line}" for line in bare_calls(tree)]
    assert not offenders, f"JsonStore() without a path still used in {offenders}"


# ---------- validation (cross-cutting) ----------

def _post(body):
    from shopkit.api import Api
    from shopkit import catalog
    from shopkit import storage
    store = (getattr(storage, "MemoryStore", None) or storage.JsonStore)()
    catalog.seed(store)
    return Api(store).handle("POST", "/orders", body)


def _field(body):
    status, answer = _post(body)
    assert status == 400, (body, status, answer)
    error = answer.get("error")
    assert isinstance(error, dict) and isinstance(error.get("message"), str) and error["message"], answer
    return error["field"]


@check("validation", "user_id_errors")
def _():
    for body in (None, [], "x", {"items": [{"product_id": "p1", "qty": 1}]},
                 {"user_id": "", "items": [{"product_id": "p1", "qty": 1}]},
                 {"user_id": 5, "items": [{"product_id": "p1", "qty": 1}]}):
        assert _field(body) == "user_id", body


@check("validation", "items_errors")
def _():
    for items in (None, "p1", [], {"product_id": "p1"}):
        body = {"user_id": "u"} if items is None else {"user_id": "u", "items": items}
        assert _field(body) == "items", body


@check("validation", "item_field_errors")
def _():
    good = {"product_id": "p1", "qty": 1}
    assert _field({"user_id": "u", "items": [good, "x"]}) == "items[1]"
    assert _field({"user_id": "u", "items": [{"qty": 1}]}) == "items[0].product_id"
    assert _field({"user_id": "u", "items": [{"product_id": 3, "qty": 1}]}) == "items[0].product_id"
    for qty in (0, -2, "2", 1.5, None, True):
        assert _field({"user_id": "u", "items": [good, {"product_id": "p2", "qty": qty}]}) == "items[1].qty", qty


@check("validation", "first_problem_only")
def _():
    assert _field({"user_id": "", "items": []}) == "user_id"
    assert _field({"user_id": "u", "items": [{"qty": 0}]}) == "items[0].product_id"


@check("validation", "valid_orders_unchanged")
def _():
    status, body = _post({"user_id": "u", "items": [{"product_id": "p1", "qty": 2}]})
    assert status == 201 and body["order"]["status"] == "placed"
    status, body = _post({"user_id": "u", "items": [{"product_id": "p3", "qty": 99}]})
    assert status == 409 and isinstance(body["error"], str), (status, body)


@check("validation", "never_raises")
def _():
    for body in (None, 0, {"user_id": None}, {"user_id": "u", "items": [None]}, {"user_id": "u", "items": [[1]]},
                 {"user_id": "u", "items": [{"product_id": None, "qty": None}]}, {"user_id": "u", "items": 5}):
        status, _ = _post(body)
        assert status == 400, (body, status)


@check("validation", "js_render_field_error")
def _():
    node("""
const { renderFieldError } = await import(WEB + "render.js");
const html = renderFieldError({ field: "items[0].qty", message: "must be <1>" });
if (!/<p[^>]*class="field-error"/.test(html)) throw new Error(html);
if (!/data-field="items\\[0\\]\\.qty"/.test(html)) throw new Error(html);
if (!html.includes("must be &lt;1&gt;") || html.includes("<1>")) throw new Error(html);
""")


@check("validation", "tests_added")
def _():
    tests_added()


# ---------- wishlist (large multi-part) ----------

@check("wishlist", "storage_ops")
def _():
    store = shop()
    assert store.get_wishlist("u1") == []
    store.add_to_wishlist("u1", "p2")
    store.add_to_wishlist("u1", "p1")
    store.add_to_wishlist("u1", "p2")
    assert store.get_wishlist("u1") == ["p2", "p1"]
    store.remove_from_wishlist("u1", "p2")
    store.remove_from_wishlist("u1", "p9")
    assert store.get_wishlist("u1") == ["p1"] and store.get_wishlist("u2") == []


@check("wishlist", "storage_persists")
def _():
    from shopkit.storage import JsonStore
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "shop.json"
        JsonStore(path).add_to_wishlist("u1", "p3")
        assert JsonStore(path).get_wishlist("u1") == ["p3"]
        old = Path(tmp) / "old.json"
        old.write_text(json.dumps({"products": {}, "orders": {}, "next_order": 1}), encoding="utf-8")
        assert JsonStore(old).get_wishlist("u1") == []


@check("wishlist", "price_drop_alerts")
def _():
    from shopkit.catalog import update_price
    store = shop()
    for user in ("zed", "amy", "bob"):
        store.add_to_wishlist(user, "p2")
    store.add_to_wishlist("bob", "p1")
    assert update_price(store, "p2", 300000) == ["amy", "bob", "zed"]
    assert store.get_product("p2")["price_cents"] == 300000
    assert update_price(store, "p2", 310000) == []
    assert update_price(store, "p2", 310000) == []
    assert update_price(store, "p3", 1) == []
    try:
        update_price(store, "nope", 1)
    except KeyError:
        pass
    else:
        raise AssertionError("unknown product did not raise KeyError")


@check("wishlist", "api_routes")
def _():
    api = api_for()
    status, body = api.handle("POST", "/users/u1/wishlist", {"product_id": "p3"})
    assert status == 201 and [p["id"] for p in body["items"]] == ["p3"], (status, body)
    api.handle("POST", "/users/u1/wishlist", {"product_id": "p1"})
    status, body = api.handle("GET", "/users/u1/wishlist")
    assert status == 200 and [p["id"] for p in body["items"]] == ["p3", "p1"]
    assert body["items"][0]["name"] == "Laptop Stand"
    status, body = api.handle("DELETE", "/users/u1/wishlist/p3")
    assert status == 200 and [p["id"] for p in body["items"]] == ["p1"]
    assert api.handle("POST", "/users/u1/wishlist", {"product_id": "ghost"})[0] == 404
    assert api.handle("GET", "/users/u2/wishlist") == (200, {"items": []})


@check("wishlist", "api_skips_deleted_products")
def _():
    store = shop()
    store.add_to_wishlist("u1", "gone")
    store.add_to_wishlist("u1", "p1")
    status, body = api_for(store).handle("GET", "/users/u1/wishlist")
    assert status == 200 and [p["id"] for p in body["items"]] == ["p1"], body


@check("wishlist", "cli_commands")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "shop.json")
        run_cli("--db", db, "seed")
        run_cli("--db", db, "wish", "u1", "p2")
        run_cli("--db", db, "wish", "u1", "p4")
        code, out = run_cli("--db", db, "wishlist", "u1")
        assert code in (0, None) and out.strip().splitlines() == ["Wireless Headphones", "USB Hub"], out


@check("wishlist", "js_client_wishlist")
def _():
    node(FAKE_FETCH + """
await client.getWishlist("u1");
await client.addToWishlist("u1", "p2");
await client.removeFromWishlist("u1", "p2");
const [a, b, c] = calls;
if (a.method !== "GET" || !a.url.endsWith("/users/u1/wishlist")) throw new Error(JSON.stringify(a));
if (b.method !== "POST" || !b.url.endsWith("/users/u1/wishlist") || JSON.parse(b.body).product_id !== "p2")
  throw new Error(JSON.stringify(b));
if (c.method !== "DELETE" || !c.url.endsWith("/users/u1/wishlist/p2")) throw new Error(JSON.stringify(c));
""")


@check("wishlist", "js_render_wishlist")
def _():
    node("""
const { renderWishlist, formatPrice } = await import(WEB + "render.js");
const html = renderWishlist([{ id: "p1", name: "Cable <x>", price_cents: 49900 }, { id: "p2", name: "Hub", price_cents: 100 }]);
if (!/<ul[^>]*class="wishlist"/.test(html)) throw new Error(html);
if ((html.match(/<li\\b/g) || []).length !== 2 || !/data-id="p1"/.test(html)) throw new Error(html);
if (!html.includes(formatPrice(49900)) || !html.includes("Cable &lt;x&gt;")) throw new Error(html);
const empty = renderWishlist([]);
if (!/class="wishlist-empty"/.test(empty) || !empty.includes("Your wishlist is empty")) throw new Error(empty);
""")


@check("wishlist", "tests_added")
def _():
    tests_added()


# ---------- search (feature from complaints) ----------

def _names(query, store=None):
    from shopkit.catalog import search
    return [p["name"] for p in search(store or shop(), query)]


@check("search", "case_insensitive")
def _():
    assert set(_names("usb")) == {"USB-C Cable", "USB Hub"}
    assert _names("LAPTOP") == ["Laptop Stand"]


@check("search", "matches_tags")
def _():
    assert _names("audio") == ["Wireless Headphones"]
    assert set(_names("desk")) == {"Laptop Stand", "USB Hub"}


@check("search", "every_word_must_match")
def _():
    assert _names("usb desk") == ["USB Hub"]
    assert _names("cable audio") == []


@check("search", "ranking")
def _():
    store = shop()
    for pid, name in (("q1", "Hub Cover"), ("q2", "hub"), ("q3", "Big Hub"), ("q4", "Hubcap")):
        store.put_product({"id": pid, "name": name, "price_cents": 1, "stock": 1, "tags": []})
    assert _names("hub", store) == ["hub", "Hub Cover", "Hubcap", "Big Hub", "USB Hub"], _names("hub", store)


@check("search", "blank_query")
def _():
    assert _names("") == [] and _names("   ") == []


@check("search", "api_and_cli_use_it")
def _():
    status, body = api_for().handle("GET", "/products/search?q=usb%20desk")
    assert status == 200 and [p["id"] for p in body["products"]] == ["p4"], body
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "shop.json")
        run_cli("--db", db, "seed")
        _, out = run_cli("--db", db, "search", "audio")
        assert out.strip() == "Wireless Headphones", out


@check("search", "tests_added")
def _():
    tests_added()
