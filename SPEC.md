# Mock problem statement: Green Basket Natural Foods API

> Practice problem written in the style of the Byte City preliminary. Fictional shop, fictional data.

Green Basket sells natural foods (honey, red rice, ghee, mangoes, spices). Build an HTTP JSON API that manages its
products and customer orders. The automated grader will call your public base URL with public and hidden tests.
**Field names, status codes and error codes must match this document exactly.**

## General rules

1. Requests and responses use JSON (`Content-Type: application/json`).
2. **Money is an integer in poisha** (৳1 = 100 poisha). Never use decimals.
3. Dates use `YYYY-MM-DD`. A product is **expired** when `expiry_date` is earlier than the server's current date.
4. Every error response has exactly this shape:
   ```json
   { "error": { "code": "OUT_OF_STOCK", "message": "Human readable text" } }
   ```
5. Bad input of any kind (broken JSON, missing field, wrong type, unknown field, value out of range) → `400` with code `VALIDATION_ERROR`.
6. Unknown address → `404 NOT_FOUND`. Wrong HTTP method on a known address → `405 METHOD_NOT_ALLOWED`.
7. Each request should be answered in under 1 second.

## Error codes

| Code | Status | When |
|---|---|---|
| `VALIDATION_ERROR` | 400 | Input breaks a rule below |
| `NOT_FOUND` | 404 | Unknown address |
| `METHOD_NOT_ALLOWED` | 405 | Wrong method |
| `PRODUCT_NOT_FOUND` | 404 | SKU does not exist |
| `ORDER_NOT_FOUND` | 404 | Order id does not exist |
| `DUPLICATE_SKU` | 409 | Creating a product whose SKU already exists |
| `OUT_OF_STOCK` | 409 | An order asks for more than the stock |
| `PRODUCT_EXPIRED` | 422 | An order contains an expired product |
| `INVALID_TRANSITION` | 409 | Order status change not allowed |
| `IDEMPOTENCY_CONFLICT` | 409 | Same `Idempotency-Key` reused with a different order body |

## Product object

| Field | Type | Rule |
|---|---|---|
| `sku` | string | 3–40 characters, only `A-Z`, `0-9` and `-`. Unique. |
| `name` | string | 1–100 characters after trimming spaces |
| `category` | string | One of `fruits`, `vegetables`, `grains`, `dairy`, `honey`, `spices`, `oils`, `nuts` |
| `price` | integer | Poisha, greater than 0 |
| `stock` | integer | 0 or more |
| `unit` | string | 1–20 characters, e.g. `500g`, `1kg`, `1L` |
| `organic` | boolean | `true` / `false` |
| `expiry_date` | string | `YYYY-MM-DD`, a real calendar date |
| `expired` | boolean | **Response only.** Calculated by the server |

## Endpoints

### `GET /health`
`200` → `{"status":"ok"}`

### `POST /products`
Body: all product fields except `expired`. Unknown fields are not allowed.
- `201` → the product (with `expired`)
- `400 VALIDATION_ERROR`, `409 DUPLICATE_SKU`

### `GET /products`
Query parameters (all optional):

| Param | Rule | Default |
|---|---|---|
| `search` | Case-insensitive part of the name | none |
| `category` | One of the categories above (case-insensitive) | none |
| `organic` | `true` or `false` | none |
| `sort` | `name` or `price` | `name` |
| `order` | `asc` or `desc` | `asc` |
| `page` | Integer ≥ 1 | `1` |
| `limit` | Integer 1–100 | `10` |

Ties in sorting are broken by `sku` ascending. A page past the end returns an empty `items` list (not an error).
Any invalid parameter value → `400 VALIDATION_ERROR`.

`200` →
```json
{ "items": [ /* products */ ], "page": 1, "limit": 10, "total": 12 }
```
`total` is the number of products matching the filters (all pages).

### `GET /products/{sku}`
`200` → product · `404 PRODUCT_NOT_FOUND`

### `PATCH /products/{sku}`
Body: `{"price": 120000}` and/or `{"stock": 40}` (absolute new values, same rules as above). At least one field. No other fields.
`200` → updated product · `400 VALIDATION_ERROR` · `404 PRODUCT_NOT_FOUND`

### `POST /orders`
Optional header: `Idempotency-Key` (1–100 characters).

Body:
```json
{ "customer_name": "Rahim", "items": [ { "sku": "HONEY-SUNDARBAN-500G", "qty": 2 } ] }
```
- `customer_name`: 1–80 characters after trimming
- `items`: 1–20 entries; each SKU may appear **only once**; `qty` integer 1–100

Checks happen in this order, and the **first** failing check decides the response:
1. Body rules → `400 VALIDATION_ERROR`
2. Every SKU exists → else `404 PRODUCT_NOT_FOUND`
3. No product is expired → else `422 PRODUCT_EXPIRED`
4. Every item has enough stock → else `409 OUT_OF_STOCK`

**All or nothing:** if any check fails, no stock changes at all. On success, stock of every item is reduced.

`201` →
```json
{
  "id": "ORD-0001",
  "customer_name": "Rahim",
  "items": [ { "sku": "HONEY-SUNDARBAN-500G", "name": "Sundarban Wild Honey", "qty": 2, "unit_price": 65000, "line_total": 130000 } ],
  "total": 130000,
  "status": "placed",
  "created_at": "2026-12-05T14:03:11Z"
}
```
`unit_price` is the product's price when ordered. `total` is the sum of `line_total`.

**Idempotency:** if the same `Idempotency-Key` arrives again with the same body, return the **original** order with
status `200` and change nothing. Same key with a different body → `409 IDEMPOTENCY_CONFLICT`.

### `GET /orders/{id}`
`200` → order · `404 ORDER_NOT_FOUND`

### Order status changes
`POST /orders/{id}/pay` · `/ship` · `/deliver` · `/cancel` (no body needed)

```
placed ──pay──► paid ──ship──► shipped ──deliver──► delivered
  │              │
  └──cancel──────┴──► cancelled        (cancel puts the stock back)
```
Any other change (for example shipping a `placed` order, or cancelling a `shipped` one) → `409 INVALID_TRANSITION`.
`200` → updated order · `404 ORDER_NOT_FOUND`
