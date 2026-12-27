from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.guardrails.food_policy import evaluate_food_policy
from backend.app.models.cart import Cart, CartItem
from backend.app.models.catalogue import Dish
from backend.app.models.user import User
from backend.app.recommendation.availability import (
    IST,
    is_restaurant_open,
)
from backend.app.recommendation.delivery import (
    estimate_delivery_minutes,
)
from backend.app.schemas.cart import (
    AddToCartRequest,
    CartItemResponse,
    CartResponse,
    UpdateCartRequest,
)


class CartError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def get_cart(
    db: Session,
    user: User,
    lock: bool = False,
) -> Cart | None:
    statement = select(Cart).where(Cart.user_id == user.id)

    if lock:
        statement = statement.with_for_update()

    return db.scalar(statement)


def get_or_create_cart(
    db: Session,
    user: User,
) -> Cart:
    cart = get_cart(db, user, lock=True)

    if cart is None:
        cart = Cart(
            user_id=user.id,
            version=0,
            additional_allergens=[],
        )

        db.add(cart)
        db.flush()

    return cart


def validate_dish(
    user: User,
    dish: Dish,
    restrictions: list[str],
    now: datetime,
) -> None:
    restaurant = dish.restaurant

    if restaurant.city != user.city:
        raise CartError(
            "CITY_MISMATCH",
            "Dish is not available in your city",
        )

    if not is_restaurant_open(restaurant, now):
        raise CartError(
            "RESTAURANT_CLOSED",
            "Restaurant is currently closed",
        )

    decision = evaluate_food_policy(
        user,
        dish,
        restrictions,
    )

    if not decision.allowed:
        violation = decision.violations[0]

        raise CartError(
            violation.code,
            violation.message,
        )


def find_cart_item(
    cart: Cart,
    dish_id: str,
) -> CartItem | None:
    return next(
        (item for item in cart.items if item.dish_id == dish_id),
        None,
    )


def build_cart_response(
    cart: Cart | None,
    user: User,
    now: datetime | None = None,
) -> CartResponse:
    if cart is None:
        return CartResponse(
            cart_id=None,
            restaurant_id=None,
            restaurant_name=None,
            version=0,
            items=[],
            total_quantity=0,
            total=Decimal(0),
            eta_minutes=None,
            additional_allergens=[],
            warnings=[],
        )

    if now is None:
        now = datetime.now(IST)

    items = []
    warnings = []
    total = Decimal(0)
    total_quantity = 0
    max_prep = 0

    for item in cart.items:
        dish = item.dish
        subtotal = dish.price * item.quantity

        items.append(
            CartItemResponse(
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=item.quantity,
                unit_price=dish.price,
                subtotal=subtotal,
                allergens=list(dish.allergens),
            )
        )

        total += subtotal
        total_quantity += item.quantity
        max_prep = max(max_prep, dish.prep_minutes)

        try:
            validate_dish(
                user,
                dish,
                cart.additional_allergens,
                now,
            )
        except CartError as exc:
            warnings.append(str(exc))

    eta = None

    if cart.restaurant is not None and items:
        eta = estimate_delivery_minutes(
            user.city,
            cart.restaurant.lat,
            cart.restaurant.lng,
            max_prep,
        )

    if total > user.budget:
        warnings.append("Cart total exceeds your default budget")

    if total > Decimal(2000):
        warnings.append("Order requires additional confirmation")

    return CartResponse(
        cart_id=cart.id,
        restaurant_id=cart.restaurant_id,
        restaurant_name=(cart.restaurant.name if cart.restaurant is not None else None),
        version=cart.version,
        items=items,
        total_quantity=total_quantity,
        total=total,
        eta_minutes=eta,
        additional_allergens=list(cart.additional_allergens),
        warnings=list(dict.fromkeys(warnings)),
    )


def view_cart(
    db: Session,
    user: User,
) -> CartResponse:
    return build_cart_response(
        get_cart(db, user),
        user,
    )


def add_to_cart(
    db: Session,
    user: User,
    request: AddToCartRequest,
    now: datetime | None = None,
) -> CartResponse:
    if now is None:
        now = datetime.now(IST)

    try:
        dish = db.get(Dish, request.dish_id)

        if dish is None:
            raise CartError(
                "DISH_NOT_FOUND",
                "Requested dish does not exist",
            )

        cart = get_or_create_cart(db, user)

        restrictions = sorted(
            set(cart.additional_allergens) | set(request.additional_allergens)
        )

        validate_dish(
            user,
            dish,
            restrictions,
            now,
        )

        if cart.restaurant_id not in (
            None,
            dish.restaurant_id,
        ):
            raise CartError(
                "RESTAURANT_CONFLICT",
                "Cart contains items from another restaurant",
            )

        for existing_item in cart.items:
            validate_dish(
                user,
                existing_item.dish,
                restrictions,
                now,
            )

        item = find_cart_item(cart, dish.id)

        if item is None:
            cart.items.append(
                CartItem(
                    dish=dish,
                    quantity=request.quantity,
                )
            )
        else:
            quantity = item.quantity + request.quantity

            if quantity > 99:
                raise CartError(
                    "QUANTITY_LIMIT",
                    "Maximum quantity per dish is 99",
                )

            item.quantity = quantity

        cart.restaurant = dish.restaurant
        cart.additional_allergens = restrictions
        cart.version += 1

        db.flush()
        response = build_cart_response(cart, user, now)
        db.commit()

        return response

    except Exception:
        db.rollback()
        raise


def update_cart_item(
    db: Session,
    user: User,
    dish_id: str,
    request: UpdateCartRequest,
    now: datetime | None = None,
) -> CartResponse:
    if now is None:
        now = datetime.now(IST)

    try:
        cart = get_cart(db, user, lock=True)

        if cart is None:
            raise CartError(
                "CART_NOT_FOUND",
                "Your cart is empty",
            )

        item = find_cart_item(cart, dish_id)

        if item is None:
            raise CartError(
                "ITEM_NOT_FOUND",
                "Dish is not present in your cart",
            )

        if request.quantity == 0:
            cart.items.remove(item)
        else:
            if request.quantity > item.quantity:
                for existing_item in cart.items:
                    validate_dish(
                        user,
                        existing_item.dish,
                        cart.additional_allergens,
                        now,
                    )

            item.quantity = request.quantity

        if not cart.items:
            cart.restaurant = None

        cart.version += 1

        db.flush()
        response = build_cart_response(cart, user, now)
        db.commit()

        return response

    except Exception:
        db.rollback()
        raise


def remove_from_cart(
    db: Session,
    user: User,
    dish_id: str,
) -> CartResponse:
    return update_cart_item(
        db,
        user,
        dish_id,
        UpdateCartRequest(quantity=0),
    )


def clear_cart(
    db: Session,
    user: User,
) -> CartResponse:
    try:
        cart = get_cart(db, user, lock=True)

        if cart is None:
            return build_cart_response(None, user)

        cart.items.clear()
        cart.restaurant = None
        cart.version += 1

        db.flush()
        response = build_cart_response(cart, user)
        db.commit()

        return response

    except Exception:
        db.rollback()
        raise
