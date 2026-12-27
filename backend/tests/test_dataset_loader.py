from copy import deepcopy

import pytest

from backend.app.database.dataset_loader import (
    load_json,
    load_dataset,
    validate_dataset,
)


@pytest.fixture(scope="module")
def dataset():
    return load_dataset()


@pytest.fixture
def records(dataset):
    return (
        deepcopy(dataset["restaurants"]),
        deepcopy(dataset["dishes"]),
    )


def test_restaurant_count(dataset):
    assert len(dataset["restaurants"]) == 120


def test_dish_count(dataset):
    assert len(dataset["dishes"]) == 3000


def test_intent_count(dataset):
    assert len(dataset["intents"]) == 40


def test_valid_dataset(records):
    restaurants, dishes = records
    validate_dataset(restaurants, dishes)


def test_missing_file():
    with pytest.raises(FileNotFoundError):
        load_json("nonexistent.json")


def test_unique_restaurant_ids(dataset):
    ids = [r["id"] for r in dataset["restaurants"]]
    assert len(ids) == len(set(ids))


def test_unique_dish_ids(dataset):
    ids = [d["id"] for d in dataset["dishes"]]
    assert len(ids) == len(set(ids))


def test_duplicate_restaurant(records):
    restaurants, dishes = records
    restaurants.append(deepcopy(restaurants[0]))

    with pytest.raises(ValueError, match="Duplicate IDs"):
        validate_dataset(restaurants, dishes)


def test_duplicate_dish(records):
    restaurants, dishes = records
    dishes.append(deepcopy(dishes[0]))

    with pytest.raises(ValueError, match="Duplicate IDs"):
        validate_dataset(restaurants, dishes)


def test_invalid_restaurant_reference(records):
    restaurants, dishes = records
    dishes[0]["restaurant_id"] = "INVALID"

    with pytest.raises(ValueError, match="Unknown restaurant"):
        validate_dataset(restaurants, dishes)


@pytest.mark.parametrize("price", [-100, 0, None, True])
def test_invalid_price(records, price):
    restaurants, dishes = records
    dishes[0]["price"] = price

    with pytest.raises(ValueError, match="Invalid price"):
        validate_dataset(restaurants, dishes)


@pytest.mark.parametrize("spice", [-1, 6, 2.5, True])
def test_invalid_spice(records, spice):
    restaurants, dishes = records
    dishes[0]["spice_level"] = spice

    with pytest.raises(ValueError, match="Invalid spice level"):
        validate_dataset(restaurants, dishes)


def test_zero_spice_allowed(records):
    restaurants, dishes = records
    dishes[0]["spice_level"] = 0
    validate_dataset(restaurants, dishes)


def test_invalid_diet(records):
    restaurants, dishes = records
    dishes[0]["veg_type"] = "unknown"

    with pytest.raises(ValueError, match="Invalid diet type"):
        validate_dataset(restaurants, dishes)


def test_invalid_jain_flag(records):
    restaurants, dishes = records
    dishes[0]["jain_friendly"] = "yes"

    with pytest.raises(ValueError, match="Invalid Jain flag"):
        validate_dataset(restaurants, dishes)


def test_unknown_allergen(records):
    restaurants, dishes = records
    dishes[0]["allergens"] = ["unknown_allergen"]

    with pytest.raises(ValueError, match="Unknown allergen"):
        validate_dataset(restaurants, dishes)


def test_invalid_allergen_format(records):
    restaurants, dishes = records
    dishes[0]["allergens"] = "peanut"

    with pytest.raises(TypeError, match="Invalid allergens"):
        validate_dataset(restaurants, dishes)


def test_invalid_preparation_time(records):
    restaurants, dishes = records
    dishes[0]["prep_minutes"] = -10

    with pytest.raises(ValueError, match="Invalid preparation time"):
        validate_dataset(restaurants, dishes)


def test_invalid_availability(records):
    restaurants, dishes = records
    restaurants[0]["is_open"] = "yes"

    with pytest.raises(ValueError, match="Invalid availability"):
        validate_dataset(restaurants, dishes)

