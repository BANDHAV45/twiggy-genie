import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = PROJECT_ROOT / "data" / "twiggy_genie_v1"

VALID_DIETS = {"veg", "nonveg", "egg"}

VALID_ALLERGENS = {
    "peanut",
    "tree_nut",
    "dairy",
    "gluten",
    "egg",
    "soy",
    "shellfish",
}


def load_json(filename: str) -> list[dict]:
    path = DATA_DIR / filename

    if not path.is_file():
        raise FileNotFoundError(f"Dataset not found: {path}")

    with path.open("r", encoding="utf-8") as file:
        records = json.load(file)

    if not isinstance(records, list) or not records:
        raise ValueError(f"Invalid or empty dataset: {filename}")

    if not all(isinstance(record, dict) for record in records):
        raise ValueError(f"Invalid records in {filename}")

    return records


def validate_unique_ids(records: list[dict], name: str) -> None:
    ids = [record.get("id") for record in records]

    if any(not isinstance(i, str) or not i.strip() for i in ids):
        raise ValueError(f"Missing or invalid ID in {name}")

    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate IDs in {name}")


def validate_restaurant(restaurant: dict) -> None:
    rid = restaurant["id"]

    if not restaurant.get("name") or not restaurant.get("city"):
        raise ValueError(f"Invalid restaurant: {rid}")

    if type(restaurant.get("is_open")) is not bool:
        raise ValueError(f"Invalid availability: {rid}")


def validate_dish_identity(
    dish: dict,
    restaurant_ids: set[str],
) -> None:
    did = dish["id"]

    if dish.get("restaurant_id") not in restaurant_ids:
        raise ValueError(f"Unknown restaurant for {did}")

    if not dish.get("name"):
        raise ValueError(f"Missing dish name: {did}")


def validate_dish_diet(dish: dict) -> None:
    did = dish["id"]

    if dish.get("veg_type") not in VALID_DIETS:
        raise ValueError(f"Invalid diet type: {did}")

    if type(dish.get("jain_friendly")) is not bool:
        raise ValueError(f"Invalid Jain flag: {did}")


def validate_dish_attributes(dish: dict) -> None:
    did = dish["id"]
    price = dish.get("price")
    spice = dish.get("spice_level")
    prep = dish.get("prep_minutes")

    if type(price) not in (int, float) or not 0 < price < float("inf"):
        raise ValueError(f"Invalid price: {did}")

    if type(spice) is not int or not 0 <= spice <= 5:
        raise ValueError(f"Invalid spice level: {did}")

    if type(prep) is not int or prep <= 0:
        raise ValueError(f"Invalid preparation time: {did}")


def validate_dish_allergens(dish: dict) -> None:
    did = dish["id"]
    allergens = dish.get("allergens")

    if not isinstance(allergens, list):
        raise TypeError(f"Invalid allergens: {did}")

    if any(not isinstance(a, str) or a not in VALID_ALLERGENS for a in allergens):
        raise ValueError(f"Unknown allergen: {did}")


def validate_dish(
    dish: dict,
    restaurant_ids: set[str],
) -> None:
    validate_dish_identity(dish, restaurant_ids)
    validate_dish_diet(dish)
    validate_dish_attributes(dish)
    validate_dish_allergens(dish)


def validate_dataset(
    restaurants: list[dict],
    dishes: list[dict],
) -> None:
    validate_unique_ids(restaurants, "restaurants")
    validate_unique_ids(dishes, "dishes")

    restaurant_ids = {r["id"] for r in restaurants}

    for restaurant in restaurants:
        validate_restaurant(restaurant)

    for dish in dishes:
        validate_dish(dish, restaurant_ids)


def load_dataset() -> dict:
    restaurants = load_json("restaurants.json")
    dishes = load_json("dishes.json")
    intents = load_json("intents.json")

    validate_dataset(restaurants, dishes)

    return {
        "restaurants": restaurants,
        "dishes": dishes,
        "intents": intents,
    }


if __name__ == "__main__":
    dataset = load_dataset()

    print("DATASET VALIDATION SUCCESSFUL")
    print("Restaurants:", len(dataset["restaurants"]))
    print("Dishes:", len(dataset["dishes"]))
    print("Evaluation intents:", len(dataset["intents"]))
