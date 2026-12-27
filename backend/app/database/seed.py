
from sqlalchemy import select, func

from backend.app.database.connection import (
    Base,
    engine,
    SessionLocal,
)
from backend.app.database.dataset_loader import load_dataset
from backend.app.models.catalogue import Restaurant, Dish


def seed_database():
    dataset = load_dataset()

    Base.metadata.create_all(engine)

    with SessionLocal.begin() as db:

        existing_restaurants = set(
            db.scalars(select(Restaurant.id)).all()
        )

        existing_dishes = set(
            db.scalars(select(Dish.id)).all()
        )

        new_restaurants = [
            Restaurant(**record)
            for record in dataset["restaurants"]
            if record["id"] not in existing_restaurants
        ]

        db.add_all(new_restaurants)
        db.flush()

        new_dishes = [
            Dish(**record)
            for record in dataset["dishes"]
            if record["id"] not in existing_dishes
        ]

        db.add_all(new_dishes)
        db.flush()

        restaurant_count = db.scalar(
            select(func.count()).select_from(Restaurant)
        )

        dish_count = db.scalar(
            select(func.count()).select_from(Dish)
        )

    print("DATABASE SEEDING SUCCESSFUL")
    print("Restaurants inserted:", len(new_restaurants))
    print("Dishes inserted:", len(new_dishes))
    print("Total restaurants:", restaurant_count)
    print("Total dishes:", dish_count)


if __name__ == "__main__":
    seed_database()
