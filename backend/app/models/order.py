from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database.connection import Base
from backend.app.models.cart import Cart
from backend.app.models.catalogue import Restaurant
from backend.app.models.user import User


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"),
        index=True,
    )

    cart_id: Mapped[str] = mapped_column(
        ForeignKey("carts.id"),
        index=True,
    )

    cart_version: Mapped[int] = mapped_column(Integer)

    total: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
    )

    snapshot_hash: Mapped[str] = mapped_column(
        String(64),
    )

    requires_reconfirmation: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
    )

    consumed: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
    )

    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    user: Mapped[User] = relationship()
    cart: Mapped[Cart] = relationship()

    __table_args__ = (
        CheckConstraint(
            "total > 0",
            name="positive_confirmation_total",
        ),
        CheckConstraint(
            "cart_version >= 0",
            name="valid_confirmation_version",
        ),
    )


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"),
        index=True,
    )

    restaurant_id: Mapped[str] = mapped_column(
        ForeignKey("restaurants.id"),
        index=True,
    )

    confirmation_id: Mapped[str] = mapped_column(
        ForeignKey("order_confirmations.id"),
        unique=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="PLACED",
        index=True,
    )

    total: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
    )

    eta_minutes: Mapped[int] = mapped_column(Integer)

    delivery_city: Mapped[str] = mapped_column(
        String(100),
    )

    delivery_address: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    diet_snapshot: Mapped[str] = mapped_column(
        String(20),
    )

    allergen_snapshot: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    user: Mapped[User] = relationship()
    restaurant: Mapped[Restaurant] = relationship()

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "total > 0",
            name="positive_order_total",
        ),
        CheckConstraint(
            "eta_minutes > 0",
            name="positive_order_eta",
        ),
        CheckConstraint(
            "status IN ("
            "'PLACED', 'ACCEPTED', 'PREPARING', "
            "'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED'"
            ")",
            name="valid_order_status",
        ),
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )

    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        index=True,
    )

    dish_id: Mapped[str] = mapped_column(
        ForeignKey("dishes.id"),
    )

    dish_name: Mapped[str] = mapped_column(
        String(200),
    )

    quantity: Mapped[int] = mapped_column(Integer)

    unit_price: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
    )

    subtotal: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
    )

    allergens: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
    )

    veg_type: Mapped[str] = mapped_column(
        String(20),
    )

    jain_friendly: Mapped[bool] = mapped_column(Boolean)

    order: Mapped[Order] = relationship(
        back_populates="items",
    )

    __table_args__ = (
        CheckConstraint(
            "quantity > 0 AND quantity <= 99",
            name="valid_order_item_quantity",
        ),
        CheckConstraint(
            "unit_price > 0",
            name="positive_order_item_price",
        ),
        CheckConstraint(
            "subtotal = unit_price * quantity",
            name="valid_order_item_subtotal",
        ),
    )
