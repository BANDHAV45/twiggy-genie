
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Numeric,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from decimal import Decimal

from backend.app.database.connection import Base


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(
        String(20), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100), index=True)
    cuisine: Mapped[str] = mapped_column(String(100), index=True)
    description: Mapped[str] = mapped_column(Text)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    rating: Mapped[float] = mapped_column(Float)
    open_hours: Mapped[str] = mapped_column(String(30))
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    price_band: Mapped[int] = mapped_column(Integer)

    dishes: Mapped[list["Dish"]] = relationship(
        back_populates="restaurant"
    )

    __table_args__ = (
        CheckConstraint(
            "rating >= 0 AND rating <= 5",
            name="restaurant_rating_range",
        ),
        CheckConstraint(
            "lat >= -90 AND lat <= 90",
            name="restaurant_lat_range",
        ),
        CheckConstraint(
            "lng >= -180 AND lng <= 180",
            name="restaurant_lng_range",
        ),
    )


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(
        String(20), primary_key=True
    )
    restaurant_id: Mapped[str] = mapped_column(
        ForeignKey("restaurants.id"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), index=True)
    veg_type: Mapped[str] = mapped_column(String(20), index=True)
    jain_friendly: Mapped[bool] = mapped_column(Boolean)
    spice_level: Mapped[int] = mapped_column(Integer)
    allergens: Mapped[list[str]] = mapped_column(JSON)
    price: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), index=True
    )
    prep_minutes: Mapped[int] = mapped_column(Integer)
    rating: Mapped[float] = mapped_column(Float)

    restaurant: Mapped["Restaurant"] = relationship(
        back_populates="dishes"
    )

    __table_args__ = (
        CheckConstraint(
            "veg_type IN ('veg', 'nonveg', 'egg')",
            name="valid_veg_type",
        ),
        CheckConstraint(
            "spice_level >= 0 AND spice_level <= 5",
            name="valid_spice_level",
        ),
        CheckConstraint(
            "price > 0",
            name="positive_dish_price",
        ),
        CheckConstraint(
            "prep_minutes > 0",
            name="positive_prep_time",
        ),
        CheckConstraint(
            "rating >= 0 AND rating <= 5",
            name="dish_rating_range",
        ),
    )
