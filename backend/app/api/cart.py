from fastapi import APIRouter, HTTPException

from backend.app.auth.dependencies import (
    CurrentUser,
    DatabaseSession,
)
from backend.app.schemas.cart import (
    AddToCartRequest,
    CartResponse,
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

router = APIRouter(
    prefix="/api/cart",
    tags=["Cart"],
)


def handle_cart_error(exc: CartError) -> HTTPException:
    status_codes = {
        "DISH_NOT_FOUND": 404,
        "CART_NOT_FOUND": 404,
        "ITEM_NOT_FOUND": 404,
        "CITY_MISMATCH": 403,
        "RESTAURANT_CLOSED": 409,
        "RESTAURANT_CONFLICT": 409,
        "QUANTITY_LIMIT": 422,
        "DIET_VIOLATION": 422,
        "JAIN_VIOLATION": 422,
        "ALLERGEN_VIOLATION": 422,
    }

    return HTTPException(
        status_code=status_codes.get(exc.code, 422),
        detail={
            "code": exc.code,
            "message": str(exc),
        },
    )


@router.get("", response_model=CartResponse)
def get_cart_endpoint(
    db: DatabaseSession,
    user: CurrentUser,
):
    return view_cart(db, user)


@router.post("/items", response_model=CartResponse)
def add_item_endpoint(
    request: AddToCartRequest,
    db: DatabaseSession,
    user: CurrentUser,
):
    try:
        return add_to_cart(db, user, request)
    except CartError as exc:
        raise handle_cart_error(exc) from exc


@router.patch(
    "/items/{dish_id}",
    response_model=CartResponse,
)
def update_item_endpoint(
    dish_id: str,
    request: UpdateCartRequest,
    db: DatabaseSession,
    user: CurrentUser,
):
    try:
        return update_cart_item(db, user, dish_id, request)
    except CartError as exc:
        raise handle_cart_error(exc) from exc


@router.delete(
    "/items/{dish_id}",
    response_model=CartResponse,
)
def remove_item_endpoint(
    dish_id: str,
    db: DatabaseSession,
    user: CurrentUser,
):
    try:
        return remove_from_cart(db, user, dish_id)
    except CartError as exc:
        raise handle_cart_error(exc) from exc


@router.delete("", response_model=CartResponse)
def clear_cart_endpoint(
    db: DatabaseSession,
    user: CurrentUser,
):
    try:
        return clear_cart(db, user)
    except CartError as exc:
        raise handle_cart_error(exc) from exc
