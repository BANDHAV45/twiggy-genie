from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.cart import CartItemResponse

OrderStatus = Literal[
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
]


class PreviewOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_total: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=10,
        decimal_places=2,
    )


class PreviewOrderResponse(BaseModel):
    confirmation_id: str
    cart_id: str
    cart_version: int
    restaurant_id: str
    restaurant_name: str
    items: list[CartItemResponse]
    total_quantity: int
    total: Decimal
    eta_minutes: int
    delivery_city: str
    delivery_address: str | None
    diet: str
    allergens: list[str]
    requires_reconfirmation: bool
    expires_at: datetime
    message: str


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(
        min_length=32,
        max_length=64,
    )

    confirmed: bool = Field(
        default=False,
        strict=True,
    )

    reconfirmed: bool = Field(
        default=False,
        strict=True,
    )


class OrderItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    dish_id: str
    dish_name: str
    quantity: int
    unit_price: Decimal
    subtotal: Decimal
    allergens: list[str]
    veg_type: str
    jain_friendly: bool


class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    status: OrderStatus
    total: Decimal
    eta_minutes: int
    delivery_city: str
    delivery_address: str | None
    diet_snapshot: str
    allergen_snapshot: list[str]
    items: list[OrderItemResponse]
    created_at: datetime
    updated_at: datetime
    cancelled_at: datetime | None


class OrderHistoryResponse(BaseModel):
    orders: list[OrderResponse]
    total_orders: int
