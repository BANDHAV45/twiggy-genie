from collections.abc import Iterable
from dataclasses import dataclass

from backend.app.models.catalogue import Dish
from backend.app.models.user import User

DIET_COMPATIBILITY = {
    "veg": frozenset({"veg"}),
    "jain": frozenset({"veg"}),
    "eggetarian": frozenset({"veg", "egg"}),
    "nonveg": frozenset({"veg", "egg", "nonveg"}),
}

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


@dataclass(frozen=True)
class PolicyViolation:
    code: str
    message: str


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    violations: tuple[PolicyViolation, ...] = ()


def check_diet(
    user_diet: str,
    dish: Dish,
) -> PolicyViolation | None:
    allowed_types = DIET_COMPATIBILITY.get(user_diet)

    if allowed_types is None:
        return PolicyViolation(
            "UNKNOWN_DIET",
            "Unsupported user dietary profile",
        )

    if dish.veg_type not in allowed_types:
        return PolicyViolation(
            "DIET_VIOLATION",
            f"{dish.name} is incompatible with the {user_diet} diet",
        )

    if user_diet == "jain" and dish.jain_friendly is not True:
        return PolicyViolation(
            "JAIN_VIOLATION",
            f"{dish.name} is not Jain-friendly",
        )

    return None


def normalize_allergens(
    allergens: Iterable[str],
) -> frozenset[str] | None:
    if allergens is None or isinstance(allergens, (str, bytes, dict)):
        return None

    try:
        values = frozenset(allergens)
    except TypeError:
        return None

    if not values.issubset(VALID_ALLERGENS):
        return None

    return values


def check_allergens(
    user_allergens: Iterable[str],
    dish: Dish,
    additional_allergens: Iterable[str] = (),
) -> PolicyViolation | None:
    stored = normalize_allergens(user_allergens)
    additional = normalize_allergens(additional_allergens)

    if stored is None or additional is None:
        return PolicyViolation(
            "UNKNOWN_ALLERGEN_RESTRICTION",
            "Invalid or unsupported allergen restriction",
        )

    if not isinstance(dish.allergens, list):
        return PolicyViolation(
            "UNKNOWN_ALLERGEN_DATA",
            "Dish allergen information is invalid or unavailable",
        )

    dish_allergens = normalize_allergens(dish.allergens)

    if dish_allergens is None:
        return PolicyViolation(
            "UNKNOWN_ALLERGEN_DATA",
            "Dish contains unrecognized allergen data",
        )

    restrictions = stored | additional
    conflicts = restrictions & dish_allergens

    if conflicts:
        names = ", ".join(sorted(conflicts))

        return PolicyViolation(
            "ALLERGEN_VIOLATION",
            f"{dish.name} contains: {names}",
        )

    return None


def evaluate_food_policy(
    user: User,
    dish: Dish,
    additional_allergens: Iterable[str] = (),
) -> PolicyDecision:
    violations = []

    diet_violation = check_diet(user.diet, dish)

    if diet_violation is not None:
        violations.append(diet_violation)

    allergen_violation = check_allergens(
        user.allergens,
        dish,
        additional_allergens,
    )

    if allergen_violation is not None:
        violations.append(allergen_violation)

    return PolicyDecision(
        allowed=not violations,
        violations=tuple(violations),
    )
