"""The front door of the API: every address in SPEC.md and what it answers."""
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .models import CATEGORIES, OrderIn, ProductIn, ProductPatch
from .store import ApiError, store

app = FastAPI(
    title="Green Basket Natural Foods API",
    version="1.0.0",
    description="Practice API for the Byte City preliminary. See SPEC.md.",
)
INDEX = Path(__file__).resolve().parent.parent / "static" / "index.html"


# ---------- one error shape for everything (SPEC rule 4) ----------

def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


@app.exception_handler(ApiError)
async def api_error(_: Request, exc: ApiError):
    return error(exc.status, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    where = ".".join(str(part) for part in first["loc"] if part not in ("body", "query", "header"))
    text = first["msg"].removeprefix("Value error, ")
    return error(400, "VALIDATION_ERROR", f"{where}: {text}" if where else text)


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return error(404, "NOT_FOUND", "This address does not exist")
    if exc.status_code == 405:
        return error(405, "METHOD_NOT_ALLOWED", "This method is not allowed here")
    return error(exc.status_code, "HTTP_ERROR", str(exc.detail))


# ---------- health ----------

@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- products ----------

@app.post("/products", status_code=201)
def create_product(body: ProductIn):
    return store.add_product(body)


@app.get("/products")
def list_products(
    search: Optional[str] = Query(None, max_length=100),
    category: Optional[str] = None,
    organic: Optional[Literal["true", "false"]] = None,
    sort: Literal["name", "price"] = "name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
):
    if category is not None:
        category = category.strip().lower()
        if category not in CATEGORIES:
            raise ApiError(400, "VALIDATION_ERROR",
                           f"category: must be one of: {', '.join(CATEGORIES)}")
    organic_flag = None if organic is None else organic == "true"
    return store.list_products(search, category, organic_flag, sort, order, page, limit)


@app.get("/products/{sku}")
def get_product(sku: str):
    return store.view(store.get_product(sku))


@app.patch("/products/{sku}")
def update_product(sku: str, body: ProductPatch):
    return store.update_product(sku, body)


# ---------- orders ----------

@app.post("/orders", status_code=201)
def place_order(
    body: OrderIn,
    response: Response,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key", min_length=1, max_length=100),
):
    order, created = store.place_order(body, idempotency_key)
    if not created:
        response.status_code = 200
    return order


@app.get("/orders/{order_id}")
def get_order(order_id: str):
    return store.get_order(order_id)


@app.post("/orders/{order_id}/pay")
def pay_order(order_id: str):
    return store.change_status(order_id, "pay")


@app.post("/orders/{order_id}/ship")
def ship_order(order_id: str):
    return store.change_status(order_id, "ship")


@app.post("/orders/{order_id}/deliver")
def deliver_order(order_id: str):
    return store.change_status(order_id, "deliver")


@app.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str):
    return store.change_status(order_id, "cancel")


# ---------- demo shop window for people (not part of the graded API) ----------

@app.get("/", include_in_schema=False)
def shop_window():
    return FileResponse(INDEX)
