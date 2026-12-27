from fastapi import APIRouter, HTTPException, status

from backend.app.auth.dependencies import (
    CurrentUser,
    DatabaseSession,
)
from backend.app.schemas.order import (
    OrderHistoryResponse,
    OrderResponse,
    PlaceOrderRequest,
    PreviewOrderRequest,
    PreviewOrderResponse,
)
from backend.app.services.order_service import (
    OrderError,
    cancel_order,
    get_order_history,
    place_order,
    preview_order,
    track_order,
)

router = APIRouter(
    prefix="/api/orders",
    tags=["Orders"],
)


def handle_order_error(exc: OrderError) -> HTTPException:
    status_codes = {
        "ORDER_NOT_FOUND": 404,
        "INVALID_CONFIRMATION": 404,
        "EMPTY_CART": 409,
        "INVALID_CART": 409,
        "CART_CHANGED": 409,
        "CHECKOUT_CHANGED": 409,
        "PRICE_CHANGED": 409,
        "CONFIRMATION_USED": 409,
        "CONFIRMATION_EXPIRED": 410,
        "CONFIRMATION_UNAVAILABLE": 409,
        "CONFIRMATION_REQUIRED": 422,
        "RECONFIRMATION_REQUIRED": 422,
        "BUDGET_EXCEEDED": 422,
        "RESTAURANT_CLOSED": 409,
        "RESTAURANT_CONFLICT": 409,
        "CANCELLATION_NOT_ALLOWED": 409,
        "CITY_MISMATCH": 403,
        "DIET_VIOLATION": 422,
        "JAIN_VIOLATION": 422,
        "ALLERGEN_VIOLATION": 422,
        "INVALID_TOTAL": 422,
        "INVALID_ETA": 422,
    }

    return HTTPException(
        status_code=status_codes.get(exc.code, 422),
        detail={
            "code": exc.code,
            "message": str(exc),
        },
    )


@router.post(
    "/preview",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "City mismatch"},
        409: {"description": "Cart or restaurant unavailable"},
        422: {"description": "Checkout validation failed"},
    },
)
def preview_checkout(
    request: PreviewOrderRequest,
    db: DatabaseSession,
    user: CurrentUser,
) -> PreviewOrderResponse:
    try:
        return preview_order(db, user, request)

    except OrderError as exc:
        raise handle_order_error(exc) from exc


@router.post(
    "/place",
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "City mismatch"},
        404: {"description": "Invalid confirmation"},
        409: {"description": "Checkout conflict"},
        410: {"description": "Confirmation expired"},
        422: {"description": "Order validation failed"},
    },
)
def execute_checkout(
    request: PlaceOrderRequest,
    db: DatabaseSession,
    user: CurrentUser,
) -> OrderResponse:
    try:
        return place_order(db, user, request)

    except OrderError as exc:
        raise handle_order_error(exc) from exc


@router.get(
    "",
    responses={
        401: {"description": "Authentication required"},
    },
)
def list_orders(
    db: DatabaseSession,
    user: CurrentUser,
) -> OrderHistoryResponse:
    try:
        return get_order_history(db, user)

    except OrderError as exc:
        raise handle_order_error(exc) from exc


@router.get(
    "/{order_id}",
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Order not found"},
    },
)
def retrieve_order(
    order_id: str,
    db: DatabaseSession,
    user: CurrentUser,
) -> OrderResponse:
    try:
        return track_order(db, user, order_id)

    except OrderError as exc:
        raise handle_order_error(exc) from exc


@router.post(
    "/{order_id}/cancel",
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Order not found"},
        409: {"description": "Cancellation not allowed"},
    },
)
def cancel_customer_order(
    order_id: str,
    db: DatabaseSession,
    user: CurrentUser,
) -> OrderResponse:
    try:
        return cancel_order(db, user, order_id)

    except OrderError as exc:
        raise handle_order_error(exc) from exc
