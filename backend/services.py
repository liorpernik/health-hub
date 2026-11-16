from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from models import AppUser, FoodItem, LogEntry, Recipe
from schemas import DayLog, FoodItemOut, Macros, RecipeOut, UserOut, line_macros, sum_macros


def get_day(db: Session, user_id: int, day: date) -> DayLog:
    """One day's entries in the order they were added; DayLog adds up the totals."""
    stmt = select(LogEntry).where(LogEntry.user_id == user_id, LogEntry.day == day).order_by(LogEntry.id)
    return DayLog(day=day, entries=db.scalars(stmt).all())


def search_foods(db: Session, user_id: int, query: str, limit: int = 50) -> list[FoodItemOut]:
    """Your foods and shared ones whose name has every word of `query`, best matches first."""
    # Every word must appear somewhere in the name, in any order:
    words = query.split()
    word_matches = [FoodItem.name.ilike(f"%{word}%") for word in words]
    stmt = (
        select(FoodItem)
        .where(
            or_(FoodItem.user_id == user_id, FoodItem.user_id.is_(None)),  # yours or shared
            *word_matches,
        )
        .order_by(
            FoodItem.user_id.is_(None),  # your own foods first (False sorts before True)
            FoodItem.name.ilike(f"{words[0]}%").desc(),  # then names that start with the first word
            func.length(FoodItem.name),  # then shorter names: the plain food before its variants
            FoodItem.name,  # then alphabetical, so equal results keep a stable order
        )
        .limit(limit)
    )
    return [FoodItemOut.model_validate(food) for food in db.scalars(stmt)]


def check_food(db: Session, user_id: int, food_id: int, servings) -> FoodItem:
    """The food, if you may use it (recipe lines, log entries); otherwise 422."""
    food = db.get(FoodItem, food_id)
    # Yours or shared (user_id None); someone else's looks the same as missing.
    if food is None or food.user_id not in (user_id, None):
        raise HTTPException(status_code=422, detail=f"Food {food_id} not found")
    if servings is not None and food.serving_g is None:
        raise HTTPException(status_code=422, detail=f"'{food.name}' has no serving size; use grams")
    return food


def get_recipes(db: Session, user_id: int) -> list[RecipeOut]:
    """Your recipes that aren't archived, by name."""
    stmt = select(Recipe).where(Recipe.user_id == user_id, Recipe.archived_at.is_(None)).order_by(Recipe.name.asc())
    return [RecipeOut.model_validate(recipe) for recipe in db.scalars(stmt)]


def get_remaining_macros(db: Session, user_id: int, day: date) -> Macros:
    """The macros you can still eat today"""
    user = UserOut.model_validate(db.get(AppUser, user_id))  # always valid user
    eaten = get_day(db, user_id, day).total
    return Macros(
        protein=(user.protein_target - eaten.protein).quantize(Decimal("0.1")),
        carbs=(user.carbs_target - eaten.carbs).quantize(Decimal("0.1")),
        fat=(user.fat_target - eaten.fat).quantize(Decimal("0.1")),
        kcal=(user.kcal_target - eaten.kcal).quantize(Decimal("0.1")),
    )


def calc_macros(db: Session, user_id: int, items: list[dict]) -> Macros:
    all_macros = []
    for item in items:
        food = check_food(db, user_id, item["food_id"], None)
        all_macros.append(line_macros(FoodItemOut.model_validate(food), None, Decimal(str(item["grams"])), None))
    return sum_macros(all_macros)


def get_frequent_foods(db: Session, user_id: int, day: date, limit: int = 50) -> list[FoodItemOut]:
    foods = db.scalars(
        select(FoodItem)
        .join(LogEntry, LogEntry.food_item_id == FoodItem.id)
        .where(LogEntry.user_id == user_id, LogEntry.day >= day - timedelta(days=30))
        .group_by(FoodItem.id)
        .order_by(func.count().desc(), FoodItem.name)
        .limit(limit)
    )
    return [FoodItemOut.model_validate(food) for food in foods]
