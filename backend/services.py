from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import AppUser, Exercise, FoodItem, LogEntry, Recipe, Workout
from schemas import (
    DayLog,
    ExerciseOut,
    FoodItemOut,
    Macros,
    Muscle,
    RecipeOut,
    UserOut,
    WorkoutExerciseIn,
    WorkoutOut,
    line_macros,
    sum_macros,
)


def like_escape(text: str) -> str:
    """`text` with LIKE's wildcards escaped, so a typed % or _ matches only itself. Use with escape="\\"."""
    # The backslash first, or the ones added for % and _ would be escaped again.
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_day(db: Session, user_id: int, day: date) -> DayLog:
    """One day's entries in the order they were added; DayLog adds up the totals."""
    stmt = select(LogEntry).where(LogEntry.user_id == user_id, LogEntry.day == day).order_by(LogEntry.id)
    return DayLog(day=day, entries=db.scalars(stmt).all())


def search_foods(db: Session, user_id: int, query: str, limit: int = 50) -> list[FoodItemOut]:
    """Your foods and shared ones whose name has every word of `query`, best matches first:
    yours, then the ones you log most, then names starting with the query, then shorter names."""
    # Every word must appear somewhere in the name, in any order:
    words = query.split()
    word_matches = [FoodItem.name.ilike(f"%{like_escape(word)}%", escape="\\") for word in words]
    # How many times you logged each food: one row per food, joined to the matches below.
    times_logged = (
        select(LogEntry.food_item_id, func.count().label("count"))
        .where(LogEntry.user_id == user_id, LogEntry.food_item_id.is_not(None))
        .group_by(LogEntry.food_item_id)
        .subquery()
    )
    stmt = (
        select(FoodItem)
        # Outer join: foods you never logged stay in the results, with no count.
        .outerjoin(times_logged, times_logged.c.food_item_id == FoodItem.id)
        .where(
            or_(FoodItem.user_id == user_id, FoodItem.user_id.is_(None)),  # yours or shared
            *word_matches,
        )
        .order_by(
            FoodItem.user_id.is_(None),  # your own foods first (False sorts before True)
            # Then the ones you log most. Shared names like "בננה, טריה" aren't the shortest,
            # so without this, banana chips came before the fresh banana you eat.
            func.coalesce(times_logged.c.count, 0).desc(),
            FoodItem.name.ilike(
                f"{like_escape(words[0])}%", escape="\\"
            ).desc(),  # then names that start with the first word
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


# ---------- Exercises and workouts ----------


def find_exercise(db: Session, exercise_id: int) -> Exercise:
    """The exercise, or 404."""
    exercise = db.get(Exercise, exercise_id)
    if exercise is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    return exercise


def search_exercises(db: Session, query: str | None, muscle: Muscle | None, limit: int = 50) -> list[ExerciseOut]:
    """By name, by muscle, or both. At least one is needed, so the whole library is never sent at once."""
    if query is None and muscle is None:
        raise HTTPException(status_code=422, detail="Search by name, by muscle, or both")

    stmt = select(Exercise)
    if muscle is not None:
        stmt = stmt.where(Exercise.muscle == muscle)

    if query is not None:
        # Every word must appear somewhere in the name, in any order:
        words = query.split()
        word_matches = [Exercise.name.ilike(f"%{like_escape(word)}%", escape="\\") for word in words]
        stmt = stmt.where(*word_matches).order_by(
            Exercise.name.ilike(
                f"{like_escape(words[0])}%", escape="\\"
            ).desc(),  # names that start with the first word
            func.length(Exercise.name),  # then shorter names: the plain exercise before its variants
        )
    else:
        # Browsing a muscle: what fits a routine first.
        stmt = stmt.order_by(
            (Exercise.category == "strength").desc(),  # strength before stretches, cardio and the rest
            (Exercise.mechanic == "compound").desc().nulls_last(),  # then compound before isolation
        )

    # Then alphabetical, so equal results keep a stable order.
    stmt = stmt.order_by(Exercise.name).limit(limit)
    return [ExerciseOut.model_validate(exercise) for exercise in db.scalars(stmt)]


def get_replacements(db: Session, exercise_id: int, limit: int = 15) -> list[ExerciseOut]:
    """Exercises for the same muscle and category, the most similar first. 404 if the exercise doesn't exist."""
    exercise = find_exercise(db, exercise_id)
    stmt = (
        select(Exercise)
        .where(Exercise.muscle == exercise.muscle, Exercise.category == exercise.category, Exercise.id != exercise.id)
        .order_by(
            (Exercise.mechanic == exercise.mechanic).desc().nulls_last(),
            Exercise.secondary_muscles.overlap(exercise.secondary_muscles).desc(),
            Exercise.name.asc(),
        )
        .limit(limit)
    )
    return [ExerciseOut.model_validate(replacement) for replacement in db.scalars(stmt)]


def list_workouts(db: Session, user_id: int) -> list[WorkoutOut]:
    """List all user workouts"""
    stmt = select(Workout).where(Workout.user_id == user_id).order_by(Workout.id)
    return [WorkoutOut.model_validate(workout) for workout in db.scalars(stmt)]


def get_own_workout(db: Session, user_id: int, workout_id: int) -> Workout:
    """The caller's workout, or 404."""
    workout = db.get(Workout, workout_id)
    if workout is None or workout.user_id != user_id:
        raise HTTPException(status_code=404, detail="Workout not found")
    return workout


def check_exercises(db: Session, lines: list[WorkoutExerciseIn]) -> None:
    """Raise 422 unless every line's exercise exists (otherwise the foreign key fails with a 500)."""
    for line in lines:
        if db.get(Exercise, line.exercise_id) is None:
            raise HTTPException(status_code=422, detail=f"Exercise {line.exercise_id} not found")


def check_name_free(db: Session, user_id: int, name: str, workout_id: int | None = None) -> None:
    """Raise 409 if another of your workouts has this exact name. `workout_id` is the one being renamed."""
    taken = db.scalar(
        select(
            exists().where(
                Workout.user_id == user_id,
                Workout.name == name,
                Workout.id != workout_id,  # renaming a workout to its own name isn't a clash
            )
        )
    )
    if taken:
        raise name_taken(name)


def name_taken(name: str) -> HTTPException:
    return HTTPException(status_code=409, detail=f'You already have a workout named "{name}"')


def commit_workout(db: Session, name: str) -> None:
    """Commit a created or changed workout. If its name was taken in the meantime, 409 like check_name_free."""
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if error.orig.diag.constraint_name == "workout_user_name_unique_idx":  # psycopg's details of the error
            raise name_taken(name) from error
        raise
