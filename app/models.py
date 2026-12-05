"""Input rules from SPEC.md, written as Pydantic models.

If a request breaks any rule here, FastAPI raises a validation error,
which app/main.py turns into 400 VALIDATION_ERROR.
"""
import re
from datetime import date
from typing import Annotated, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

CATEGORIES = ("fruits", "vegetables", "grains", "dairy", "honey", "spices", "oils", "nuts")
SKU_PATTERN = re.compile(r"[A-Z0-9-]{3,40}")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

Price = Annotated[StrictInt, Field(gt=0)]
Stock = Annotated[StrictInt, Field(ge=0)]
Qty = Annotated[StrictInt, Field(ge=1, le=100)]


def trimmed(value: str, low: int, high: int, label: str) -> str:
    value = value.strip()
    if not low <= len(value) <= high:
        raise ValueError(f"{label} must be {low}-{high} characters after trimming spaces")
    return value


class StrictModel(BaseModel):
    # Unknown fields are refused (SPEC rule 5).
    model_config = ConfigDict(extra="forbid")


class ProductIn(StrictModel):
    sku: StrictStr
    name: StrictStr
    category: StrictStr
    price: Price
    stock: Stock
    unit: StrictStr
    organic: StrictBool
    expiry_date: StrictStr

    @field_validator("sku")
    @classmethod
    def check_sku(cls, v: str) -> str:
        if not SKU_PATTERN.fullmatch(v):
            raise ValueError("sku must be 3-40 characters using only A-Z, 0-9 and -")
        return v

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        return trimmed(v, 1, 100, "name")

    @field_validator("unit")
    @classmethod
    def check_unit(cls, v: str) -> str:
        return trimmed(v, 1, 20, "unit")

    @field_validator("category")
    @classmethod
    def check_category(cls, v: str) -> str:
        if v not in CATEGORIES:
            raise ValueError(f"category must be one of: {', '.join(CATEGORIES)}")
        return v

    @field_validator("expiry_date")
    @classmethod
    def check_date(cls, v: str) -> str:
        try:
            if not DATE_PATTERN.fullmatch(v):
                raise ValueError
            date.fromisoformat(v)
        except ValueError:
            raise ValueError("expiry_date must be a real date in YYYY-MM-DD format") from None
        return v


class ProductPatch(StrictModel):
    price: Optional[Price] = None
    stock: Optional[Stock] = None

    @field_validator("price", "stock", mode="before")
    @classmethod
    def no_null(cls, v):
        if v is None:
            raise ValueError("value cannot be null")
        return v

    @model_validator(mode="after")
    def at_least_one(self):
        if not self.model_fields_set:
            raise ValueError("send at least one of price or stock")
        return self


class OrderItemIn(StrictModel):
    sku: StrictStr
    qty: Qty

    @field_validator("sku")
    @classmethod
    def check_sku(cls, v: str) -> str:
        return trimmed(v, 1, 40, "sku")


class OrderIn(StrictModel):
    customer_name: StrictStr
    items: Annotated[list[OrderItemIn], Field(min_length=1, max_length=20)]

    @field_validator("customer_name")
    @classmethod
    def check_name(cls, v: str) -> str:
        return trimmed(v, 1, 80, "customer_name")

    @field_validator("items")
    @classmethod
    def no_duplicate_sku(cls, items):
        skus = [item.sku for item in items]
        if len(skus) != len(set(skus)):
            raise ValueError("each sku may appear only once in an order")
        return items
