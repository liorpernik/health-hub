from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from factories import add_exercise
from models import AppUser, FoodItem, FoodSource, LogEntry, Recipe, RecipeComponent, Workout
from schemas import WorkoutExerciseIn
from services import (
    calc_macros,
    check_exercises,
    check_name_free,
    get_frequent_foods,
    get_own_workout,
    get_remaining_macros,
    get_replacements,
    like_escape,
    list_workouts,
    search_exercises,
    search_foods,
)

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


def log(db, user_id, food, times):
    """Log `food` `times` times, 100 g each."""
    for _ in range(times):
        db.add(LogEntry(user_id=user_id, day=DAY, slot="snack", food_item_id=food.id, amount_g=100))
    db.flush()


def test_search_puts_foods_you_log_most_first(db, user):
    # Purpose: the bug from the manual test. Searching "banana" listed banana chips before the fresh
    # banana you eat, because "shorter name first" decided. Your logging history now comes first.
    chips = add_food(db, "banana, chips")  # shared, and shorter
    fresh = add_food(db, "banana, fresh, peeled")
    shake = add_food(db, "banana shake")
    log(db, user.id, fresh, times=3)
    log(db, user.id, shake, times=1)

    results = search_foods(db, user.id, "banana")

    assert [food.name for food in results] == [fresh.name, shake.name, chips.name]


def test_search_ignores_what_other_users_log(db, user, other_user):
    # Purpose: the count is per user. Someone else's favourite mustn't change your order.
    chips = add_food(db, "banana, chips")
    fresh = add_food(db, "banana, fresh, peeled")
    log(db, other_user.id, fresh, times=5)

    results = search_foods(db, user.id, "banana")

    assert [food.name for food in results] == [chips.name, fresh.name]  # the old rule: shorter first


def test_search_still_puts_your_own_foods_before_logged_shared_ones(db, user):
    # Purpose: the new rule comes after "your own foods first", not before it.
    shared = add_food(db, "banana, fresh, peeled")
    mine = add_food(db, "banana bread", user_id=user.id)
    log(db, user.id, shared, times=5)

    results = search_foods(db, user.id, "banana")

    assert [food.name for food in results] == [mine.name, shared.name]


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


# ---------- LIKE wildcards in searches ----------


def test_like_escape_escapes_the_wildcards_and_the_escape_character():
    # Purpose: % and _ become literal, and a typed backslash can't escape the next character.
    assert like_escape(r"50%_a\b") == r"50\%\_a\\b"


@pytest.mark.parametrize("query", ["%", "_", "\\"])
def test_wildcards_typed_in_a_search_match_nothing_extra(db, user, query):
    # Purpose: a typed % or _ used to be a wildcard, so "_" matched every name; now it matches only itself.
    add_food(db, "chicken breast")
    add_exercise(db, "Bench", "Bench Press", "chest")

    assert search_foods(db, user.id, query) == []
    assert search_exercises(db, query, None) == []


def test_a_typed_percent_still_finds_a_name_that_has_one(db, user):
    # Purpose: escaping keeps the character searchable, it doesn't just drop it.
    add_food(db, "milk 3% fat")
    add_food(db, "milk 1% fat")

    assert [food.name for food in search_foods(db, user.id, "3%")] == ["milk 3% fat"]


# ---------- Exercises ----------


def test_search_exercises_needs_a_query_or_a_muscle(db):
    # Purpose: the assistant's tool gets the same rule as the endpoint, so the whole library is never sent.
    with pytest.raises(HTTPException) as error:
        search_exercises(db, None, None)

    assert error.value.status_code == 422


def test_search_exercises_limit_keeps_the_best_matches(db):
    # Purpose: the tool asks for fewer than the route's 50; `limit` cuts after ranking,
    # so the names starting with the first word are the ones kept.
    add_exercise(db, "Incline", "Incline Bench Press", "chest")
    add_exercise(db, "Bench", "Bench Press", "chest")
    add_exercise(db, "BenchDb", "Bench Press Dumbbell", "chest")

    results = search_exercises(db, "bench", None, limit=2)

    assert [exercise.name for exercise in results] == ["Bench Press", "Bench Press Dumbbell"]


def test_replacements_limit(db):
    # Purpose: `limit` is applied (the endpoint keeps its 15, the tool asks for fewer).
    bench = add_exercise(db, "Bench", "Bench Press", "chest")
    for i in range(5):
        add_exercise(db, f"Chest{i}", f"Chest {i}", "chest")

    assert len(get_replacements(db, bench.id, limit=3)) == 3


def test_replacements_of_an_unknown_exercise_is_404(db):
    # Purpose: an invented id gives an HTTPException, which the tool turns into an error for the model.
    with pytest.raises(HTTPException) as error:
        get_replacements(db, 999999)

    assert error.value.status_code == 404


def test_check_exercises_rejects_an_unknown_exercise(db):
    # Purpose: a missing exercise is a clear 422, not a foreign key 500 at commit.
    bench = add_exercise(db, "Bench", "Bench Press", "chest")
    lines = [
        WorkoutExerciseIn(exercise_id=bench.id, sets=3, min_reps=8, max_reps=12),
        WorkoutExerciseIn(exercise_id=999999, sets=3, min_reps=8, max_reps=12),
    ]

    with pytest.raises(HTTPException) as error:
        check_exercises(db, lines)

    assert (error.value.status_code, error.value.detail) == (422, "Exercise 999999 not found")


# ---------- Workouts ----------


@pytest.fixture
def other_user(db):
    other = AppUser(email="other@example.com", username="other_user", password_hash="x")
    db.add(other)
    db.flush()
    return other


def add_workout(db, user_id, name):
    workout = Workout(user_id=user_id, name=name)
    db.add(workout)
    db.flush()
    return workout


def test_list_workouts_only_yours_in_creation_order(db, user, other_user):
    # Purpose: the tool shows the model only the user's own routine, A before B.
    add_workout(db, user.id, "B-first")
    add_workout(db, other_user.id, "Theirs")
    add_workout(db, user.id, "A-second")

    assert [workout.name for workout in list_workouts(db, user.id)] == ["B-first", "A-second"]


def test_someone_elses_workout_is_404(db, user, other_user):
    # Purpose: another user's workout looks the same as a missing one, so the model can't edit it.
    theirs = add_workout(db, other_user.id, "A")

    with pytest.raises(HTTPException) as error:
        get_own_workout(db, user.id, theirs.id)

    assert error.value.status_code == 404


def test_check_name_free(db, user, other_user):
    # Purpose: one of your names is taken (409), except by the workout being renamed;
    # another user's names don't count.
    mine = add_workout(db, user.id, "A")
    add_workout(db, other_user.id, "B")

    with pytest.raises(HTTPException) as error:
        check_name_free(db, user.id, "A")
    assert error.value.status_code == 409

    check_name_free(db, user.id, "A", mine.id)  # renaming to its own name
    check_name_free(db, user.id, "B")  # only another user has it
