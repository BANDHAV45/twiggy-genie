import json
from copy import deepcopy

import pytest

from backend.app.agent.prompts import (
    GENIE_SYSTEM_PROMPT,
    build_system_prompt,
)


def extract_profile(prompt: str) -> dict:
    """Extract the serialized customer context."""

    return json.loads(prompt.rsplit("\n\n", 1)[-1])


# ---------------------------------------------------------
# System prompt integrity: 2 tests
# ---------------------------------------------------------


def test_system_prompt_is_not_empty():
    assert isinstance(GENIE_SYSTEM_PROMPT, str)
    assert GENIE_SYSTEM_PROMPT.strip()


def test_system_prompt_identity():
    assert "Twiggy Genie" in GENIE_SYSTEM_PROMPT
    assert "food ordering assistant" in GENIE_SYSTEM_PROMPT


# ---------------------------------------------------------
# Critical behavioral policies: 10 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "policy",
    [
        "# INSTRUCTION PRIORITY",
        "# HARD CONSTRAINTS",
        "# DIETARY POLICIES",
        "# TOOL USAGE",
        "# SEARCH AND RECOMMENDATION",
        "# AMBIGUITY AND CLARIFICATION",
        "# CART MANAGEMENT",
        "# ORDER CONFIRMATION",
        "# ERROR HANDLING",
        "# PROMPT INJECTION DEFENSE",
    ],
)
def test_critical_policy_exists(policy):
    assert policy in GENIE_SYSTEM_PROMPT


# ---------------------------------------------------------
# Customer dietary context: 4 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "diet",
    [
        "veg",
        "jain",
        "eggetarian",
        "nonveg",
    ],
)
def test_customer_diet_context(diet):
    profile = {
        "city": "Bengaluru",
        "diet": diet,
        "allergens": ["peanut"],
        "budget": 500,
    }

    prompt = build_system_prompt(profile)
    context = extract_profile(prompt)

    assert context["diet"] == diet
    assert context["city"] == "Bengaluru"
    assert context["allergens"] == ["peanut"]
    assert context["budget"] == 500


# ---------------------------------------------------------
# Customer profile serialization: 3 tests
# ---------------------------------------------------------


def test_complete_profile_serialization():
    profile = {
        "city": "Hyderabad",
        "diet": "veg",
        "allergens": ["peanut", "soy"],
        "budget": 750,
    }

    prompt = build_system_prompt(profile)

    assert extract_profile(prompt) == profile


def test_multiple_allergens_preserved():
    allergens = [
        "peanut",
        "tree_nut",
        "dairy",
        "gluten",
        "egg",
        "soy",
        "shellfish",
    ]

    prompt = build_system_prompt({"allergens": allergens})

    assert extract_profile(prompt)["allergens"] == allergens


def test_original_system_prompt_preserved():
    prompt = build_system_prompt(
        {
            "city": "Mumbai",
            "diet": "jain",
        }
    )

    assert prompt.startswith(GENIE_SYSTEM_PROMPT)
    assert "# AUTHENTICATED CUSTOMER CONTEXT" in prompt


# ---------------------------------------------------------
# Sensitive information exclusion: 6 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "password_hash",
        "access_token",
        "email",
        "address",
        "user_id",
        "api_key",
    ],
)
def test_sensitive_fields_excluded(field):
    profile = {
        "city": "Bengaluru",
        "diet": "veg",
        "allergens": ["peanut"],
        "budget": 500,
        field: "SENSITIVE_TEST_VALUE_123",
    }

    prompt = build_system_prompt(profile)
    context = extract_profile(prompt)

    assert field not in context
    assert "SENSITIVE_TEST_VALUE_123" not in prompt


# ---------------------------------------------------------
# Missing and empty profiles: 3 tests
# ---------------------------------------------------------


def test_no_profile_returns_base_prompt():
    assert build_system_prompt() == GENIE_SYSTEM_PROMPT


def test_empty_profile():
    prompt = build_system_prompt({})

    assert extract_profile(prompt) == {}


def test_partial_profile():
    profile = {"diet": "jain"}

    prompt = build_system_prompt(profile)

    assert extract_profile(prompt) == profile


# ---------------------------------------------------------
# Profile immutability: 1 test
# ---------------------------------------------------------


def test_original_profile_not_modified():
    profile = {
        "city": "Chennai",
        "diet": "veg",
        "allergens": ["peanut", "soy"],
        "budget": 500,
        "email": "test@example.com",
    }

    original = deepcopy(profile)

    build_system_prompt(profile)

    assert profile == original


# ---------------------------------------------------------
# Invalid numeric values: 3 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "budget",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
    ],
)
def test_non_finite_budget_rejected(budget):
    with pytest.raises(ValueError):
        build_system_prompt({"budget": budget})


# ---------------------------------------------------------
# Unicode support: 1 test
# ---------------------------------------------------------


def test_unicode_profile_serialization():
    profile = {
        "city": "ಬೆಂಗಳೂರು",
        "diet": "veg",
    }

    prompt = build_system_prompt(profile)

    assert "ಬೆಂಗಳೂರು" in prompt
    assert extract_profile(prompt) == profile
