"""One test per rule in SPEC.md, plus the 'hidden test' traps a grader would try."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

import app.store as store_module
from app.main import app
from app.store import store

client = TestClient(app)
HONEY = "HONEY-SUNDARBAN-500G"   # price 65000, stock 20
GHEE = "GHEE-COW-400G"           # price 85000, stock 12
EXPIRED = "JAGGERY-DATE-1KG"     # expired 2026-01-31

NEW_PRODUCT = {
    "sku": "DATES-AJWA-500G", "name": "Ajwa Dates", "category": "fruits", "price": 120000,
    "stock": 5, "unit": "500g", "organic": True, "expiry_date": "2027-05-01",
}


@pytest.fixture(autouse=True)
def fresh_shop(monkeypatch):
    monkeypatch.setattr(store_module, "today", lambda: date(2026, 12, 5))
    store.reset()


def order(items, name="Rahim", key=None):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post("/orders", json={"customer_name": name, "items": items}, headers=headers)


def stock(sku):
    return client.get(f"/products/{sku}").json()["stock"]


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code


# ---------- health and general rules ----------

def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_unknown_address_is_404():
    assert_error(client.get("/does-not-exist"), 404, "NOT_FOUND")


def test_wrong_method_is_405():
    assert_error(client.delete("/health"), 405, "METHOD_NOT_ALLOWED")


def test_broken_json_is_400():
    r = client.post("/products", content=b"{not json", headers={"Content-Type": "application/json"})
    assert_error(r, 400, "VALIDATION_ERROR")


# ---------- creating products ----------

def test_create_product():
    r = client.post("/products", json=NEW_PRODUCT)
    assert r.status_code == 201
    assert r.json() == {**NEW_PRODUCT, "expired": False}
    assert client.get("/products/DATES-AJWA-500G").status_code == 200


def test_duplicate_sku_is_409():
    client.post("/products", json=NEW_PRODUCT)
    assert_error(client.post("/products", json=NEW_PRODUCT), 409, "DUPLICATE_SKU")


@pytest.mark.parametrize("field,value", [
    ("price", 0), ("price", -5), ("price", 10.5), ("price", "100"), ("price", True),
    ("stock", -1), ("organic", "yes"), ("category", "candy"), ("category", "Fruits"),
    ("sku", "ab"), ("sku", "lower-case"), ("name", "   "), ("expiry_date", "2027-02-30"),
    ("expiry_date", "01/05/2027"), ("unit", ""),
])
def test_bad_product_field_is_400(field, value):
    assert_error(client.post("/products", json={**NEW_PRODUCT, field: value}), 400, "VALIDATION_ERROR")


def test_missing_field_is_400():
    body = dict(NEW_PRODUCT)
    del body["price"]
    assert_error(client.post("/products", json=body), 400, "VALIDATION_ERROR")


def test_unknown_field_is_400():
    assert_error(client.post("/products", json={**NEW_PRODUCT, "discount": 5}), 400, "VALIDATION_ERROR")


def test_name_is_trimmed():
    r = client.post("/products", json={**NEW_PRODUCT, "name": "  Ajwa Dates  "})
    assert r.json()["name"] == "Ajwa Dates"


def test_expired_flag_is_calculated():
    assert client.get(f"/products/{EXPIRED}").json()["expired"] is True
    assert client.get(f"/products/{HONEY}").json()["expired"] is False


# ---------- reading products ----------

def test_unknown_product_is_404():
    assert_error(client.get("/products/NOPE-123"), 404, "PRODUCT_NOT_FOUND")


def test_list_defaults():
    body = client.get("/products").json()
    assert body["page"] == 1 and body["limit"] == 10 and body["total"] == 12
    assert len(body["items"]) == 10
    names = [p["name"].casefold() for p in body["items"]]
    assert names == sorted(names)


def test_search_is_case_insensitive():
    body = client.get("/products?search=HONEY").json()
    assert body["total"] == 2
    assert all("honey" in p["name"].lower() for p in body["items"])


def test_filter_category_and_organic():
    body = client.get("/products?category=Spices&organic=true").json()
    assert {p["sku"] for p in body["items"]} == {"TURMERIC-PWD-200G", "JAGGERY-DATE-1KG"}


def test_sort_price_desc_with_tie_break():
    client.post("/products", json={**NEW_PRODUCT, "sku": "AAA-HONEY", "price": 90000})
    items = client.get("/products?sort=price&order=desc&limit=3").json()["items"]
    assert [p["sku"] for p in items] == ["AAA-HONEY", "HONEY-MUSTARD-1KG", GHEE]
    prices = [p["price"] for p in client.get("/products?sort=price&order=desc&limit=100").json()["items"]]
    assert prices == sorted(prices, reverse=True)
    tied = [p["sku"] for p in client.get("/products?sort=price&limit=100").json()["items"] if p["price"] == 90000]
    assert tied == ["AAA-HONEY", "HONEY-MUSTARD-1KG"]


def test_pagination_and_page_past_end():
    page2 = client.get("/products?limit=5&page=2").json()
    assert len(page2["items"]) == 5 and page2["total"] == 12
    far = client.get("/products?page=999").json()
    assert far["items"] == [] and far["total"] == 12


@pytest.mark.parametrize("query", [
    "limit=0", "limit=101", "limit=abc", "page=0", "page=-1", "sort=stock",
    "order=up", "organic=yes", "category=candy",
])
def test_bad_list_params_are_400(query):
    assert_error(client.get(f"/products?{query}"), 400, "VALIDATION_ERROR")


# ---------- updating products ----------

def test_patch_stock_and_price():
    r = client.patch(f"/products/{HONEY}", json={"stock": 99, "price": 70000})
    assert r.status_code == 200 and r.json()["stock"] == 99 and r.json()["price"] == 70000


@pytest.mark.parametrize("body", [{}, {"stock": -1}, {"price": 0}, {"price": None}, {"name": "x"}])
def test_bad_patch_is_400(body):
    assert_error(client.patch(f"/products/{HONEY}", json=body), 400, "VALIDATION_ERROR")


def test_patch_unknown_is_404():
    assert_error(client.patch("/products/NOPE-123", json={"stock": 1}), 404, "PRODUCT_NOT_FOUND")


# ---------- placing orders ----------

def test_place_order_and_totals():
    r = order([{"sku": HONEY, "qty": 2}, {"sku": GHEE, "qty": 1}])
    assert r.status_code == 201
    body = r.json()
    assert body["id"] == "ORD-0001" and body["status"] == "placed"
    assert body["items"][0] == {"sku": HONEY, "name": "Sundarban Wild Honey", "qty": 2,
                                "unit_price": 65000, "line_total": 130000}
    assert body["total"] == 130000 + 85000
    assert body["created_at"].endswith("Z")
    assert stock(HONEY) == 18 and stock(GHEE) == 11
    assert client.get("/orders/ORD-0001").json() == body


def test_order_ids_count_up():
    order([{"sku": HONEY, "qty": 1}])
    assert order([{"sku": HONEY, "qty": 1}]).json()["id"] == "ORD-0002"


def test_out_of_stock_is_all_or_nothing():
    r = order([{"sku": HONEY, "qty": 2}, {"sku": GHEE, "qty": 13}])
    assert_error(r, 409, "OUT_OF_STOCK")
    assert stock(HONEY) == 20 and stock(GHEE) == 12
    assert_error(client.get("/orders/ORD-0001"), 404, "ORDER_NOT_FOUND")


def test_exact_stock_is_allowed():
    assert order([{"sku": GHEE, "qty": 12}]).status_code == 201
    assert stock(GHEE) == 0
    assert_error(order([{"sku": GHEE, "qty": 1}]), 409, "OUT_OF_STOCK")


def test_expired_product_is_422_and_nothing_changes():
    assert_error(order([{"sku": HONEY, "qty": 1}, {"sku": EXPIRED, "qty": 1}]), 422, "PRODUCT_EXPIRED")
    assert stock(HONEY) == 20


def test_check_order_404_before_422_before_409():
    assert_error(order([{"sku": EXPIRED, "qty": 100},{"sku": "NOPE-1", "qty": 1}]),
                 404, "PRODUCT_NOT_FOUND")
    assert_error(order([{"sku": GHEE, "qty": 100}, {"sku": EXPIRED, "qty": 1}]), 422, "PRODUCT_EXPIRED")


@pytest.mark.parametrize("items", [
    [], [{"sku": HONEY, "qty": 0}], [{"sku": HONEY, "qty": -1}], [{"sku": HONEY, "qty": 101}],
    [{"sku": HONEY, "qty": 1.5}], [{"sku": HONEY, "qty": "2"}], [{"sku": HONEY}],
    [{"sku": HONEY, "qty": 1}, {"sku": HONEY, "qty": 1}],
    [{"sku": HONEY, "qty": 1}] * 21,
])
def test_bad_order_items_are_400(items):
    assert_error(order(items), 400, "VALIDATION_ERROR")
    assert stock(HONEY) == 20


def test_blank_customer_name_is_400():
    assert_error(order([{"sku": HONEY, "qty": 1}], name="  "), 400, "VALIDATION_ERROR")


def test_unknown_order_is_404():
    assert_error(client.get("/orders/ORD-9999"), 404, "ORDER_NOT_FOUND")


# ---------- idempotency ----------

def test_same_key_returns_same_order_once():
    first = order([{"sku": HONEY, "qty": 3}], key="abc-1")
    again = order([{"sku": HONEY, "qty": 3}], key="abc-1")
    assert first.status_code == 201 and again.status_code == 200
    assert again.json() == first.json()
    assert stock(HONEY) == 17


def test_same_key_different_body_is_409():
    order([{"sku": HONEY, "qty": 3}], key="abc-2")
    assert_error(order([{"sku": HONEY, "qty": 4}], key="abc-2"), 409, "IDEMPOTENCY_CONFLICT")
    assert stock(HONEY) == 17


def test_failed_order_does_not_burn_key():
    assert_error(order([{"sku": GHEE, "qty": 50}], key="abc-3"), 409, "OUT_OF_STOCK")
    client.patch(f"/products/{GHEE}", json={"stock": 60})
    assert order([{"sku": GHEE, "qty": 50}], key="abc-3").status_code == 201


# ---------- order status machine ----------

def test_happy_path_lifecycle():
    oid = order([{"sku": HONEY, "qty": 1}]).json()["id"]
    for action, status in [("pay", "paid"), ("ship", "shipped"), ("deliver", "delivered")]:
        r = client.post(f"/orders/{oid}/{action}")
        assert r.status_code == 200 and r.json()["status"] == status


@pytest.mark.parametrize("steps,bad", [
    ([], "ship"), ([], "deliver"), (["pay"], "pay"), (["pay"], "deliver"),
    (["pay", "ship"], "cancel"), (["pay", "ship", "deliver"], "cancel"),
    (["cancel"], "pay"), (["cancel"], "cancel"),
])
def test_illegal_transitions_are_409(steps, bad):
    oid = order([{"sku": HONEY, "qty": 1}]).json()["id"]
    for step in steps:
        assert client.post(f"/orders/{oid}/{step}").status_code == 200
    before = client.get(f"/orders/{oid}").json()["status"]
    assert_error(client.post(f"/orders/{oid}/{bad}"), 409, "INVALID_TRANSITION")
    assert client.get(f"/orders/{oid}").json()["status"] == before


@pytest.mark.parametrize("steps", [[], ["pay"]])
def test_cancel_returns_stock(steps):
    oid = order([{"sku": HONEY, "qty": 5}, {"sku": GHEE, "qty": 2}]).json()["id"]
    for step in steps:
        client.post(f"/orders/{oid}/{step}")
    assert stock(HONEY) == 15
    r = client.post(f"/orders/{oid}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert stock(HONEY) == 20 and stock(GHEE) == 12


def test_transition_on_unknown_order_is_404():
    assert_error(client.post("/orders/ORD-9999/pay"), 404, "ORDER_NOT_FOUND")


def test_unknown_action_is_404():
    oid = order([{"sku": HONEY, "qty": 1}]).json()["id"]
    assert_error(client.post(f"/orders/{oid}/refund"), 404, "NOT_FOUND")


# ---------- many customers at once ----------

def test_parallel_orders_never_oversell():
    from concurrent.futures import ThreadPoolExecutor
    client.patch(f"/products/{GHEE}", json={"stock": 10})
    with ThreadPoolExecutor(max_workers=20) as pool:
        codes = list(pool.map(lambda _: order([{"sku": GHEE, "qty": 1}]).status_code, range(30)))
    assert codes.count(201) == 10 and codes.count(409) == 20
    assert stock(GHEE) == 0
