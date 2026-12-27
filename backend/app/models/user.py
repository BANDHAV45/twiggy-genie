from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database.connection import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )

    name: Mapped[str] = mapped_column(String(100))

    email: Mapped[str] = mapped_column(
        String(254),
        unique=True,
        index=True,
    )

    password_hash: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    city: Mapped[str] = mapped_column(String(100))

    address: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    diet: Mapped[str] = mapped_column(
        String(20),
        default="nonveg",
    )

    allergens: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
    )

    budget: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("500.00"),
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
    )

    is_eval_user: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        CheckConstraint(
            "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')",
            name="valid_user_diet",
        ),
        CheckConstraint(
            "budget > 0",
            name="positive_user_budget",
        ),
    )
