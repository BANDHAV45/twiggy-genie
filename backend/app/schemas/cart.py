from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.auth import AllergenType


class AddToCartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=1, max_length=20)
    quantity: int = Field(default=1, ge=1, le=99, strict=True)

    additional_allergens: list[AllergenType] = Field(
        default_factory=list,
        max_length=7,
    )


class UpdateCartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=0, le=99, strict=True)


class CartItemResponse(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: Decimal
    subtotal: Decimal
    allergens: list[str]


class CartResponse(BaseModel):
    cart_id: str | None
    restaurant_id: str | None
    restaurant_name: str | None
    version: int
    items: list[CartItemResponse]
    total_quantity: int
    total: Decimal
    eta_minutes: int | None
    additional_allergens: list[str]
    warnings: list[str]
