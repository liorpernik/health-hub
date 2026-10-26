from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from db import Base
from enum import StrEnum

class FoodSource(StrEnum):
    MANUAL = "manual"
    OPENFOODFACTS = "openfoodfacts"
    USDA = "usda"

class FoodItem(Base):
    __tablename__ = "food_item"
    __table_args__ = (
        CheckConstraint("kcal_100g >= 0", name="food_item_kcal_100g_non_negative"),
        CheckConstraint("protein_100g >= 0", name="food_item_protein_100g_non_negative"),
        CheckConstraint("carbs_100g >= 0", name="food_item_carbs_100g_non_negative"),
        CheckConstraint("fat_100g >= 0", name="food_item_fat_100g_non_negative"),
        CheckConstraint("serving_g > 0", name="food_item_serving_g_positive"),
        CheckConstraint("btrim(name) != ''", name="food_item_name_non_empty"),
        CheckConstraint(
            "source IN ('manual', 'openfoodfacts', 'usda')",
            name="food_item_source_valid",
        ),
        CheckConstraint(
            "(source = 'manual') = (user_id IS NOT NULL)",
            name="food_item_manual_source_requires_user_id",
        ),
        Index(
            "food_item_barcode_unique_idx",
            "barcode",
            unique=True,
            postgresql_where=text("barcode IS NOT NULL AND barcode <> ''"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    brand: Mapped[str | None] = mapped_column(Text)
    barcode: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    kcal_100g: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    protein_100g: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    carbs_100g: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    fat_100g: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    serving_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))


class AppUser(Base):
    __tablename__ = "app_user"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    kcal_target: Mapped[int | None]
    protein_target: Mapped[int | None]
    carbs_target: Mapped[int | None]
    fat_target: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Meal(Base):
    __tablename__ = "meal"
    __table_args__ = (
        CheckConstraint("btrim(name) != ''", name="meal_name_non_empty"),
        Index("meal_user_id_idx", "user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MealComponent(Base):
    __tablename__ = "meal_component"
    __table_args__ = (
        CheckConstraint(
            "(food_item_id IS NOT NULL AND component_meal_id IS NULL AND amount_g IS NOT NULL AND amount_g > 0 AND servings IS NULL) OR "
            "(component_meal_id IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)",
            name="meal_component_valid_quantity",
        ),
        CheckConstraint("component_meal_id <> meal_id", name="meal_component_no_self_reference"),
        Index("meal_component_meal_id_idx", "meal_id"),
        Index("meal_component_component_meal_id_idx", "component_meal_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    meal_id: Mapped[int] = mapped_column(ForeignKey("meal.id", ondelete="CASCADE"))
    food_item_id: Mapped[int | None] = mapped_column(ForeignKey("food_item.id"))
    component_meal_id: Mapped[int | None] = mapped_column(ForeignKey("meal.id"))
    amount_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    servings: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))


class LogEntry(Base):
    __tablename__ = "log_entry"
    __table_args__ = (
        CheckConstraint(
            "(food_item_id IS NOT NULL AND meal_id IS NULL AND amount_g IS NOT NULL AND amount_g > 0 AND servings IS NULL) OR "
            "(meal_id IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)",
            name="log_entry_valid_quantity",
        ),
        CheckConstraint(
            "slot IN ('breakfast', 'lunch', 'dinner', 'snack')",
            name="log_entry_slot_valid",
        ),
        Index("log_entry_user_day_idx", "user_id", "day"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    slot: Mapped[str] = mapped_column(Text)
    food_item_id: Mapped[int | None] = mapped_column(ForeignKey("food_item.id"))
    meal_id: Mapped[int | None] = mapped_column(ForeignKey("meal.id", ondelete="RESTRICT"))
    amount_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    servings: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
