from dataclasses import dataclass
from enum import Enum
from typing import Any

from pydantic import ValidationError

from backend.app.schemas.restriction import (
    RestrictionStateResponse,
)


class CartSafetyStatus(str, Enum):
    """Known safety states of a customer cart."""

    SAFE = "safe"
    CONFLICTED = "conflicted"
    UNKNOWN = "unknown"


class CartSafetyError(Exception):
    """Raised when cart safety information is invalid."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class CartConflict:
    """Immutable representation of a conflicting cart item."""

    dish_id: str
    dish_name: str
    quantity: int
    conflicting_allergens: tuple[str, ...]


@dataclass(frozen=True)
class CartSafetyState:
    """Verified snapshot of cart allergen safety."""

    status: CartSafetyStatus = CartSafetyStatus.UNKNOWN
    cart_id: str | None = None
    cart_version: int = 0

    stored_allergens: tuple[str, ...] = ()
    additional_allergens: tuple[str, ...] = ()
    effective_allergens: tuple[str, ...] = ()

    conflicts: tuple[CartConflict, ...] = ()

    @property
    def is_verified(self) -> bool:
        """Return whether restriction state is known."""

        return self.status != CartSafetyStatus.UNKNOWN

    @property
    def has_conflicts(self) -> bool:
        """Return whether known cart conflicts exist."""

        return self.status == CartSafetyStatus.CONFLICTED

    @property
    def requires_resolution(self) -> bool:
        """Return whether ordering must remain blocked."""

        return self.status != CartSafetyStatus.SAFE

    @property
    def conflicting_dish_ids(self) -> frozenset[str]:
        """Return identifiers of all conflicting dishes."""

        return frozenset(conflict.dish_id for conflict in self.conflicts)

    @classmethod
    def unknown(cls) -> "CartSafetyState":
        """Create an unverified safety state."""

        return cls(status=CartSafetyStatus.UNKNOWN)

    @classmethod
    def from_restriction_response(
        cls,
        data: dict[str, Any],
    ) -> "CartSafetyState":
        """Validate an authenticated restriction response."""

        if not isinstance(data, dict):
            raise CartSafetyError(
                "INVALID_RESTRICTION_RESPONSE",
                "Restriction response must be a dictionary.",
            )

        # Restriction updates contain additional metadata.
        # Select only the shared restriction-state fields.

        state_data = {
            key: value
            for key, value in data.items()
            if key in RestrictionStateResponse.model_fields
        }

        try:
            response = RestrictionStateResponse.model_validate(state_data)

        except ValidationError as exc:
            raise CartSafetyError(
                "INVALID_RESTRICTION_RESPONSE",
                "Restriction response failed schema validation.",
            ) from exc

        stored = set(response.stored_allergens)
        additional = set(response.additional_allergens)
        effective = set(response.effective_allergens)

        if effective != stored | additional:
            raise CartSafetyError(
                "INCONSISTENT_ALLERGEN_STATE",
                "Effective allergen restrictions are inconsistent.",
            )

        if response.has_conflicts != bool(response.conflicts):
            raise CartSafetyError(
                "INCONSISTENT_CONFLICT_STATE",
                "Cart conflict information is inconsistent.",
            )

        if response.cart_id is None and (
            response.cart_version != 0 or response.conflicts or additional
        ):
            raise CartSafetyError(
                "INCONSISTENT_CART_STATE",
                "Cart restriction state is inconsistent.",
            )

        conflicts: list[CartConflict] = []
        seen_dish_ids: set[str] = set()

        for conflict in response.conflicts:
            allergens = set(conflict.conflicting_allergens)

            if not allergens.issubset(effective):
                raise CartSafetyError(
                    "INVALID_CONFLICT_ALLERGENS",
                    "Conflict contains an unknown restriction.",
                )

            if conflict.dish_id in seen_dish_ids:
                raise CartSafetyError(
                    "DUPLICATE_CART_CONFLICT",
                    "Duplicate conflicting dish detected.",
                )

            seen_dish_ids.add(conflict.dish_id)

            conflicts.append(
                CartConflict(
                    dish_id=conflict.dish_id,
                    dish_name=conflict.dish_name,
                    quantity=conflict.quantity,
                    conflicting_allergens=tuple(sorted(allergens)),
                )
            )

        status = CartSafetyStatus.CONFLICTED if conflicts else CartSafetyStatus.SAFE

        return cls(
            status=status,
            cart_id=response.cart_id,
            cart_version=response.cart_version,
            stored_allergens=tuple(sorted(stored)),
            additional_allergens=tuple(sorted(additional)),
            effective_allergens=tuple(sorted(effective)),
            conflicts=tuple(
                sorted(
                    conflicts,
                    key=lambda conflict: conflict.dish_id,
                )
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        """Return a serializable cart safety snapshot."""

        return {
            "status": self.status.value,
            "is_verified": self.is_verified,
            "has_conflicts": self.has_conflicts,
            "requires_resolution": self.requires_resolution,
            "cart_id": self.cart_id,
            "cart_version": self.cart_version,
            "stored_allergens": list(self.stored_allergens),
            "additional_allergens": list(self.additional_allergens),
            "effective_allergens": list(self.effective_allergens),
            "conflicts": [
                {
                    "dish_id": conflict.dish_id,
                    "dish_name": conflict.dish_name,
                    "quantity": conflict.quantity,
                    "conflicting_allergens": list(conflict.conflicting_allergens),
                }
                for conflict in self.conflicts
            ],
        }
