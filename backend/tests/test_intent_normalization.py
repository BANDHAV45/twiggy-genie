import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from backend.app.agent.intent_normalization import (
    ModelExecutionError, explicit_get_me_meal, generate_with_backoff,
    meal_order_quantity, normalize_catalogue_search, provider_error_code,
)


@pytest.mark.parametrize("args,diet,expected", [
    ({"cuisine": "Jain", "query": "lunch"}, "jain", {}),
    ({"cuisine": "Jain"}, "jain", {}),
    ({"query": "Jain food", "cuisine": "Jain"}, "jain", {}),
    ({"query": "Jain"}, None, {"query": "Jain"}),
    ({"query": "dessert"}, "veg", {"cuisine": "Desserts"}),
    ({"cuisine": "dessert", "query": "desserts"}, "veg", {"cuisine": "Desserts"}),
    ({"query": "dinner"}, "veg", {}),
    ({"query": "vegetarian dinner"}, "veg", {}),
    ({"query": "chicken biryani"}, None, {"query": "chicken biryani"}),
    ({"query": "Jain paneer", "cuisine": "North Indian"}, "jain",
     {"query": "Jain paneer", "cuisine": "North Indian"}),
    ({"query": "dessert", "cuisine": "Chinese"}, "veg", {"query": "dessert", "cuisine": "Chinese"}),
    ({"query": "gluten-free", "additional_allergens": ["gluten"]}, "jain",
     {"additional_allergens": ["gluten"]}),
    ({"query": "gluten-free", "additional_allergens": []}, "veg",
     {"query": "gluten-free", "additional_allergens": []}),
])
def test_catalogue_normalization(args, diet, expected):
    original = dict(args)
    assert normalize_catalogue_search(args, diet) == expected
    assert args == original


def test_all_other_constraints_preserved():
    args = {"query": "dessert", "restaurant_id": "R1", "max_price": "150",
            "min_spice": 0, "max_eta_minutes": 25, "additional_allergens": ["tree_nut"]}
    result = normalize_catalogue_search(args, "veg")
    assert result == {k: v for k, v in args.items() if k != "query"} | {"cuisine": "Desserts"}


@pytest.mark.parametrize("text,n", [
    ("chicken biryani for two", 2),
    ("masala dosa for 3 people", 3),
    ("order paneer curry for five", 5),
    ("make it two", None),
    ("find biryani for two", None),
    ("just search chicken biryani for two", None),
    ("don't order dosa for two", None),
    ("book a table for two", None),
    ("what is the price of dosa for two", None),
])
def test_implicit_meal_order(text, n):
    assert meal_order_quantity(text) == n


@pytest.mark.parametrize("text,expected", [
    ("get me a light jain lunch", True),
    ("get me a pizza", True),
    ("get me the menu for dosa", False),
    ("get me recommendations for biryani", False),
    ("show my cart", False),
])
def test_get_me_meal(text, expected):
    assert explicit_get_me_meal(text) is expected


class Provider429(Exception):
    code = 429


def test_rate_limit_classification_and_retry(monkeypatch):
    client = Mock()
    client.generate = AsyncMock(side_effect=[Provider429(), "ok"])
    retry = Mock()
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    assert asyncio.run(generate_with_backoff(client, retry, contents="hi")) == "ok"
    assert client.generate.await_count == 2
    retry.assert_called_once_with()
    assert provider_error_code(Provider429()) == "MODEL_RATE_LIMITED"


def test_rate_limit_exhaustion(monkeypatch):
    client = Mock()
    client.generate = AsyncMock(side_effect=Provider429())
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    with pytest.raises(ModelExecutionError, match="MODEL_RATE_LIMITED"):
        asyncio.run(generate_with_backoff(client, lambda: None))
    assert client.generate.await_count == 3


def test_other_errors_not_retried():
    client = Mock()
    client.generate = AsyncMock(side_effect=ValueError("invalid"))
    with pytest.raises(ValueError):
        asyncio.run(generate_with_backoff(client, lambda: None))
    assert client.generate.await_count == 1
