from datetime import datetime, time
from zoneinfo import ZoneInfo

from backend.app.models.catalogue import Restaurant

IST = ZoneInfo("Asia/Kolkata")


def is_restaurant_open(
    restaurant: Restaurant,
    now: datetime | None = None,
) -> bool:
    if restaurant.is_open is not True:
        return False

    if not isinstance(restaurant.open_hours, str):
        return False

    try:
        opening, closing = restaurant.open_hours.split("-")

        opening_time = time.fromisoformat(opening.strip())
        closing_time = time.fromisoformat(closing.strip())

    except ValueError:
        return False

    if now is None:
        now = datetime.now(IST)

    elif now.tzinfo is None:
        raise ValueError("Current datetime must be timezone-aware")

    current_time = now.astimezone(IST).time()

    if opening_time == closing_time:
        return False

    if opening_time < closing_time:
        return opening_time <= current_time < closing_time

    return current_time >= opening_time or current_time < closing_time
