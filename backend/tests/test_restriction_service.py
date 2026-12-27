from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_catalogue import db as db  # noqa: PLC0414

from backend.app.models.cart import Cart
from backend.app.models.order import Order
from backend.app.models.user import User
from backend.app.recommendation.availability import IST
from backend.app.schemas.cart import AddToCartRequest
from backend.app.schemas.order import (
    PlaceOrderRequest,
    PreviewOrderRequest,
)
from backend.app.services.cart_service import (
    CartError,
    add_to_cart,
    clear_cart,
    get_cart,
    remove_from_cart,
)
from backend.app.services.order_service import (
    OrderError,
    place_order,
    preview_order,
)
from backend.app.services.restriction_service import (
    RestrictionError,
    detect_cart_conflicts,
    get_effective_allergens,
    get_persisted_restrictions,
    normalize_allergens,
    persist_restrictions,
)

FIXED_TIME = datetime(2026, 12, 26, 19, 0, tzinfo=IST)


def make_customer(
    db,
    email="restriction@example.com",
    allergens=("peanut",),
    is_active=True,
):
    customer = User(
        name="Restriction Test User",
        email=email,
        city="Bengaluru",
        address="Test delivery address",
        diet="veg",
        allergens=list(allergens),
        budget=Decimal(500),
        is_active=is_active,
    )

    db.add(customer)
    db.commit()

    return customer


@pytest.fixture
def customer(db):
    return make_customer(db)


def add_dish(db, customer, dish_id="D001", quantity=1):
    return add_to_cart(
        db,
        customer,
        AddToCartRequest(
            dish_id=dish_id,
            quantity=quantity,
        ),
        now=FIXED_TIME,
    )


# SECTION 1: Normalization


@pytest.mark.parametrize(
    "values,expected",
    [
        ([], ()),
        (["peanut"], ("peanut",)),
        (["soy", "egg"], ("egg", "soy")),
        (["soy", "soy"], ("soy",)),
        ([" PEANUT ", "SOY"], ("peanut", "soy")),
        (("egg", "dairy"), ("dairy", "egg")),
        (["shellfish"], ("shellfish",)),
        (["tree_nut"], ("tree_nut",)),
        (["gluten"], ("gluten",)),
    ],
)
def test_normalize_valid_allergens(values, expected):
    assert normalize_allergens(values) == expected


@pytest.mark.parametrize(
    "values,expected_code",
    [
        (["sesame"], "UNSUPPORTED_ALLERGEN"),
        (["unknown"], "UNSUPPORTED_ALLERGEN"),
        ([""], "UNSUPPORTED_ALLERGEN"),
        (["   "], "UNSUPPORTED_ALLERGEN"),
        ([123], "INVALID_ALLERGEN"),
        ([True], "INVALID_ALLERGEN"),
        ([None], "INVALID_ALLERGEN"),
        ("peanut", "INVALID_ALLERGEN_LIST"),
        (None, "INVALID_ALLERGEN_LIST"),
        ({"soy"}, "INVALID_ALLERGEN_LIST"),
        ({"soy": True}, "INVALID_ALLERGEN_LIST"),
    ],
)
def test_normalize_invalid_allergens(
    values,
    expected_code,
):
    with pytest.raises(RestrictionError) as exc:
        normalize_allergens(values)

    assert exc.value.code == expected_code


# SECTION 2: Persistence


def test_no_cart_restrictions(db, customer):
    assert get_persisted_restrictions(db, customer) == ()


def test_profile_restrictions_without_cart(db, customer):
    assert get_effective_allergens(db, customer) == ("peanut",)


def test_empty_update_does_not_create_cart(db, customer):
    result = persist_restrictions(db, customer, [])

    assert result.cart_id is None
    assert result.cart_version == 0
    assert result.changed is False
    assert get_cart(db, customer) is None


def test_persist_creates_cart(db, customer):
    result = persist_restrictions(db, customer, ["soy"])

    assert result.cart_id is not None
    assert result.cart_version == 1
    assert result.changed is True
    assert result.newly_added == ("soy",)

    cart = get_cart(db, customer)

    assert cart.additional_allergens == ["soy"]
    assert cart.items == []


def test_effective_allergen_union(db, customer):
    result = persist_restrictions(db, customer, ["soy", "egg"])

    assert result.stored_allergens == ("peanut",)
    assert result.additional_allergens == (
        "egg",
        "soy",
    )
    assert result.effective_allergens == (
        "egg",
        "peanut",
        "soy",
    )


def test_restrictions_survive_session_close(db, customer):
    user_id = customer.id
    engine = db.get_bind()

    persist_restrictions(db, customer, ["soy", "egg"])

    db.close()

    with Session(engine) as fresh_db:
        fresh_user = fresh_db.get(User, user_id)

        assert get_persisted_restrictions(fresh_db, fresh_user) == ("egg", "soy")

        assert get_effective_allergens(fresh_db, fresh_user) == ("egg", "peanut", "soy")


def test_profile_is_not_modified(db, customer):
    persist_restrictions(db, customer, ["soy"])

    db.refresh(customer)

    assert customer.allergens == ["peanut"]


# SECTION 3: Additive updates and idempotency


def test_additive_restrictions(db, customer):
    persist_restrictions(db, customer, ["soy"])

    result = persist_restrictions(db, customer, ["egg"])

    assert result.additional_allergens == (
        "egg",
        "soy",
    )
    assert result.newly_added == ("egg",)
    assert result.cart_version == 2


def test_duplicate_update_is_idempotent(db, customer):
    first = persist_restrictions(db, customer, ["soy"])

    second = persist_restrictions(db, customer, ["soy", "soy"])

    assert second.changed is False
    assert second.newly_added == ()
    assert second.cart_version == first.cart_version
    assert second.cart_id == first.cart_id


def test_empty_update_preserves_restrictions(db, customer):
    first = persist_restrictions(db, customer, ["soy"])

    second = persist_restrictions(db, customer, [])

    assert second.additional_allergens == ("soy",)
    assert second.changed is False
    assert second.cart_version == first.cart_version


def test_profile_overlap_is_deduplicated(db, customer):
    result = persist_restrictions(db, customer, ["peanut", "soy"])

    assert result.effective_allergens == (
        "peanut",
        "soy",
    )


def test_partial_overlap_adds_only_new_values(db, customer):
    persist_restrictions(db, customer, ["soy"])

    result = persist_restrictions(db, customer, ["soy", "egg"])

    assert result.newly_added == ("egg",)
    assert result.additional_allergens == (
        "egg",
        "soy",
    )


def test_only_one_cart_created(db, customer):
    persist_restrictions(db, customer, ["soy"])
    persist_restrictions(db, customer, ["egg"])

    count = db.scalar(
        select(func.count()).select_from(Cart).where(Cart.user_id == customer.id)
    )

    assert count == 1


# SECTION 4: User isolation


def test_restrictions_are_user_specific(db, customer):
    other = make_customer(
        db,
        email="other@example.com",
        allergens=(),
    )

    persist_restrictions(db, customer, ["soy"])

    assert get_persisted_restrictions(db, other) == ()

    assert get_effective_allergens(db, other) == ()


def test_independent_user_carts(db, customer):
    other = make_customer(
        db,
        email="other@example.com",
        allergens=(),
    )

    first = persist_restrictions(db, customer, ["soy"])

    second = persist_restrictions(db, other, ["egg"])

    assert first.cart_id != second.cart_id
    assert first.additional_allergens == ("soy",)
    assert second.additional_allergens == ("egg",)


# SECTION 5: Conflict detection


def test_no_cart_has_no_conflicts():
    assert detect_cart_conflicts(None, ("soy",)) == ()


def test_compatible_cart_has_no_conflicts(db, customer):
    add_dish(db, customer, "D001")

    result = persist_restrictions(db, customer, ["soy"])

    assert result.conflicts == ()
    assert result.has_conflicts is False


def test_existing_dish_conflict_detected(db, customer):
    add_dish(db, customer, "D008", quantity=2)

    result = persist_restrictions(db, customer, ["soy"])

    assert result.has_conflicts is True
    assert len(result.conflicts) == 1

    conflict = result.conflicts[0]

    assert conflict.dish_id == "D008"
    assert conflict.quantity == 2
    assert conflict.conflicting_allergens == ("soy",)


def test_conflicting_items_are_not_deleted(db, customer):
    add_dish(db, customer, "D008")

    persist_restrictions(db, customer, ["soy"])

    cart = get_cart(db, customer)

    assert len(cart.items) == 1
    assert cart.items[0].dish_id == "D008"


def test_conflict_does_not_rollback_restrictions(
    db,
    customer,
):
    add_dish(db, customer, "D008")

    result = persist_restrictions(db, customer, ["soy"])

    assert result.has_conflicts

    db.expire_all()

    assert get_persisted_restrictions(db, customer) == ("soy",)


def test_multiple_conflicts_detected(db, customer):
    customer.allergens = []
    db.commit()

    add_dish(db, customer, "D003")
    add_dish(db, customer, "D008")

    result = persist_restrictions(db, customer, ["soy", "peanut"])

    assert len(result.conflicts) == 2

    assert [conflict.dish_id for conflict in result.conflicts] == ["D003", "D008"]


def test_conflict_resolution_preserves_restrictions(
    db,
    customer,
):
    add_dish(db, customer, "D008")

    persist_restrictions(db, customer, ["soy"])

    remove_from_cart(db, customer, "D008")

    result = persist_restrictions(db, customer, [])

    assert result.has_conflicts is False
    assert result.additional_allergens == ("soy",)


# SECTION 6: Commerce integration


def test_new_restrictions_block_future_additions(
    db,
    customer,
):
    persist_restrictions(db, customer, ["soy"])

    with pytest.raises(CartError) as exc:
        add_dish(db, customer, "D008")

    assert exc.value.code == "ALLERGEN_VIOLATION"

    assert get_persisted_restrictions(db, customer) == ("soy",)


def test_compatible_addition_still_allowed(db, customer):
    persist_restrictions(db, customer, ["soy"])

    response = add_dish(db, customer, "D001")

    assert response.total_quantity == 1
    assert response.additional_allergens == ["soy"]


def test_clear_cart_preserves_restrictions(db, customer):
    add_dish(db, customer, "D001")

    persist_restrictions(db, customer, ["soy"])

    clear_cart(db, customer)

    assert get_persisted_restrictions(db, customer) == ("soy",)

    assert get_cart(db, customer).items == []


def test_conflicting_cart_cannot_preview(db, customer):
    add_dish(db, customer, "D008")

    persist_restrictions(db, customer, ["soy"])

    with pytest.raises(OrderError) as exc:
        preview_order(
            db,
            customer,
            PreviewOrderRequest(),
            now=FIXED_TIME,
        )

    assert exc.value.code == "ALLERGEN_VIOLATION"


def test_restrictions_invalidate_old_confirmation(
    db,
    customer,
):
    add_dish(db, customer, "D001")

    preview = preview_order(
        db,
        customer,
        PreviewOrderRequest(),
        now=FIXED_TIME,
    )

    result = persist_restrictions(db, customer, ["soy"])

    assert result.cart_version > preview.cart_version

    with pytest.raises(OrderError):
        place_order(
            db,
            customer,
            PlaceOrderRequest(
                confirmation_id=preview.confirmation_id,
                confirmed=True,
            ),
            now=FIXED_TIME,
        )

    count = db.scalar(select(func.count()).select_from(Order))

    assert count == 0


def test_fresh_confirmation_after_restriction_change(
    db,
    customer,
):
    add_dish(db, customer, "D001")

    persist_restrictions(db, customer, ["soy"])

    preview = preview_order(
        db,
        customer,
        PreviewOrderRequest(),
        now=FIXED_TIME,
    )

    assert set(preview.allergens) == {
        "peanut",
        "soy",
    }

    order = place_order(
        db,
        customer,
        PlaceOrderRequest(
            confirmation_id=preview.confirmation_id,
            confirmed=True,
        ),
        now=FIXED_TIME,
    )

    assert order.status == "PLACED"

    assert set(order.allergen_snapshot) == {
        "peanut",
        "soy",
    }

    assert get_persisted_restrictions(db, customer) == ("soy",)


# SECTION 7: Error handling and account security


def test_invalid_update_preserves_existing_data(
    db,
    customer,
):
    first = persist_restrictions(db, customer, ["soy"])

    with pytest.raises(RestrictionError):
        persist_restrictions(db, customer, ["egg", "sesame"])

    cart = get_cart(db, customer)

    assert cart.additional_allergens == ["soy"]
    assert cart.version == first.cart_version


def test_inactive_user_rejected(db):
    customer = make_customer(
        db,
        is_active=False,
    )

    with pytest.raises(RestrictionError) as exc:
        persist_restrictions(db, customer, ["soy"])

    assert exc.value.code == "INACTIVE_USER"
    assert get_cart(db, customer) is None


def test_nonexistent_user_rejected(db):
    customer = User(
        id="nonexistent-user",
        city="Bengaluru",
        diet="veg",
        allergens=[],
        budget=Decimal(500),
    )

    with pytest.raises(RestrictionError) as exc:
        persist_restrictions(db, customer, ["soy"])

    assert exc.value.code == "USER_NOT_FOUND"


def test_invalid_update_does_not_create_cart(
    db,
    customer,
):
    with pytest.raises(RestrictionError):
        persist_restrictions(db, customer, ["sesame"])

    assert get_cart(db, customer) is None
