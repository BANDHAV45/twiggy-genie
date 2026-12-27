"""Small deterministic normalizers for ambiguous model arguments and provider errors."""

import asyncio
import logging
import re
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

_GENERIC_MEALS = frozenset({
    "lunch", "dinner", "breakfast", "meal", "meals", "food",
    "light lunch", "light dinner", "light meal", "something light",
    "lunch options", "dinner options", "meal options", "food options",
})
_DESSERTS = frozenset({"dessert", "desserts", "dessert options", "something sweet"})
_DIET_WORDS = {
    "jain": frozenset({"jain", "jain food", "jain lunch", "jain dinner",
                       "light jain lunch", "jain meal", "jain dishes", "jain friendly"}),
    "veg": frozenset({"veg", "vegetarian", "vegetarian food", "vegetarian lunch",
                      "vegetarian dinner", "veg food", "veg meal", "veg dinner", "vegetarian dishes"}),
}
_FOOD = re.compile(
    r"\b(?:biryanis?|dosas?|idlis?|vadas?|parathas?|thalis?|noodles?|rice|curry|"
    r"paneer|chicken|mutton|prawn|salad|sandwich|burger|pizza|"
    r"roti|dal|khichdi|pav bhaji|pani puri|lunch|dinner|breakfast|meal|food)\b"
)
_BROWSING = re.compile(
    r"\b(?:show|find|search|browse|check|view|suggest(?:ions?)?|recommend(?:ations?)?|compare|options|menu|list|"
    r"what|which|how|where|whether|maybe|should|don't|do not|never|avoid|without ordering|"
    r"not order|not add|not want|not need|no order|not yet|don't buy|cancel|remove|track|status|history)\b"
)
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
            "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_FOR_N = re.compile(
    r"^(?:[\w][\w\s(),'-]{0,140})\s+for\s+"
    r"(one|two|three|four|five|six|seven|eight|nine|ten|[1-9][0-9]?)"
    r"(?:\s+(?:people|persons|servings|portions))?$"
)


def _key(value: Any) -> str:
    return " ".join(value.casefold().replace("-", " ").split()) if isinstance(value, str) else ""


def meal_order_quantity(message: str) -> int | None:
    """A named food for N people authorizes a reversible cart proposal, not placement."""
    text = " ".join(message.casefold().split()).strip(" .!")
    if _BROWSING.search(text) or not _FOOD.search(text):
        return None
    match = _FOR_N.fullmatch(text)
    if not match:
        return None
    value = match.group(1)
    return int(value) if value.isdecimal() else _NUMBERS[value]


def get_me_browsing(message: str) -> bool:
    text = " ".join(message.casefold().split())
    return bool(re.match(r"^get me\s+", text) and _BROWSING.search(text))


def explicit_get_me_meal(message: str) -> bool:
    """Distinguish a request for a meal from a request to view menus/details."""
    text = " ".join(message.casefold().split())
    return bool(re.match(r"^get me\s+", text) and _FOOD.search(text)
                and not _BROWSING.search(text))


def normalize_catalogue_search(arguments: dict, diet: str | None) -> dict:
    """Translate only generic terms into existing structured filters.

    A dietary label is removed only when the orchestrator is already enforcing
    it. Specific dishes, restaurant names/IDs, numeric filters and restrictions
    are not changed.
    """
    prepared = dict(arguments)
    dietary_words = set(_DIET_WORDS.get(diet, ()))
    if diet == "jain":
        dietary_words.update(_DIET_WORDS["veg"])
    cuisine = _key(prepared.get("cuisine"))
    query = _key(prepared.get("query"))
    if cuisine in dietary_words:
        prepared.pop("cuisine", None)
        cuisine = ""
    if cuisine in _DESSERTS:
        prepared["cuisine"] = "Desserts"
        cuisine = "desserts"
    if query in _DESSERTS and cuisine in {"", "desserts"}:
        prepared["cuisine"] = "Desserts"
        prepared.pop("query", None)
    elif query in _GENERIC_MEALS or query in dietary_words:
        prepared.pop("query", None)
    else:
        excluded = set(prepared.get("additional_allergens") or [])
        if query in {"gluten free", "no gluten"} and "gluten" in excluded:
            prepared.pop("query", None)
        elif query in {"dairy free", "no dairy"} and "dairy" in excluded:
            prepared.pop("query", None)
    return prepared


class ModelExecutionError(RuntimeError):
    """Provider error safe to expose as a stable application error code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def provider_error_code(exc: BaseException) -> str | None:
    """Read status attributes, including a wrapped SDK exception, without logging contents."""
    seen = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        code = str(getattr(current, "code", "") or getattr(current, "status_code", ""))
        status = str(getattr(current, "status", "")).upper()
        if code == "429" or status == "RESOURCE_EXHAUSTED":
            return "MODEL_RATE_LIMITED"
        if code in {"401", "403"} or status in {"UNAUTHENTICATED", "PERMISSION_DENIED"}:
            return "MODEL_AUTH_ERROR"
        if code in {"500", "502", "503", "504"} or status in {"UNAVAILABLE", "INTERNAL"}:
            return "MODEL_UNAVAILABLE"
        current = current.__cause__ or current.__context__
    return None


async def generate_with_backoff(client: Any, on_retry: Callable[[], None], **kwargs: Any) -> Any:
    """Retry only provider generation, never an MCP action or whole conversation turn."""
    delays = (3, 10)
    for attempt in range(len(delays) + 1):
        try:
            return await client.generate(**kwargs)
        except Exception as exc:  # noqa: BLE001 - SDK versions wrap provider exceptions
            code = provider_error_code(exc)
            if code is None:
                raise
            if code not in {"MODEL_RATE_LIMITED", "MODEL_UNAVAILABLE"} or attempt == len(delays):
                raise ModelExecutionError(code) from exc
            delay = delays[attempt]
            logger.warning("Model provider %s; retrying generation in %ss", code, delay)
            await asyncio.sleep(delay)
            on_retry()
    raise RuntimeError("Model retry loop exhausted")
