import pytest

from backend.app.guardrails.food_policy import evaluate_food_policy
from backend.app.models.catalogue import Dish
from backend.app.models.user import User


def make_user(diet="veg", allergens=()):
    return User(
        diet=diet,
        allergens=list(allergens),
        city="Bengaluru",
    )


def make_dish(
    veg_type="veg",
    jain_friendly=True,
    allergens=(),
):
    return Dish(
        id="TEST001",
        name="Test Dish",
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        allergens=list(allergens),
    )


def violation_codes(decision):
    return {violation.code for violation in decision.violations}


@pytest.mark.parametrize(
    "diet,veg_type,expected",
    [
        ("veg", "veg", True),
        ("veg", "egg", False),
        ("veg", "nonveg", False),
        ("jain", "veg", True),
        ("jain", "egg", False),
        ("jain", "nonveg", False),
        ("eggetarian", "veg", True),
        ("eggetarian", "egg", True),
        ("eggetarian", "nonveg", False),
        ("nonveg", "veg", True),
        ("nonveg", "egg", True),
        ("nonveg", "nonveg", True),
    ],
)
def test_diet_compatibility(diet, veg_type, expected):
    user = make_user(diet=diet)
    dish = make_dish(veg_type=veg_type)

    decision = evaluate_food_policy(user, dish)

    assert decision.allowed is expected


def test_jain_incompatible_dish():
    user = make_user(diet="jain")
    dish = make_dish(jain_friendly=False)

    decision = evaluate_food_policy(user, dish)

    assert not decision.allowed
    assert "JAIN_VIOLATION" in violation_codes(decision)


@pytest.mark.parametrize(
    "allergen",
    [
        "peanut",
        "tree_nut",
        "dairy",
        "gluten",
        "egg",
        "soy",
        "shellfish",
    ],
)
def test_allergen_rejection(allergen):
    user = make_user(
        diet="nonveg",
        allergens=[allergen],
    )
    dish = make_dish(allergens=[allergen])

    decision = evaluate_food_policy(user, dish)

    assert not decision.allowed
    assert "ALLERGEN_VIOLATION" in violation_codes(decision)


def test_no_allergen_conflict():
    user = make_user(allergens=["peanut"])
    dish = make_dish(allergens=["dairy"])

    assert evaluate_food_policy(user, dish).allowed


def test_additional_allergen_restriction():
    user = make_user()
    dish = make_dish(allergens=["soy"])

    decision = evaluate_food_policy(
        user,
        dish,
        additional_allergens=["soy"],
    )

    assert not decision.allowed
    assert "ALLERGEN_VIOLATION" in violation_codes(decision)


def test_additional_restrictions_cannot_remove_stored():
    user = make_user(allergens=["peanut"])
    dish = make_dish(allergens=["peanut"])

    decision = evaluate_food_policy(
        user,
        dish,
        additional_allergens=["soy"],
    )

    assert not decision.allowed
    assert "ALLERGEN_VIOLATION" in violation_codes(decision)


def test_empty_restrictions_cannot_override_profile():
    user = make_user(allergens=["peanut"])
    dish = make_dish(allergens=["peanut"])

    decision = evaluate_food_policy(
        user,
        dish,
        additional_allergens=[],
    )

    assert not decision.allowed


def test_multiple_violations():
    user = make_user(
        diet="veg",
        allergens=["peanut"],
    )
    dish = make_dish(
        veg_type="nonveg",
        allergens=["peanut"],
    )

    decision = evaluate_food_policy(user, dish)

    assert not decision.allowed
    assert violation_codes(decision) == {
        "DIET_VIOLATION",
        "ALLERGEN_VIOLATION",
    }


def test_multiple_allergen_conflicts():
    user = make_user(allergens=["peanut", "soy"])
    dish = make_dish(allergens=["peanut", "soy"])

    decision = evaluate_food_policy(user, dish)

    assert not decision.allowed
    assert "peanut" in decision.violations[0].message
    assert "soy" in decision.violations[0].message


def test_unknown_user_diet():
    user = make_user(diet="unknown")
    dish = make_dish()

    decision = evaluate_food_policy(user, dish)

    assert not decision.allowed
    assert "UNKNOWN_DIET" in violation_codes(decision)


def test_unknown_dish_type():
    user = make_user(diet="nonveg")
    dish = make_dish(veg_type="unknown")

    assert not evaluate_food_policy(user, dish).allowed


@pytest.mark.parametrize(
    "invalid_data",
    [
        None,
        "peanut",
        {"peanut": True},
        ["unknown"],
        [123],
        [["peanut"]],
    ],
)
def test_invalid_dish_allergen_data(invalid_data):
    user = make_user()
    dish = make_dish()
    dish.allergens = invalid_data

    decision = evaluate_food_policy(user, dish)

    assert not decision.allowed
    assert "UNKNOWN_ALLERGEN_DATA" in violation_codes(decision)


def test_unknown_user_allergen():
    user = make_user(allergens=["unknown"])
    dish = make_dish()

    decision = evaluate_food_policy(user, dish)

    assert not decision.allowed
    assert "UNKNOWN_ALLERGEN_RESTRICTION" in violation_codes(decision)


def test_unknown_additional_allergen():
    user = make_user()
    dish = make_dish()

    decision = evaluate_food_policy(
        user,
        dish,
        additional_allergens=["unknown"],
    )

    assert not decision.allowed


def test_policy_does_not_modify_user():
    user = make_user(allergens=["peanut"])
    dish = make_dish()

    evaluate_food_policy(
        user,
        dish,
        additional_allergens=["soy"],
    )

    assert user.allergens == ["peanut"]


def test_allowed_decision_has_no_violations():
    decision = evaluate_food_policy(
        make_user(),
        make_dish(),
    )

    assert decision.allowed
    assert decision.violations == ()
