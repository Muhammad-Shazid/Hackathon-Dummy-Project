"""The shop's memory: products, orders and the business rules.

Everything lives in Python dictionaries (no database), which the spec allows.
A lock makes sure two orders arriving at the same moment cannot both take
the last jar of honey.
"""
import threading
from datetime import date, datetime, timezone

from .models import OrderIn, ProductIn, ProductPatch


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def today() -> date:
    return date.today()


# Fictional starter products. Prices are in poisha (৳650.00 = 65000).
SEED_PRODUCTS = [
    ("HONEY-SUNDARBAN-500G", "Sundarban Wild Honey", "honey", 65000, 20, "500g", True, "2027-12-31"),
    ("HONEY-MUSTARD-1KG", "Mustard Flower Honey", "honey", 90000, 8, "1kg", True, "2027-10-15"),
    ("RICE-RED-5KG", "Red Rice (Lal Chal)", "grains", 55000, 30, "5kg", True, "2027-06-30"),
    ("RICE-KATARI-5KG", "Katarivog Aromatic Rice", "grains", 62000, 25, "5kg", False, "2027-08-31"),
    ("GHEE-COW-400G", "Pure Cow Ghee", "dairy", 85000, 12, "400g", False, "2027-03-31"),
    ("MANGO-HIMSAGAR-1KG", "Himsagar Mango", "fruits", 18000, 40, "1kg", True, "2026-12-20"),
    ("TURMERIC-PWD-200G", "Turmeric Powder", "spices", 9000, 50, "200g", True, "2027-11-30"),
    ("CHILI-RED-100G", "Dried Red Chili", "spices", 6000, 35, "100g", False, "2027-09-30"),
    ("OIL-MUSTARD-1L", "Cold-Pressed Mustard Oil", "oils", 32000, 18, "1L", True, "2027-07-31"),
    ("CASHEW-250G", "Raw Cashew Nuts", "nuts", 42000, 15, "250g", False, "2027-04-30"),
    ("SPINACH-RED-500G", "Red Spinach (Lal Shak)", "vegetables", 4000, 22, "500g", True, "2026-12-08"),
    ("JAGGERY-DATE-1KG", "Date Palm Jaggery (Khejur Gur)", "spices", 38000, 6, "1kg", True, "2026-01-31"),
]

TRANSITIONS = {
    "pay": ({"placed"}, "paid"),
    "ship": ({"paid"}, "shipped"),
    "deliver": ({"shipped"}, "delivered"),
    "cancel": ({"placed", "paid"}, "cancelled"),
}


class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.products: dict[str, dict] = {}
            self.orders: dict[str, dict] = {}
            self.idempotency: dict[str, tuple] = {}
            self.next_order = 1
            for row in SEED_PRODUCTS:
                fields = dict(zip(
                    ("sku", "name", "category", "price", "stock", "unit", "organic", "expiry_date"), row))
                self.products[fields["sku"]] = fields

    # ---------- products ----------

    def view(self, product: dict) -> dict:
        expired = date.fromisoformat(product["expiry_date"]) < today()
        return {**product, "expired": expired}

    def get_product(self, sku: str) -> dict:
        product = self.products.get(sku)
        if product is None:
            raise ApiError(404, "PRODUCT_NOT_FOUND", f"No product with sku {sku}")
        return product

    def add_product(self, data: ProductIn) -> dict:
        with self.lock:
            if data.sku in self.products:
                raise ApiError(409, "DUPLICATE_SKU", f"A product with sku {data.sku} already exists")
            self.products[data.sku] = data.model_dump()
            return self.view(self.products[data.sku])

    def update_product(self, sku: str, data: ProductPatch) -> dict:
        with self.lock:
            product = self.get_product(sku)
            for field in data.model_fields_set:
                product[field] = getattr(data, field)
            return self.view(product)

    def list_products(self, search, category, organic, sort, order, page, limit) -> dict:
        items = list(self.products.values())
        if search:
            needle = search.strip().casefold()
            items = [p for p in items if needle in p["name"].casefold()]
        if category:
            items = [p for p in items if p["category"] == category]
        if organic is not None:
            items = [p for p in items if p["organic"] is organic]
        # Sort by sku first, then by the chosen field: Python's sort is stable,
        # so equal prices or names stay in sku order (the spec's tie rule).
        items.sort(key=lambda p: p["sku"])
        key = (lambda p: p["name"].casefold()) if sort == "name" else (lambda p: p["price"])
        items.sort(key=key, reverse=(order == "desc"))
        start = (page - 1) * limit
        return {
            "items": [self.view(p) for p in items[start:start + limit]],
            "page": page,
            "limit": limit,
            "total": len(items),
        }

    # ---------- orders ----------

    def get_order(self, order_id: str) -> dict:
        order = self.orders.get(order_id)
        if order is None:
            raise ApiError(404, "ORDER_NOT_FOUND", f"No order with id {order_id}")
        return order

    def place_order(self, data: OrderIn, key: str | None) -> tuple[dict, bool]:
        """Returns (order, created). created=False means an idempotent replay."""
        fingerprint = (data.customer_name, tuple((i.sku, i.qty) for i in data.items))
        with self.lock:
            if key is not None and key in self.idempotency:
                saved_fingerprint, order_id = self.idempotency[key]
                if saved_fingerprint != fingerprint:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT",
                                   "This Idempotency-Key was already used with a different order")
                return self.orders[order_id], False

            # Check everything first; change nothing until all checks pass.
            products = [self.get_product(i.sku) for i in data.items]          # 404
            for product in products:                                           # 422
                if self.view(product)["expired"]:
                    raise ApiError(422, "PRODUCT_EXPIRED",
                                   f"{product['sku']} expired on {product['expiry_date']}")
            for item, product in zip(data.items, products):                    # 409
                if item.qty > product["stock"]:
                    raise ApiError(409, "OUT_OF_STOCK",
                                   f"{product['sku']}: asked for {item.qty}, only {product['stock']} left")

            lines = []
            for item, product in zip(data.items, products):
                product["stock"] -= item.qty
                lines.append({
                    "sku": product["sku"],
                    "name": product["name"],
                    "qty": item.qty,
                    "unit_price": product["price"],
                    "line_total": product["price"] * item.qty,
                })
            order = {
                "id": f"ORD-{self.next_order:04d}",
                "customer_name": data.customer_name,
                "items": lines,
                "total": sum(line["line_total"] for line in lines),
                "status": "placed",
                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            self.next_order += 1
            self.orders[order["id"]] = order
            if key is not None:
                self.idempotency[key] = (fingerprint, order["id"])
            return order, True

    def change_status(self, order_id: str, action: str) -> dict:
        allowed_from, new_status = TRANSITIONS[action]
        with self.lock:
            order = self.get_order(order_id)
            if order["status"] not in allowed_from:
                raise ApiError(409, "INVALID_TRANSITION",
                               f"Cannot {action} an order that is {order['status']}")
            if action == "cancel":
                for line in order["items"]:
                    product = self.products.get(line["sku"])
                    if product is not None:
                        product["stock"] += line["qty"]
            order["status"] = new_status
            return order


store = Store()
