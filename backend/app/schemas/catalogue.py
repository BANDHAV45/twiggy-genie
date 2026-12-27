from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.auth import AllergenType


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, max_length=200)
    cuisine: str | None = Field(default=None, max_length=100)
    restaurant_id: str | None = Field(default=None, max_length=20)
    restaurant_name: str | None = Field(default=None, max_length=200)

    max_price: Decimal | None = Field(default=None, gt=0)
    min_rating: float = Field(default=0, ge=0, le=5)
    min_spice: int = Field(default=0, ge=0, le=5)
    max_spice: int = Field(default=5, ge=0, le=5)
    max_eta_minutes: int | None = Field(default=None, gt=0)

    additional_allergens: list[AllergenType] = Field(
        default_factory=list,
        max_length=7,
    )

    limit: int = Field(default=10, ge=1, le=50)


class DishRecommendation(BaseModel):
    dish_id: str
    dish_name: str
    restaurant_id: str
    restaurant_name: str
    city: str
    cuisine: str
    price: Decimal
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    spice_level: int
    dish_rating: float
    restaurant_rating: float
    eta_minutes: int
    match_score: float


class SearchResponse(BaseModel):
    total_matches: int
    results: list[DishRecommendation]
    message: str
