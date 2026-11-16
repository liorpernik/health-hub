from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from models import AppUser, FoodItem, FoodSource, LogEntry, Recipe, RecipeComponent
from services import calc_macros, get_frequent_foods, get_remaining_macros, search_foods

DAY = date(2026, 11, 16)


def add_food(db, name, user_id=None, kcal=100, protein=10, carbs=10, fat=1, serving_g=None):
    """A manual food of yours, or (without user_id) a shared one from an outside source. Macros per 100 g."""
    source = FoodSource.MANUAL if user_id else FoodSource.OPENFOODFACTS
    food = FoodItem(
        name=name,
        kcal_100g=kcal,
        protein_100g=protein,
        carbs_100g=carbs,
        fat_100g=fat,
        serving_g=serving_g,
        source=source,
        user_id=user_id,
    )
    db.add(food)
    db.flush()
    return food


@pytest.fixture
def chicken(db):
    return add_food(db, "chicken breast", kcal=200, protein=30, carbs=0, fat=8)


@pytest.fixture
def rice(db):
    return add_food(db, "white rice", kcal=130, protein=2.5, carbs=28, fat=0.5)


# ---------- search_foods ----------


def test_search_foods_limit_keeps_the_best_matches(db, user):
    # Purpose: the assistant asks for a few foods, not the route's 50; `limit` cuts the list
    # after ranking, so your own food (ranked first) is still in it.
    add_food(db, "rice cake")  # shared
    add_food(db, "rice")  # shared
    mine = add_food(db, "rice pudding", user_id=user.id)

    results = search_foods(db, user.id, "rice", limit=2)

    assert [food.name for food in results] == [mine.name, "rice"]


# ---------- get_remaining_macros ----------


def test_remaining_subtracts_grams_servings_and_recipes(db, user, chicken, rice):
    # Purpose: all three kinds of log entry count as eaten (the old SQL sum skipped servings and recipes).
    # Targets are the defaults: 150 P / 200 C / 70 F = 2030 kcal.
    egg = add_food(db, "egg", kcal=140, protein=12, carbs=1, fat=10, serving_g=50)
    # Recipe of 2 portions: 200 g rice (260 kcal, 5 P, 56 C, 1 F) + 100 g chicken (200, 30, 0, 8)
    # = 460 / 35 / 56 / 9, so one portion is 230 / 17.5 / 28 / 4.5.
    bowl = Recipe(
        user_id=user.id,
        name="chicken rice bowl",
        servings_count=2,
        components=[
            RecipeComponent(food_item_id=rice.id, amount_g=200),
            RecipeComponent(food_item_id=chicken.id, amount_g=100),
        ],
    )
    db.add(bowl)
    db.flush()
    db.add_all(
        [
            LogEntry(user_id=user.id, day=DAY, slot="lunch", food_item_id=chicken.id, amount_g=150),  # 300/45/0/12
            LogEntry(user_id=user.id, day=DAY, slot="breakfast", food_item_id=egg.id, servings=2),  # 140/12/1/10
            LogEntry(user_id=user.id, day=DAY, slot="dinner", recipe_id=bowl.id, servings=1),  # 230/17.5/28/4.5
        ]
    )
    db.flush()

    remaining = get_remaining_macros(db, user.id, DAY)

    # Eaten: 670 kcal, 74.5 P, 29 C, 26.5 F.
    assert (remaining.kcal, remaining.protein, remaining.carbs, remaining.fat) == (1360, Decimal("75.5"), 171, Decimal("43.5"))


def test_remaining_only_counts_that_day(db, user, chicken):
    # Purpose: entries on other days don't count, so an empty day leaves the whole target.
    db.add(LogEntry(user_id=user.id, day=date(2026, 11, 15), slot="lunch", food_item_id=chicken.id, amount_g=500))
    db.flush()

    remaining = get_remaining_macros(db, user.id, DAY)

    assert (remaining.kcal, remaining.protein, remaining.carbs, remaining.fat) == (2030, 150, 200, 70)


def test_remaining_goes_negative_when_over(db, user, chicken):
    # Purpose: over the target is a negative number, not 0, so the assistant knows by how much.
    db.add(LogEntry(user_id=user.id, day=DAY, slot="lunch", food_item_id=chicken.id, amount_g=1100))  # 2200 kcal, 330 P
    db.flush()

    remaining = get_remaining_macros(db, user.id, DAY)

    assert remaining.kcal == -170
    assert remaining.protein == -180


# ---------- calc_macros ----------


def test_calc_macros_adds_up_a_meal(db, user, chicken, rice):
    # Purpose: the model checks a meal with this instead of doing the arithmetic itself.
    # Grams arrive from JSON as int or float; 150.5 g makes sure a float works too.
    # 150.5 g chicken = 301 / 45.15 / 0 / 12.04; 200 g rice = 260 / 5 / 56 / 1.
    total = calc_macros(db, user.id, [{"food_id": chicken.id, "grams": 150.5}, {"food_id": rice.id, "grams": 200}])

    assert (total.kcal, total.protein, total.carbs, total.fat) == (561, Decimal("50.15"), 56, Decimal("13.04"))


def test_calc_macros_rejects_an_unknown_food(db, user):
    # Purpose: an invented food id is an error with a clear message, which goes back to the model.
    with pytest.raises(HTTPException) as error:
        calc_macros(db, user.id, [{"food_id": 999999, "grams": 100}])

    assert error.value.detail == "Food 999999 not found"


def test_calc_macros_rejects_someone_elses_food(db, user):
    # Purpose: another user's manual food is private, so it looks the same as a missing one.
    other = AppUser(email="other@example.com", username="other_user", password_hash="x")
    db.add(other)
    db.flush()
    theirs = add_food(db, "their secret sauce", user_id=other.id)

    with pytest.raises(HTTPException):
        calc_macros(db, user.id, [{"food_id": theirs.id, "grams": 100}])


# ---------- get_frequent_foods ----------


def log(db, user_id, food, day=DAY, times=1):
    for _ in range(times):
        db.add(LogEntry(user_id=user_id, day=day, slot="lunch", food_item_id=food.id, amount_g=100))
    db.flush()


def test_frequent_foods_most_logged_first(db, user, chicken, rice):
    # Purpose: the assistant prefers what you actually eat, so the most-logged food comes first.
    egg = add_food(db, "egg")
    log(db, user.id, rice, times=1)
    log(db, user.id, chicken, times=3)
    log(db, user.id, egg, times=2)

    foods = get_frequent_foods(db, user.id, DAY)

    assert [food.name for food in foods] == ["chicken breast", "egg", "white rice"]


def test_frequent_foods_ignores_other_users_and_old_entries(db, user, chicken, rice):
    # Purpose: only your own entries from the last 30 days count.
    other = AppUser(email="other@example.com", username="other_user", password_hash="x")
    db.add(other)
    db.flush()
    log(db, other.id, rice, times=5)  # someone else's
    log(db, user.id, rice, day=date(2026, 9, 1), times=5)  # too long ago
    log(db, user.id, chicken)

    foods = get_frequent_foods(db, user.id, DAY)

    assert [food.name for food in foods] == ["chicken breast"]
