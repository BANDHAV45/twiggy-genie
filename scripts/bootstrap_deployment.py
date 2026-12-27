"""Initialize every commerce table and idempotently seed the provided catalogue."""
from importlib import import_module

from backend.app.database.connection import Base, engine
from backend.app.database.seed import seed_database


def main() -> None:
    for module in ("catalogue", "user", "cart", "order"):
        import_module(f"backend.app.models.{module}")
    Base.metadata.create_all(engine)
    seed_database()


if __name__ == "__main__":
    main()
