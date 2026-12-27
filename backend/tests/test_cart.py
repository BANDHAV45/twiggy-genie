from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from test_catalogue import db as db  # noqa: PLC0414

from backend.app.models.user import User
from backend.app.recommendation.availability import IST
from backend.app.schemas.cart import (
    AddToCartRequest,
    UpdateCartRequest,
)
from backend.app.services.cart_service import (
    CartError,
    add_to_cart,
    clear_cart,
    remove_from_cart,
    update_cart_item,
    view_cart,
)

FIXED_TIME = datetime(2026, 12, 26, 19, 0, tzinfo=IST)


@pytest.fixture
def customer(db):
    user = User(
        name="Cart Test User",
        email="cart@example.com",
        city="Bengaluru",
        diet="veg",
        allergens=["peanut"],
        budget=Decimal(500),
    )

    db.add(user)
    db.commit()

    return user


def add_item(db, customer, dish_id="D001", quantity=1, **kwargs):
    return add_to_cart(
        db,
        customer,
        AddToCartRequest(
            dish_id=dish_id,
            quantity=quantity,
            **kwargs,
        ),
        FIXED_TIME,
    )


def test_empty_cart(db, customer):
    result = view_cart(db, customer)

    assert result.items == []
    assert result.total == 0
    assert result.version == 0


def test_add_item(db, customer):
    result = add_item(db, customer)

    assert result.total == Decimal(150)
    assert result.total_quantity == 1
    assert result.version == 1
    assert result.restaurant_id == "R001"


def test_add_multiple_quantities(db, customer):
    result = add_item(db, customer, quantity=3)

    assert result.total == Decimal(450)
    assert result.total_quantity == 3


def test_duplicate_dish_merges_quantity(db, customer):
    add_item(db, customer)
    result = add_item(db, customer, quantity=2)

    assert len(result.items) == 1
    assert result.total_quantity == 3
    assert result.version == 2


def test_cart_persistence(db, customer):
    add_item(db, customer, quantity=2)

    db.expire_all()
    result = view_cart(db, customer)

    assert result.total == Decimal(300)
    assert result.total_quantity == 2


@pytest.mark.parametrize(
    "dish_id",
    ["D002", "D003", "D006", "D007", "UNKNOWN"],
)
def test_reject_invalid_dishes(db, customer, dish_id):
    with pytest.raises(CartError):
        add_item(db, customer, dish_id=dish_id)

    assert view_cart(db, customer).items == []


def test_additional_allergen_rejection(db, customer):
    with pytest.raises(CartError):
        add_item(
            db,
            customer,
            dish_id="D008",
            additional_allergens=["soy"],
        )


def test_additional_allergens_persist(db, customer):
    result = add_item(
        db,
        customer,
        additional_allergens=["soy"],
    )

    assert "soy" in result.additional_allergens

    with pytest.raises(CartError):
        add_item(db, customer, dish_id="D008")


def test_existing_item_allergen_conflict(db, customer):
    add_item(db, customer, dish_id="D008")

    with pytest.raises(CartError):
        add_item(
            db,
            customer,
            additional_allergens=["soy"],
        )

    result = view_cart(db, customer)

    assert result.total_quantity == 1
    assert result.version == 1


def test_update_quantity(db, customer):
    add_item(db, customer)

    result = update_cart_item(
        db,
        customer,
        "D001",
        UpdateCartRequest(quantity=3),
        FIXED_TIME,
    )

    assert result.total == Decimal(450)
    assert result.version == 2


def test_remove_item(db, customer):
    add_item(db, customer)

    result = remove_from_cart(db, customer, "D001")

    assert result.items == []
    assert result.total == 0
    assert result.restaurant_id is None
    assert result.version == 2


def test_clear_cart(db, customer):
    add_item(db, customer)
    add_item(db, customer, dish_id="D008")

    result = clear_cart(db, customer)

    assert result.items == []
    assert result.total == 0
    assert result.version == 3


def test_quantity_limit(db, customer):
    add_item(db, customer, quantity=99)

    with pytest.raises(CartError):
        add_item(db, customer)

    assert view_cart(db, customer).total_quantity == 99


def test_budget_warning(db, customer):
    result = add_item(db, customer, quantity=4)

    assert result.total == Decimal(600)
    assert any("budget" in warning.lower() for warning in result.warnings)


def test_high_value_order_warning(db, customer):
    result = add_item(db, customer, quantity=14)

    assert result.total == Decimal(2100)
    assert any("confirmation" in warning.lower() for warning in result.warnings)


def test_user_cart_isolation(db, customer):
    add_item(db, customer)

    second_user = User(
        name="Second User",
        email="second@example.com",
        city="Bengaluru",
        diet="veg",
        allergens=[],
        budget=Decimal(500),
    )

    db.add(second_user)
    db.commit()

    assert view_cart(db, second_user).items == []

    add_item(db, second_user, quantity=2)

    assert view_cart(db, customer).total == Decimal(150)
    assert view_cart(db, second_user).total == Decimal(300)


def test_failed_operation_preserves_cart(db, customer):
    add_item(db, customer)

    with pytest.raises(CartError):
        add_item(db, customer, dish_id="D003")

    result = view_cart(db, customer)

    assert result.total == Decimal(150)
    assert result.version == 1


def test_price_from_catalogue(db, customer):
    result = add_item(db, customer, quantity=2)

    assert result.items[0].unit_price == Decimal(150)
    assert result.items[0].subtotal == Decimal(300)


def test_customer_exists(db, customer):
    stored = db.scalar(select(User).where(User.id == customer.id))

    assert stored is not None
