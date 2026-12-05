"""Pretend grader: calls a running API over HTTP, like the contest's automated judge.

Usage:  python judge_check.py http://127.0.0.1:8000
Uses only Python's standard library. Creates its own products with fresh SKUs,
so it can be run again and again against the same server.
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
TAG = uuid.uuid4().hex[:6].upper()
results = []


def call(method, path, body=None, headers=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            status, text = res.status, res.read().decode()
    except urllib.error.HTTPError as err:
        status, text = err.code, err.read().decode()
    ms = (time.perf_counter() - start) * 1000
    try:
        payload = json.loads(text)
    except ValueError:
        payload = text
    return status, payload, ms


def check(kind, name, method, path, want_status, want_code=None, body=None, headers=None, raw=None, extra=None):
    status, payload, ms = call(method, path, body, headers, raw)
    ok = status == want_status
    if want_code:
        ok = ok and isinstance(payload, dict) and payload.get("error", {}).get("code") == want_code
    if ok and extra:
        ok = bool(extra(payload))
    results.append((kind, name, ok, status, ms))
    return payload


def product(sku, **over):
    body = {"sku": sku, "name": "Judge Test Honey", "category": "honey", "price": 50000,
            "stock": 5, "unit": "250g", "organic": True, "expiry_date": "2030-01-01"}
    body.update(over)
    return body


def stock_of(sku):
    return call("GET", f"/products/{sku}")[1]["stock"]


A, B, OLD = f"JA-{TAG}", f"JB-{TAG}", f"JX-{TAG}"

# Public-style tests (the happy paths an organiser would show you)
check("public", "health is 200", "GET", "/health", 200, extra=lambda p: p == {"status": "ok"})
check("public", "create product A", "POST", "/products", 201, body=product(A),
      extra=lambda p: p["expired"] is False)
check("public", "create product B", "POST", "/products", 201, body=product(B, price=12345, stock=3))
check("public", "create expired product", "POST", "/products", 201,
      body=product(OLD, expiry_date="2020-01-01"), extra=lambda p: p["expired"] is True)
check("public", "list products", "GET", "/products?limit=5", 200,
      extra=lambda p: set(p) == {"items", "page", "limit", "total"} and len(p["items"]) <= 5)
check("public", "get one product", "GET", f"/products/{A}", 200, extra=lambda p: p["sku"] == A)
first = check("public", "place order", "POST", "/orders", 201,
              body={"customer_name": "Judge", "items": [{"sku": A, "qty": 2}, {"sku": B, "qty": 1}]},
              extra=lambda p: p["total"] == 2 * 50000 + 12345 and p["status"] == "placed")
oid = first.get("id", "missing") if isinstance(first, dict) else "missing"
check("public", "stock went down", "GET", f"/products/{A}", 200, extra=lambda p: p["stock"] == 3)
check("public", "pay order", "POST", f"/orders/{oid}/pay", 200, extra=lambda p: p["status"] == "paid")

# Hidden-style tests (the traps)
check("hidden", "unknown address", "GET", "/nothing-here", 404, "NOT_FOUND")
check("hidden", "wrong method", "DELETE", "/health", 405, "METHOD_NOT_ALLOWED")
check("hidden", "broken JSON", "POST", "/products", 400, "VALIDATION_ERROR", raw=b"{oops")
check("hidden", "duplicate SKU", "POST", "/products", 409, "DUPLICATE_SKU", body=product(A))
check("hidden", "price as decimal", "POST", "/products", 400, "VALIDATION_ERROR", body=product(f"JC-{TAG}", price=10.5))
check("hidden", "price as text", "POST", "/products", 400, "VALIDATION_ERROR", body=product(f"JC-{TAG}", price="100"))
check("hidden", "impossible date 30 Feb", "POST", "/products", 400, "VALIDATION_ERROR",
      body=product(f"JC-{TAG}", expiry_date="2027-02-30"))
check("hidden", "unknown extra field", "POST", "/products", 400, "VALIDATION_ERROR",
      body={**product(f"JC-{TAG}"), "discount": 5})
check("hidden", "limit=0", "GET", "/products?limit=0", 400, "VALIDATION_ERROR")
check("hidden", "limit=1000", "GET", "/products?limit=1000", 400, "VALIDATION_ERROR")
check("hidden", "page far past end", "GET", "/products?page=9999", 200, extra=lambda p: p["items"] == [])
check("hidden", "unknown product", "GET", "/products/NOPE-NOPE", 404, "PRODUCT_NOT_FOUND")
check("hidden", "qty 0", "POST", "/orders", 400, "VALIDATION_ERROR",
      body={"customer_name": "J", "items": [{"sku": A, "qty": 0}]})
check("hidden", "empty basket", "POST", "/orders", 400, "VALIDATION_ERROR", body={"customer_name": "J", "items": []})
check("hidden", "same SKU twice in one order", "POST", "/orders", 400, "VALIDATION_ERROR",
      body={"customer_name": "J", "items": [{"sku": A, "qty": 1}, {"sku": A, "qty": 1}]})
check("hidden", "order unknown SKU", "POST", "/orders", 404, "PRODUCT_NOT_FOUND",
      body={"customer_name": "J", "items": [{"sku": "NOPE-NOPE", "qty": 1}]})
check("hidden", "order expired product", "POST", "/orders", 422, "PRODUCT_EXPIRED",
      body={"customer_name": "J", "items": [{"sku": OLD, "qty": 1}]})
before_a = stock_of(A)
check("hidden", "one item short → whole order refused", "POST", "/orders", 409, "OUT_OF_STOCK",
      body={"customer_name": "J", "items": [{"sku": A, "qty": 1}, {"sku": B, "qty": 99}]})
results.append(("hidden", "…and stock of A unchanged", stock_of(A) == before_a, 200, 0.0))
key = {"Idempotency-Key": f"judge-{TAG}"}
one = check("hidden", "idempotent order (first)", "POST", "/orders", 201, headers=key,
            body={"customer_name": "J", "items": [{"sku": A, "qty": 1}]})
check("hidden", "idempotent order (repeat → same order)", "POST", "/orders", 200, headers=key,
      body={"customer_name": "J", "items": [{"sku": A, "qty": 1}]},
      extra=lambda p: p.get("id") == one.get("id"))
results.append(("hidden", "…and stock taken only once", stock_of(A) == before_a - 1, 200, 0.0))
check("hidden", "same key, different order", "POST", "/orders", 409, "IDEMPOTENCY_CONFLICT", headers=key,
      body={"customer_name": "J", "items": [{"sku": A, "qty": 2}]})
check("hidden", "deliver before ship", "POST", f"/orders/{oid}/deliver", 409, "INVALID_TRANSITION")
check("hidden", "ship then cancel", "POST", f"/orders/{oid}/ship", 200)
check("hidden", "cancel a shipped order", "POST", f"/orders/{oid}/cancel", 409, "INVALID_TRANSITION")
check("hidden", "unknown order", "GET", "/orders/ORD-999999", 404, "ORDER_NOT_FOUND")
two = check("hidden", "order to cancel", "POST", "/orders", 201,
            body={"customer_name": "J", "items": [{"sku": B, "qty": 2}]})
check("hidden", "cancel puts stock back", "POST", f"/orders/{two.get('id')}/cancel", 200,
      extra=lambda p: p["status"] == "cancelled")
results.append(("hidden", "…B stock back to 2", stock_of(B) == 2, 200, 0.0))

# Report
width = max(len(r[1]) for r in results)
for kind, name, ok, status, ms in results:
    print(f"{'PASS' if ok else 'FAIL'}  [{kind:6}] {name:<{width}}  {status}  {ms:6.1f} ms")
timed = [r[4] for r in results if r[4] > 0]
passed = sum(r[2] for r in results)
print(f"\n{passed}/{len(results)} passed against {BASE}")
print(f"slowest response {max(timed):.1f} ms, average {sum(timed) / len(timed):.1f} ms")
sys.exit(0 if passed == len(results) else 1)
