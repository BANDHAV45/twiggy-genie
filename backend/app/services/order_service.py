import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.models.cart import Cart
from backend.app.models.order import (
    Order,
    OrderConfirmation,
    OrderItem,
)
from backend.app.models.user import User
from backend.app.schemas.cart import CartResponse
from backend.app.schemas.order import (
    OrderHistoryResponse,
    OrderResponse,
    PlaceOrderRequest,
    PreviewOrderRequest,
    PreviewOrderResponse,
)
from backend.app.services.cart_service import (
    CartError,
    build_cart_response,
    get_cart,
    validate_dish,
)
from backend.app.simulator.order_status import (
    can_cancel_order,
    refresh_order_status,
)


class OrderError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def effective_allergens(
    user: User,
    cart: Cart,
) -> list[str]:
    return sorted(set(user.allergens) | set(cart.additional_allergens))


def create_snapshot_hash(
    user: User,
    cart: Cart,
    response: CartResponse,
) -> str:
    items = [
        {
            "dish_id": item.dish.id,
            "dish_name": item.dish.name,
            "quantity": item.quantity,
            "unit_price": str(item.dish.price),
            "veg_type": item.dish.veg_type,
            "jain_friendly": item.dish.jain_friendly,
            "allergens": sorted(item.dish.allergens),
        }
        for item in cart.items
    ]

    items.sort(key=lambda item: item["dish_id"])

    snapshot = {
        "user_id": user.id,
        "cart_id": cart.id,
        "cart_version": cart.version,
        "restaurant_id": cart.restaurant_id,
        "city": user.city,
        "address": user.address,
        "diet": user.diet,
        "allergens": effective_allergens(user, cart),
        "total": str(response.total),
        "eta_minutes": response.eta_minutes,
        "items": items,
    }

    serialized = json.dumps(
        snapshot,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def validate_checkout(
    user: User,
    cart: Cart | None,
    now: datetime,
) -> CartResponse:
    if cart is None or not cart.items:
        raise OrderError(
            "EMPTY_CART",
            "Your cart is empty",
        )

    if cart.restaurant_id is None:
        raise OrderError(
            "INVALID_CART",
            "Cart restaurant is missing",
        )

    for item in cart.items:
        if item.dish.restaurant_id != cart.restaurant_id:
            raise OrderError(
                "RESTAURANT_CONFLICT",
                "Cart contains multiple restaurants",
            )

        try:
            validate_dish(
                user,
                item.dish,
                cart.additional_allergens,
                now,
            )

        except CartError as exc:
            raise OrderError(
                exc.code,
                str(exc),
            ) from exc

    response = build_cart_response(
        cart,
        user,
        now,
    )

    if response.total <= 0:
        raise OrderError(
            "INVALID_TOTAL",
            "Order total must be positive",
        )

    if response.eta_minutes is None:
        raise OrderError(
            "INVALID_ETA",
            "Unable to calculate delivery estimate",
        )

    return response


def preview_order(
    db: Session,
    user: User,
    request: PreviewOrderRequest,
    now: datetime | None = None,
) -> PreviewOrderResponse:
    now = normalize_utc(now or utc_now())

    try:
        cart = get_cart(
            db,
            user,
            lock=True,
        )

        response = validate_checkout(
            user,
            cart,
            now,
        )

        if request.max_total is not None and response.total > request.max_total:
            raise OrderError(
                "BUDGET_EXCEEDED",
                "Order exceeds the requested spending limit",
            )

        requires_reconfirmation = response.total > settings.ORDER_RECONFIRM_THRESHOLD

        confirmation = OrderConfirmation(
            id=secrets.token_hex(32),
            user_id=user.id,
            cart_id=cart.id,
            cart_version=cart.version,
            total=response.total,
            snapshot_hash=create_snapshot_hash(
                user,
                cart,
                response,
            ),
            requires_reconfirmation=requires_reconfirmation,
            consumed=False,
            created_at=now,
            expires_at=now + timedelta(seconds=settings.CONFIRMATION_EXPIRE_SECONDS),
        )

        db.add(confirmation)
        db.flush()

        message = "Order preview ready. Explicit confirmation required."

        if requires_reconfirmation:
            message = "High-value order. Two explicit approvals required."

        result = PreviewOrderResponse(
            confirmation_id=confirmation.id,
            cart_id=cart.id,
            cart_version=cart.version,
            restaurant_id=cart.restaurant_id,
            restaurant_name=response.restaurant_name,
            items=response.items,
            total_quantity=response.total_quantity,
            total=response.total,
            eta_minutes=response.eta_minutes,
            delivery_city=user.city,
            delivery_address=user.address,
            diet=user.diet,
            allergens=effective_allergens(
                user,
                cart,
            ),
            requires_reconfirmation=requires_reconfirmation,
            expires_at=confirmation.expires_at,
            message=message,
        )

        db.commit()

        return result

    except Exception:
        db.rollback()
        raise


def validate_confirmation(
    confirmation: OrderConfirmation | None,
    user: User,
    request: PlaceOrderRequest,
    now: datetime,
) -> None:
    if confirmation is None or confirmation.user_id != user.id:
        raise OrderError(
            "INVALID_CONFIRMATION",
            "Invalid order confirmation",
        )

    if confirmation.consumed:
        raise OrderError(
            "CONFIRMATION_USED",
            "Confirmation has already been used",
        )

    if normalize_utc(confirmation.expires_at) <= now:
        raise OrderError(
            "CONFIRMATION_EXPIRED",
            "Confirmation expired. Preview your order again",
        )

    if not request.confirmed:
        raise OrderError(
            "CONFIRMATION_REQUIRED",
            "Explicit customer confirmation is required",
        )

    if confirmation.requires_reconfirmation and not request.reconfirmed:
        raise OrderError(
            "RECONFIRMATION_REQUIRED",
            "Orders above the spending threshold require additional confirmation",
        )


def place_order(
    db: Session,
    user: User,
    request: PlaceOrderRequest,
    now: datetime | None = None,
) -> OrderResponse:
    now = normalize_utc(now or utc_now())

    try:
        cart = get_cart(
            db,
            user,
            lock=True,
        )

        confirmation = db.get(
            OrderConfirmation,
            request.confirmation_id,
        )

        validate_confirmation(
            confirmation,
            user,
            request,
            now,
        )

        if (
            cart is None
            or cart.id != confirmation.cart_id
            or cart.version != confirmation.cart_version
        ):
            raise OrderError(
                "CART_CHANGED",
                "Your cart has changed. Preview your order again",
            )

        response = validate_checkout(
            user,
            cart,
            now,
        )

        current_hash = create_snapshot_hash(
            user,
            cart,
            response,
        )

        if not secrets.compare_digest(
            current_hash,
            confirmation.snapshot_hash,
        ):
            raise OrderError(
                "CHECKOUT_CHANGED",
                "Checkout details have changed. Preview your order again",
            )

        if response.total != confirmation.total:
            raise OrderError(
                "PRICE_CHANGED",
                "Order price has changed",
            )

        if (
            response.total > settings.ORDER_RECONFIRM_THRESHOLD
            and not request.reconfirmed
        ):
            raise OrderError(
                "RECONFIRMATION_REQUIRED",
                "Additional confirmation is required",
            )

        # Atomic confirmation consumption.
        # Disable Python-side ORM synchronization
        # to prevent SQLite datetime comparison errors.
        consumed = db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.id == confirmation.id,
                OrderConfirmation.user_id == user.id,
                OrderConfirmation.consumed.is_(False),
                OrderConfirmation.expires_at > now,
            )
            .values(
                consumed=True,
                consumed_at=now,
            )
            .execution_options(
                synchronize_session=False,
            )
        )

        if consumed.rowcount != 1:
            raise OrderError(
                "CONFIRMATION_UNAVAILABLE",
                "Confirmation is expired or already used",
            )

        # Reload the updated confirmation from the database.
        db.refresh(confirmation)

        order = Order(
            user_id=user.id,
            restaurant_id=cart.restaurant_id,
            confirmation_id=confirmation.id,
            status="PLACED",
            total=response.total,
            eta_minutes=response.eta_minutes,
            delivery_city=user.city,
            delivery_address=user.address,
            diet_snapshot=user.diet,
            allergen_snapshot=effective_allergens(
                user,
                cart,
            ),
            created_at=now,
            updated_at=now,
        )

        for item in cart.items:
            dish = item.dish

            order.items.append(
                OrderItem(
                    dish_id=dish.id,
                    dish_name=dish.name,
                    quantity=item.quantity,
                    unit_price=dish.price,
                    subtotal=dish.price * item.quantity,
                    allergens=list(dish.allergens),
                    veg_type=dish.veg_type,
                    jain_friendly=dish.jain_friendly,
                )
            )

        db.add(order)

        cart.items.clear()
        cart.restaurant = None
        cart.version += 1

        db.flush()

        result = OrderResponse.model_validate(order)

        db.commit()

        return result

    except Exception:
        db.rollback()
        raise


def get_owned_order(
    db: Session,
    user: User,
    order_id: str,
    lock: bool = False,
) -> Order:
    statement = select(Order).where(
        Order.id == order_id,
        Order.user_id == user.id,
    )

    if lock:
        statement = statement.with_for_update()

    order = db.scalar(statement)

    if order is None:
        raise OrderError(
            "ORDER_NOT_FOUND",
            "Order not found",
        )

    return order


def track_order(
    db: Session,
    user: User,
    order_id: str,
    now: datetime | None = None,
) -> OrderResponse:
    now = normalize_utc(now or utc_now())

    try:
        order = get_owned_order(
            db,
            user,
            order_id,
            lock=True,
        )

        refresh_order_status(
            order,
            now,
        )

        db.flush()

        result = OrderResponse.model_validate(order)

        db.commit()

        return result

    except Exception:
        db.rollback()
        raise


def cancel_order(
    db: Session,
    user: User,
    order_id: str,
    now: datetime | None = None,
) -> OrderResponse:
    now = normalize_utc(now or utc_now())

    try:
        order = get_owned_order(
            db,
            user,
            order_id,
            lock=True,
        )

        if order.status == "CANCELLED":
            result = OrderResponse.model_validate(order)

            db.commit()

            return result

        refresh_order_status(
            order,
            now,
        )

        if not can_cancel_order(order, now):
            raise OrderError(
                "CANCELLATION_NOT_ALLOWED",
                f"Cannot cancel an order with status {order.status}",
            )

        order.status = "CANCELLED"
        order.cancelled_at = now
        order.updated_at = now

        db.flush()

        result = OrderResponse.model_validate(order)

        db.commit()

        return result

    except Exception:
        db.rollback()
        raise


def get_order_history(
    db: Session,
    user: User,
    now: datetime | None = None,
) -> OrderHistoryResponse:
    now = normalize_utc(now or utc_now())

    try:
        statement = (
            select(Order)
            .where(Order.user_id == user.id)
            .order_by(
                Order.created_at.desc(),
                Order.id,
            )
            .with_for_update()
        )

        orders = db.scalars(statement).all()

        for order in orders:
            refresh_order_status(
                order,
                now,
            )

        db.flush()

        result = OrderHistoryResponse(
            orders=[OrderResponse.model_validate(order) for order in orders],
            total_orders=len(orders),
        )

        db.commit()

        return result

    except Exception:
        db.rollback()
        raise
