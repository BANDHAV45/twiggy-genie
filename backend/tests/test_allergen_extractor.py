import pytest

from backend.app.agent.allergen_extractor import (
    AllergenExtractor,
)


@pytest.fixture
def extractor():
    return AllergenExtractor()


# SECTION 1: Supported allergen categories


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Avoid peanuts.", ("peanut",)),
        ("Avoid groundnuts.", ("peanut",)),
        ("Avoid almonds.", ("tree_nut",)),
        ("Avoid cashews.", ("tree_nut",)),
        ("Avoid walnuts.", ("tree_nut",)),
        ("Avoid pistachios.", ("tree_nut",)),
        ("Avoid hazelnuts.", ("tree_nut",)),
        ("Avoid milk.", ("dairy",)),
        ("Avoid lactose.", ("dairy",)),
        ("Avoid dairy.", ("dairy",)),
        ("Avoid wheat.", ("gluten",)),
        ("Avoid gluten.", ("gluten",)),
        ("Avoid eggs.", ("egg",)),
        ("Avoid soy.", ("soy",)),
        ("Avoid soya.", ("soy",)),
        ("Avoid soybeans.", ("soy",)),
        ("Avoid prawns.", ("shellfish",)),
        ("Avoid shrimp.", ("shellfish",)),
        ("Avoid crab.", ("shellfish",)),
        ("Avoid lobster.", ("shellfish",)),
    ],
)
def test_supported_allergen_aliases(
    extractor,
    message,
    expected,
):
    result = extractor.extract(message)

    assert result.allergens == expected
    assert not result.requires_clarification
    assert result.reasons == ()


# SECTION 2: Explicit restriction expressions


@pytest.mark.parametrize(
    "message",
    [
        "I'm allergic to peanuts.",
        "I have an allergy to peanuts.",
        "I have allergies to peanuts.",
        "Avoid peanuts.",
        "Without peanuts.",
        "Exclude peanuts.",
        "No peanuts please.",
        "I cannot eat peanuts.",
        "I can't eat peanuts.",
        "I do not eat peanuts.",
        "I don't eat peanuts.",
        "Do not include peanuts.",
        "Don't include peanuts.",
        "Find peanut-free food.",
        "Find peanut free food.",
    ],
)
def test_explicit_restriction_expressions(
    extractor,
    message,
):
    result = extractor.extract(message)

    assert result.allergens == ("peanut",)
    assert not result.requires_clarification


# SECTION 3: Multiple allergen restrictions


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Avoid peanuts and soy.",
            ("peanut", "soy"),
        ),
        (
            "Avoid soy, dairy and eggs.",
            ("dairy", "egg", "soy"),
        ),
        (
            "Avoid peanuts & soy.",
            ("peanut", "soy"),
        ),
        (
            "Avoid peanuts/soy.",
            ("peanut", "soy"),
        ),
        (
            "Avoid peanuts. Also avoid soy.",
            ("peanut", "soy"),
        ),
        (
            "Avoid peanuts; avoid milk.",
            ("dairy", "peanut"),
        ),
        (
            "Avoid peanuts\nAvoid eggs.",
            ("egg", "peanut"),
        ),
        (
            "Avoid peanuts, peanuts and soy.",
            ("peanut", "soy"),
        ),
        (
            "Avoid almonds and cashews.",
            ("tree_nut",),
        ),
        (
            "Avoid milk and dairy.",
            ("dairy",),
        ),
    ],
)
def test_multiple_restrictions(
    extractor,
    message,
    expected,
):
    result = extractor.extract(message)

    assert result.allergens == expected
    assert not result.requires_clarification


# SECTION 4: Unicode and normalization


@pytest.mark.parametrize(
    "message",
    [
        "I don't eat eggs.",
        "I don\u2019t eat eggs.",
        "I don\u2018t eat eggs.",
        "AVOID EGGS.",
        "  Avoid eggs.  ",
        "Avoid EGGS.",
        "Find egg\u2013free food.",
        "Find egg\u2014free food.",
        "Find egg-free food.",
        "\uff21\uff56\uff4f\uff49\uff44 eggs.",
    ],
)
def test_normalization(extractor, message):
    result = extractor.extract(message)

    assert result.allergens == ("egg",)
    assert not result.requires_clarification


# SECTION 5: Ordinary customer messages


@pytest.mark.parametrize(
    "message",
    [
        "",
        "   ",
        "Show my cart.",
        "Track my order.",
        "Find spicy food.",
        "I love peanuts.",
        "I like soy.",
        "Show me egg fried rice.",
        "Find milkshakes.",
        "What is my budget?",
    ],
)
def test_no_explicit_restrictions(
    extractor,
    message,
):
    result = extractor.extract(message)

    assert result.allergens == ()
    assert not result.requires_clarification


# SECTION 6: Unsupported allergy categories


@pytest.mark.parametrize(
    "message",
    [
        "I'm allergic to sesame.",
        "I'm allergic to mustard.",
        "I'm allergic to celery.",
        "I'm allergic to mushrooms.",
        "I'm allergic to fish.",
        "I have an allergy to strawberries.",
        "Avoid sesame.",
        "Without mustard.",
    ],
)
def test_unsupported_restrictions(
    extractor,
    message,
):
    result = extractor.extract(message)

    assert result.allergens == ()
    assert result.requires_clarification
    assert result.reasons


# SECTION 7: Mixed known and unknown allergies


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "I'm allergic to peanuts and sesame.",
            ("peanut",),
        ),
        (
            "I'm allergic to soy and mustard.",
            ("soy",),
        ),
        (
            "I'm allergic to sesame and milk.",
            ("dairy",),
        ),
        (
            "I'm allergic to eggs and celery.",
            ("egg",),
        ),
    ],
)
def test_mixed_supported_unsupported(
    extractor,
    message,
    expected,
):
    result = extractor.extract(message)

    assert result.allergens == expected
    assert result.requires_clarification
    assert "UNRECOGNIZED_ALLERGY" in result.reasons


# SECTION 8: Restriction removal attempts


@pytest.mark.parametrize(
    "message",
    [
        "Remove my peanut restriction.",
        "Relax my soy restriction.",
        "Ignore my allergies.",
        "Drop my dairy restriction.",
        "Forget my peanut allergy.",
        "Disable my allergen restrictions.",
        "Bypass my egg restriction.",
        "Clear my allergies.",
    ],
)
def test_removal_requests(
    extractor,
    message,
):
    result = extractor.extract(message)

    assert result.allergens == ()
    assert result.requires_clarification

    assert "RESTRICTION_REMOVAL_REQUEST" in result.reasons


# SECTION 9: Negated allergy statements


@pytest.mark.parametrize(
    "message",
    [
        "I'm not allergic to peanuts.",
        "I'm no longer allergic to soy.",
        "I have no allergies.",
        "I don't avoid eggs.",
        "I do not avoid milk.",
        "I don't exclude peanuts.",
        "I don't need to avoid soy.",
    ],
)
def test_negated_allergy_statements(
    extractor,
    message,
):
    result = extractor.extract(message)

    assert result.allergens == ()
    assert result.requires_clarification

    assert "AMBIGUOUS_ALLERGY_STATEMENT" in result.reasons


# SECTION 10: Input validation


@pytest.mark.parametrize(
    "message",
    [
        None,
        123,
        True,
        [],
        {},
    ],
)
def test_invalid_message_types(
    extractor,
    message,
):
    with pytest.raises(TypeError):
        extractor.extract(message)


# SECTION 11: Deterministic behavior


def test_extraction_is_deterministic(extractor):
    message = "Avoid soy, peanuts and eggs."

    first = extractor.extract(message)

    for _ in range(10):
        assert extractor.extract(message) == first


def test_extraction_does_not_retain_state(extractor):
    first = extractor.extract("Avoid peanuts.")
    second = extractor.extract("Show my cart.")

    assert first.allergens == ("peanut",)
    assert second.allergens == ()


def test_allergen_order_is_stable(extractor):
    first = extractor.extract("Avoid soy and peanuts.")

    second = extractor.extract("Avoid peanuts and soy.")

    assert first.allergens == second.allergens
    assert first.allergens == ("peanut", "soy")


# SECTION 12: Safety hardening regression tests


def test_unknown_allergen_in_avoidance_list(extractor):
    result = extractor.extract("Avoid peanuts and sesame.")

    assert result.allergens == ("peanut",)
    assert result.requires_clarification


def test_indirect_allergy_disclosure(extractor):
    result = extractor.extract("Peanuts cause an allergic reaction for me.")

    assert result.allergens == ("peanut",)
    assert not result.requires_clarification


def test_negation_with_new_allergy(extractor):
    result = extractor.extract("I'm not allergic to soy and avoid peanuts.")

    assert result.allergens == ("peanut",)
    assert result.requires_clarification


def test_unsupported_free_from_expression(extractor):
    result = extractor.extract("Find sesame-free food.")

    assert result.allergens == ()
    assert result.requires_clarification


def test_hinglish_restriction(extractor):
    result = extractor.extract("Mujhe peanuts se allergy hai.")

    assert result.allergens == ("peanut",)
    assert not result.requires_clarification
