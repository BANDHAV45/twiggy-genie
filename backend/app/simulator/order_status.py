from datetime import datetime, timezone

from backend.app.models.order import Order

STATUS_TIMELINE = (
    (0, "PLACED"),
    (10, "ACCEPTED"),
    (20, "PREPARING"),
    (60, "OUT_FOR_DELIVERY"),
    (120, "DELIVERED"),
)

TERMINAL_STATUSES = {
    "DELIVERED",
    "CANCELLED",
}

CANCELLABLE_STATUSES = {
    "PLACED",
    "ACCEPTED",
}

STATUS_RANK = {status: index for index, (_, status) in enumerate(STATUS_TIMELINE)}


def normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def calculate_order_status(
    order: Order,
    now: datetime | None = None,
) -> str:
    if order.status in TERMINAL_STATUSES:
        return order.status

    now = normalize_utc(now or datetime.now(timezone.utc))

    created_at = normalize_utc(order.created_at)

    elapsed_seconds = max(
        0,
        (now - created_at).total_seconds(),
    )

    calculated_status = "PLACED"

    for threshold, status in STATUS_TIMELINE:
        if elapsed_seconds >= threshold:
            calculated_status = status

    if STATUS_RANK[order.status] > STATUS_RANK[calculated_status]:
        return order.status

    return calculated_status


def refresh_order_status(
    order: Order,
    now: datetime | None = None,
) -> str:
    now = normalize_utc(now or datetime.now(timezone.utc))

    new_status = calculate_order_status(
        order,
        now,
    )

    if order.status != new_status:
        order.status = new_status
        order.updated_at = now

    return order.status


def can_cancel_order(
    order: Order,
    now: datetime | None = None,
) -> bool:
    status = calculate_order_status(
        order,
        now,
    )

    return status in CANCELLABLE_STATUSES
