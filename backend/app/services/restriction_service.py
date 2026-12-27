from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.cart import Cart
from backend.app.models.user import User
from backend.app.services.cart_service import (
    get_cart,
    get_or_create_cart,
)

VALID_ALLERGENS = frozenset(
    {
        "peanut",
        "tree_nut",
        "dairy",
        "gluten",
        "egg",
        "soy",
        "shellfish",
    }
)


class RestrictionError(Exception):
    """Persistent restriction service error."""

    def __init__(
        self,
        code: str,
        message: str,
    ):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class CartAllergenConflict:
    """An existing cart item violates restrictions."""

    dish_id: str
    dish_name: str
    quantity: int
    conflicting_allergens: tuple[str, ...]


@dataclass(frozen=True)
class RestrictionResult:
    """Result of a persistent restriction update."""

    user_id: str
    cart_id: str | None
    cart_version: int

    stored_allergens: tuple[str, ...]
    additional_allergens: tuple[str, ...]
    effective_allergens: tuple[str, ...]
    newly_added: tuple[str, ...]

    conflicts: tuple[CartAllergenConflict, ...]
    changed: bool

    @property
    def has_conflicts(self) -> bool:
        return bool(self.conflicts)


def normalize_allergens(
    allergens: list[str] | tuple[str, ...],
) -> tuple[str, ...]:
    """Validate and normalize supported allergens."""

    if not isinstance(allergens, (list, tuple)):
        raise RestrictionError(
            "INVALID_ALLERGEN_LIST",
            "Allergens must be a list or tuple.",
        )

    normalized: set[str] = set()

    for allergen in allergens:
        if not isinstance(allergen, str):
            raise RestrictionError(
                "INVALID_ALLERGEN",
                "Allergen values must be strings.",
            )

        value = allergen.strip().casefold()

        if value not in VALID_ALLERGENS:
            raise RestrictionError(
                "UNSUPPORTED_ALLERGEN",
                "An unsupported allergen was provided.",
            )

        normalized.add(value)

    return tuple(sorted(normalized))


def get_persisted_restrictions(
    db: Session,
    user: User,
) -> tuple[str, ...]:
    """Retrieve additional restrictions from the cart."""

    cart = get_cart(db, user)

    if cart is None:
        return ()

    return normalize_allergens(cart.additional_allergens)


def get_effective_allergens(
    db: Session,
    user: User,
) -> tuple[str, ...]:
    """Combine profile and persistent restrictions."""

    stored = normalize_allergens(user.allergens)

    additional = get_persisted_restrictions(
        db,
        user,
    )

    return tuple(sorted(set(stored) | set(additional)))


def detect_cart_conflicts(
    cart: Cart | None,
    effective_allergens: tuple[str, ...],
) -> tuple[CartAllergenConflict, ...]:
    """Identify conflicting cart items without removing them."""

    if cart is None:
        return ()

    restrictions = set(normalize_allergens(effective_allergens))

    conflicts: list[CartAllergenConflict] = []

    for item in cart.items:
        dish_allergens = set(normalize_allergens(item.dish.allergens))

        overlap = restrictions & dish_allergens

        if overlap:
            conflicts.append(
                CartAllergenConflict(
                    dish_id=item.dish_id,
                    dish_name=item.dish.name,
                    quantity=item.quantity,
                    conflicting_allergens=tuple(sorted(overlap)),
                )
            )

    return tuple(
        sorted(
            conflicts,
            key=lambda conflict: conflict.dish_id,
        )
    )


def persist_restrictions(
    db: Session,
    user: User,
    allergens: list[str] | tuple[str, ...],
) -> RestrictionResult:
    """Persist additive restrictions independently.

    Existing restrictions are never removed.
    Conflicting cart items are retained.
    Changed restrictions increment the cart version.

    This function owns its transaction and must be
    called using a dedicated database session.
    """

    requested = normalize_allergens(allergens)

    try:
        # Serialize restriction updates for the same
        # user on databases supporting row-level locks.
        statement = (
            select(User)
            .where(User.id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        current_user = db.scalar(statement)

        if current_user is None:
            raise RestrictionError(
                "USER_NOT_FOUND",
                "Customer account does not exist.",
            )

        if not current_user.is_active:
            raise RestrictionError(
                "INACTIVE_USER",
                "Customer account is inactive.",
            )

        stored = normalize_allergens(current_user.allergens)

        cart = get_cart(
            db,
            current_user,
            lock=True,
        )

        existing = (
            normalize_allergens(cart.additional_allergens) if cart is not None else ()
        )

        merged = tuple(sorted(set(existing) | set(requested)))

        newly_added = tuple(sorted(set(merged) - set(existing)))

        changed = bool(newly_added)

        if changed:
            if cart is None:
                cart = get_or_create_cart(
                    db,
                    current_user,
                )

            # Assign a new list so SQLAlchemy detects
            # the JSON column modification.
            cart.additional_allergens = list(merged)
            cart.version += 1

        effective = tuple(sorted(set(stored) | set(merged)))

        db.flush()

        conflicts = detect_cart_conflicts(
            cart,
            effective,
        )

        result = RestrictionResult(
            user_id=current_user.id,
            cart_id=(cart.id if cart is not None else None),
            cart_version=(cart.version if cart is not None else 0),
            stored_allergens=stored,
            additional_allergens=merged,
            effective_allergens=effective,
            newly_added=newly_added,
            conflicts=conflicts,
            changed=changed,
        )

        # Commit even when conflicting cart items exist.
        db.commit()

        return result

    except Exception:
        db.rollback()
        raise
