from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from test_catalogue import db as db  # noqa: PLC0414

from backend.app.models.catalogue import Dish
from backend.app.models.order import Order, OrderConfirmation
from backend.app.models.user import User
from backend.app.recommendation.availability import IST
from backend.app.schemas.cart import AddToCartRequest
from backend.app.schemas.order import (
    PlaceOrderRequest,
    PreviewOrderRequest,
)
from backend.app.services.cart_service import (
    add_to_cart,
    view_cart,
)
from backend.app.services.order_service import (
    OrderError,
    cancel_order,
    get_order_history,
    place_order,
    preview_order,
    track_order,
)

FIXED_TIME = datetime(2026, 12, 26, 19, 0, tzinfo=IST)


@pytest.fixture
def customer(db):
    user = User(
        name="Order Test User",
        email="order@example.com",
        city="Bengaluru",
        address="Test delivery address",
        diet="veg",
        allergens=["peanut"],
        budget=Decimal(500),
    )

    db.add(user)
    db.commit()

    return user


def prepare_cart(db, customer, quantity=1):
    return add_to_cart(
        db,
        customer,
        AddToCartRequest(
            dish_id="D001",
            quantity=quantity,
        ),
        now=FIXED_TIME,
    )


def create_preview(db, customer):
    return preview_order(
        db,
        customer,
        PreviewOrderRequest(),
        now=FIXED_TIME,
    )


def execute_order(
    db,
    customer,
    confirmation_id,
    confirmed=True,
    reconfirmed=False,
    now=FIXED_TIME,
):
    return place_order(
        db,
        customer,
        PlaceOrderRequest(
            confirmation_id=confirmation_id,
            confirmed=confirmed,
            reconfirmed=reconfirmed,
        ),
        now=now,
    )


def create_order(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    return execute_order(
        db,
        customer,
        preview.confirmation_id,
    )


def test_empty_cart_preview_rejected(db, customer):
    with pytest.raises(OrderError) as exc:
        create_preview(db, customer)

    assert exc.value.code == "EMPTY_CART"


def test_preview_success(db, customer):
    prepare_cart(db, customer)

    preview = create_preview(db, customer)

    assert preview.total == Decimal(150)
    assert len(preview.confirmation_id) == 64
    assert preview.cart_version == 1
    assert preview.requires_reconfirmation is False


def test_preview_does_not_place_order(db, customer):
    prepare_cart(db, customer)
    create_preview(db, customer)

    count = db.scalar(select(func.count()).select_from(Order))

    assert count == 0


def test_unique_confirmation_ids(db, customer):
    prepare_cart(db, customer)

    first = create_preview(db, customer)
    second = create_preview(db, customer)

    assert first.confirmation_id != second.confirmation_id


def test_preview_budget_limit(db, customer):
    prepare_cart(db, customer, quantity=2)

    request = PreviewOrderRequest(max_total=Decimal(200))

    with pytest.raises(OrderError) as exc:
        preview_order(
            db,
            customer,
            request,
            now=FIXED_TIME,
        )

    assert exc.value.code == "BUDGET_EXCEEDED"


def test_successful_order(db, customer):
    order = create_order(db, customer)

    assert order.status == "PLACED"
    assert order.total == Decimal(150)
    assert len(order.items) == 1
    assert order.items[0].quantity == 1


def test_cart_cleared_after_order(db, customer):
    create_order(db, customer)

    cart = view_cart(db, customer)

    assert cart.items == []
    assert cart.total == Decimal(0)


def test_confirmation_consumed(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    execute_order(
        db,
        customer,
        preview.confirmation_id,
    )

    confirmation = db.get(
        OrderConfirmation,
        preview.confirmation_id,
    )

    assert confirmation.consumed is True
    assert confirmation.consumed_at is not None


def test_missing_approval_rejected(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            customer,
            preview.confirmation_id,
            confirmed=False,
        )

    assert exc.value.code == "CONFIRMATION_REQUIRED"


def test_fake_confirmation_rejected(db, customer):
    prepare_cart(db, customer)

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            customer,
            "a" * 64,
        )

    assert exc.value.code == "INVALID_CONFIRMATION"


def test_expired_confirmation_rejected(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    expired_time = FIXED_TIME + timedelta(minutes=6)

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            customer,
            preview.confirmation_id,
            now=expired_time,
        )

    assert exc.value.code == "CONFIRMATION_EXPIRED"


def test_confirmation_replay_rejected(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    execute_order(
        db,
        customer,
        preview.confirmation_id,
    )

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            customer,
            preview.confirmation_id,
        )

    assert exc.value.code == "CONFIRMATION_USED"

    count = db.scalar(select(func.count()).select_from(Order))

    assert count == 1


def test_cart_modification_invalidates_preview(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    prepare_cart(db, customer)

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            customer,
            preview.confirmation_id,
        )

    assert exc.value.code == "CART_CHANGED"


def test_price_change_invalidates_preview(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    dish = db.get(Dish, "D001")
    dish.price = Decimal(175)
    db.commit()

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            customer,
            preview.confirmation_id,
        )

    assert exc.value.code == "CHECKOUT_CHANGED"


def test_address_change_invalidates_preview(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    customer.address = "Changed address"
    db.commit()

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            customer,
            preview.confirmation_id,
        )

    assert exc.value.code == "CHECKOUT_CHANGED"


def test_allergen_revalidation(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    dish = db.get(Dish, "D001")
    dish.allergens = ["peanut"]
    db.commit()

    with pytest.raises(OrderError):
        execute_order(
            db,
            customer,
            preview.confirmation_id,
        )

    assert len(view_cart(db, customer).items) == 1

    count = db.scalar(select(func.count()).select_from(Order))

    assert count == 0


def test_high_value_requires_reconfirmation(db, customer):
    prepare_cart(db, customer, quantity=14)
    preview = create_preview(db, customer)

    assert preview.total == Decimal(2100)
    assert preview.requires_reconfirmation is True

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            customer,
            preview.confirmation_id,
        )

    assert exc.value.code == "RECONFIRMATION_REQUIRED"


def test_high_value_order_with_reconfirmation(db, customer):
    prepare_cart(db, customer, quantity=14)
    preview = create_preview(db, customer)

    order = execute_order(
        db,
        customer,
        preview.confirmation_id,
        reconfirmed=True,
    )

    assert order.total == Decimal(2100)
    assert order.status == "PLACED"


def test_cross_user_confirmation_rejected(db, customer):
    prepare_cart(db, customer)
    preview = create_preview(db, customer)

    other = User(
        name="Other User",
        email="other-order@example.com",
        city="Bengaluru",
        diet="veg",
        allergens=[],
        budget=Decimal(500),
    )

    db.add(other)
    db.commit()

    with pytest.raises(OrderError) as exc:
        execute_order(
            db,
            other,
            preview.confirmation_id,
        )

    assert exc.value.code == "INVALID_CONFIRMATION"


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "PLACED"),
        (10, "ACCEPTED"),
        (20, "PREPARING"),
        (60, "OUT_FOR_DELIVERY"),
        (120, "DELIVERED"),
    ],
)
def test_order_status_progression(
    db,
    customer,
    seconds,
    expected,
):
    order = create_order(db, customer)

    result = track_order(
        db,
        customer,
        order.id,
        now=FIXED_TIME + timedelta(seconds=seconds),
    )

    assert result.status == expected


def test_cancel_order(db, customer):
    order = create_order(db, customer)

    result = cancel_order(
        db,
        customer,
        order.id,
        now=FIXED_TIME + timedelta(seconds=5),
    )

    assert result.status == "CANCELLED"
    assert result.cancelled_at is not None


def test_late_cancellation_rejected(db, customer):
    order = create_order(db, customer)

    late_time = FIXED_TIME + timedelta(seconds=30)

    with pytest.raises(OrderError) as exc:
        cancel_order(
            db,
            customer,
            order.id,
            now=late_time,
        )

    assert exc.value.code == "CANCELLATION_NOT_ALLOWED"


def test_cancelled_order_remains_cancelled(db, customer):
    order = create_order(db, customer)

    cancel_order(
        db,
        customer,
        order.id,
        now=FIXED_TIME,
    )

    result = track_order(
        db,
        customer,
        order.id,
        now=FIXED_TIME + timedelta(minutes=5),
    )

    assert result.status == "CANCELLED"


def test_order_history(db, customer):
    create_order(db, customer)

    result = get_order_history(
        db,
        customer,
        now=FIXED_TIME,
    )

    assert result.total_orders == 1
    assert len(result.orders) == 1


def test_order_ownership(db, customer):
    order = create_order(db, customer)

    other = User(
        name="Other Customer",
        email="isolated@example.com",
        city="Bengaluru",
        diet="veg",
        allergens=[],
        budget=Decimal(500),
    )

    db.add(other)
    db.commit()

    with pytest.raises(OrderError) as exc:
        track_order(
            db,
            other,
            order.id,
            now=FIXED_TIME,
        )

    assert exc.value.code == "ORDER_NOT_FOUND"

    with pytest.raises(OrderError) as exc:
        cancel_order(
            db,
            other,
            order.id,
            now=FIXED_TIME,
        )

    assert exc.value.code == "ORDER_NOT_FOUND"

    history = get_order_history(
        db,
        other,
        now=FIXED_TIME,
    )

    assert history.total_orders == 0
