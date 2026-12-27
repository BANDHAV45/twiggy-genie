from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.auth import AllergenType


class AddRestrictionsRequest(BaseModel):
    """Request to persist additional allergen restrictions."""

    model_config = ConfigDict(extra="forbid")

    allergens: list[AllergenType] = Field(
        min_length=1,
        max_length=7,
        description=(
            "New allergen restrictions explicitly disclosed "
            "by the customer. Existing restrictions are retained."
        ),
    )


class CartAllergenConflictResponse(BaseModel):
    """An existing cart item conflicts with restrictions."""

    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
    )

    dish_id: str
    dish_name: str

    quantity: int = Field(
        ge=1,
        le=99,
    )

    conflicting_allergens: list[AllergenType] = Field(
        min_length=1,
        max_length=7,
    )


class RestrictionStateResponse(BaseModel):
    """Current persistent allergen restriction state."""

    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
    )

    cart_id: str | None = None

    cart_version: int = Field(
        ge=0,
    )

    stored_allergens: list[AllergenType]

    additional_allergens: list[AllergenType]

    effective_allergens: list[AllergenType]

    conflicts: list[CartAllergenConflictResponse]

    has_conflicts: bool


class RestrictionUpdateResponse(RestrictionStateResponse):
    """Result of an additive restriction update."""

    newly_added: list[AllergenType]

    changed: bool

    message: str
