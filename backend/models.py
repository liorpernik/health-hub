from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db import Base


class FoodSource(StrEnum):
    MANUAL = "manual"
    OPENFOODFACTS = "openfoodfacts"
    USDA = "usda"
    TZAMERET = "tzameret"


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
            "source IN ('manual', 'openfoodfacts', 'usda', 'tzameret')",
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
            postgresql_where=text("user_id IS NULL AND barcode IS NOT NULL AND barcode <> ''"),
        ),
        UniqueConstraint("source", "source_id", name="food_item_source_source_id_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    brand: Mapped[str | None] = mapped_column(Text)
    barcode: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    source_id: Mapped[str | None] = mapped_column(Text)
    kcal_100g: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    protein_100g: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    carbs_100g: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    fat_100g: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    serving_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))


class AppUser(Base):
    __tablename__ = "app_user"
    __table_args__ = (
        CheckConstraint("username ~ '^[a-z0-9._]{3,30}$'", name="app_user_username_valid"),
        CheckConstraint("height_cm > 0 AND height_cm <= 300", name="app_user_height_cm_valid"),
        CheckConstraint("units IN ('metric', 'imperial')", name="app_user_units_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    username: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    # Daily macro targets in grams. The kcal target isn't stored: it's calculated from these.
    protein_target: Mapped[int | None]
    carbs_target: Mapped[int | None]
    fat_target: Mapped[int | None]
    height_cm: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    # How weight and height are shown; always stored in kg and cm.
    units: Mapped[str] = mapped_column(Text, server_default=text("'metric'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WeightEntry(Base):
    """Your weight on a day; one per day, so there's a history to look back on."""

    __tablename__ = "weight_entry"
    __table_args__ = (
        CheckConstraint("weight_kg > 0 AND weight_kg <= 500", name="weight_entry_weight_kg_valid"),
        UniqueConstraint("user_id", "day", name="weight_entry_user_day_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Recipe(Base):
    __tablename__ = "recipe"
    __table_args__ = (
        CheckConstraint("btrim(name) != ''", name="recipe_name_non_empty"),
        CheckConstraint("servings_count > 0", name="recipe_servings_count_positive"),
        Index("recipe_user_id_idx", "user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    servings_count: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    components: Mapped[list["RecipeComponent"]] = relationship(
        foreign_keys="RecipeComponent.recipe_id", cascade="all, delete-orphan"
    )


class RecipeComponent(Base):
    __tablename__ = "recipe_component"
    __table_args__ = (
        CheckConstraint(
            "(food_item_id IS NOT NULL AND component_recipe_id IS NULL AND "
            "((amount_g > 0 AND servings IS NULL) OR (servings > 0 AND amount_g IS NULL))) OR "
            "(component_recipe_id IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)",
            name="recipe_component_valid_quantity",
        ),
        CheckConstraint(
            "component_recipe_id <> recipe_id",
            name="recipe_component_no_self_reference",
        ),
        Index("recipe_component_recipe_id_idx", "recipe_id"),
        Index("recipe_component_component_recipe_id_idx", "component_recipe_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipe.id", ondelete="CASCADE"))
    food_item_id: Mapped[int | None] = mapped_column(ForeignKey("food_item.id"))
    food_item: Mapped["FoodItem | None"] = relationship()

    component_recipe_id: Mapped[int | None] = mapped_column(ForeignKey("recipe.id"))
    component_recipe: Mapped["Recipe | None"] = relationship(foreign_keys=[component_recipe_id])

    amount_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    servings: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))


class LogEntry(Base):
    __tablename__ = "log_entry"
    __table_args__ = (
        CheckConstraint(
            "(food_item_id IS NOT NULL AND recipe_id IS NULL AND "
            "((amount_g > 0 AND servings IS NULL) OR (servings > 0 AND amount_g IS NULL))) OR "
            "(recipe_id IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)",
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
    food_item: Mapped["FoodItem | None"] = relationship()
    recipe_id: Mapped[int | None] = mapped_column(ForeignKey("recipe.id", ondelete="RESTRICT"))
    recipe: Mapped["Recipe | None"] = relationship()
    amount_g: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    servings: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
