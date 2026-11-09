import base64
from datetime import date
from decimal import Decimal
from typing import Annotated

import anthropic
import requests
from fastapi import Depends, FastAPI, HTTPException, Path, Query, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import ValidationError
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session

from ai import AiDep
from auth import create_access_token, get_current_user_id, hash_password, verify_password
from db import get_db
from models import (
    AppUser,
    Exercise,
    FoodItem,
    FoodSource,
    LogEntry,
    Recipe,
    RecipeComponent,
    WeightEntry,
    Workout,
    WorkoutExercise,
)
from openfoodfacts import get_product, search_products, to_food_info, to_food_values, to_search_result
from schemas import (
    DayLog,
    DaySummary,
    ExerciseOut,
    FoodItemCreate,
    FoodItemOut,
    FoodItemUpdate,
    LabelDraft,
    LabelReading,
    LogEntryIn,
    LogEntryOut,
    LogEntryUpdate,
    Muscle,
    OpenFoodFactsProduct,
    PasswordChange,
    ProfileUpdate,
    RecipeComponentIn,
    RecipeCreate,
    RecipeOut,
    RecipeUpdate,
    Token,
    UserCreate,
    UserOut,
    WeightEntryIn,
    WeightEntryOut,
    WorkoutCreate,
    WorkoutExerciseIn,
    WorkoutOut,
    WorkoutUpdate,
    check_quantity,
)
app = FastAPI()
SessionDep = Annotated[Session, Depends(get_db)]


@app.get("/api/hello")
def hello():
    return {"message": "Hello from Health Hub!"}


CurrentUserId = Annotated[int, Depends(get_current_user_id)]

# ---------- Foods ----------


@app.post("/api/foods", response_model=FoodItemOut, status_code=201)
def create_food_item(food_item: FoodItemCreate, db: SessionDep, user_id: CurrentUserId):
    db_food_item = FoodItem(**food_item.model_dump(), source=FoodSource.MANUAL, user_id=user_id)
    db.add(db_food_item)
    db.commit()
    db.refresh(db_food_item)
    return db_food_item


@app.get("/api/foods", response_model=list[FoodItemOut])
def list_food_items(db: SessionDep, user_id: CurrentUserId):
    stmt = select(FoodItem).where(FoodItem.user_id == user_id).order_by(FoodItem.name.asc())
    return db.scalars(stmt).all()


@app.get("/api/foods/search", response_model=list[FoodItemOut])
def search_food_items(query: Annotated[str, Query(pattern=r"\S")], db: SessionDep, user_id: CurrentUserId):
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
        .limit(50)
    )
    return db.scalars(stmt).all()


# Declared before /api/foods/{food_id}: FastAPI tries routes in order, and "openfoodfacts" would
# otherwise be read as a food_id (and rejected with 422 because it isn't a number).
@app.get("/api/foods/openfoodfacts", response_model=list[OpenFoodFactsProduct])
def search_openfoodfacts(query: Annotated[str, Query(pattern=r"\S")], user_id: CurrentUserId):
    """Products sold in Israel whose name matches. Nothing is saved until you pick one."""
    try:
        products = search_products(query)
    except requests.RequestException:
        raise HTTPException(status_code=502, detail="OpenFoodFacts is unavailable, try again later")
    results = [to_search_result(product) for product in products]
    return [result for result in results if result is not None]


@app.get("/api/foods/{food_id}", response_model=FoodItemOut)
def get_food_item(food_id: int, db: SessionDep, user_id: CurrentUserId):
    food_item = db.get(FoodItem, food_id)
    if food_item is None or food_item.user_id != user_id:
        raise HTTPException(status_code=404, detail="Food not found")
    return food_item


@app.patch("/api/foods/{food_id}", response_model=FoodItemOut)
def update_food_item(food_id: int, changes: FoodItemUpdate, db: SessionDep, user_id: CurrentUserId):
    food_item = db.get(FoodItem, food_id)
    if food_item is None or food_item.user_id != user_id:  # only your own manual foods
        raise HTTPException(status_code=404, detail="Food not found")

    updates = changes.model_dump(exclude_unset=True)
    # Lines stored as "3 servings" need serving_g to be calculated, so it can't be cleared while used.
    if "serving_g" in updates and updates["serving_g"] is None:
        used_in_servings = db.scalar(
            select(exists().where(RecipeComponent.food_item_id == food_item.id, RecipeComponent.servings.is_not(None)))
        ) or db.scalar(select(exists().where(LogEntry.food_item_id == food_item.id, LogEntry.servings.is_not(None))))
        if used_in_servings:
            raise HTTPException(status_code=409, detail="This food is used in servings, so it needs a serving size")

    for field, value in updates.items():
        setattr(food_item, field, value)

    db.commit()
    db.refresh(food_item)
    return food_item


@app.delete("/api/foods/{food_id}", status_code=204)
def delete_food_item(food_id: int, db: SessionDep, user_id: CurrentUserId):
    food_item = db.get(FoodItem, food_id)
    if food_item is None or food_item.user_id != user_id:
        raise HTTPException(status_code=404, detail="Food not found")

    # Deleting a food that recipes or past logs point at would break them, so refuse.
    used_in_recipe = db.scalar(select(exists().where(RecipeComponent.food_item_id == food_item.id)))
    used_in_log = db.scalar(select(exists().where(LogEntry.food_item_id == food_item.id)))
    if used_in_recipe or used_in_log:
        raise HTTPException(status_code=409, detail="This food is used in a recipe or a logged day")

    db.delete(food_item)
    db.commit()


@app.post("/api/foods/barcode/{barcode}", response_model=FoodItemOut)
def create_food_from_barcode(
    barcode: Annotated[str, Path(pattern=r"^\d{8,14}$")], db: SessionDep, user_id: CurrentUserId
):
    """The food with this barcode: yours first, then a shared one, else fetched from OpenFoodFacts and saved as shared."""
    food = db.scalar(select(FoodItem).where(FoodItem.barcode == barcode, FoodItem.user_id == user_id))
    if food is None:
        food = db.scalar(select(FoodItem).where(FoodItem.barcode == barcode, FoodItem.user_id.is_(None)))
    if food is not None:
        return food

    try:
        product = get_product(barcode)
    except requests.RequestException:
        raise HTTPException(status_code=502, detail="OpenFoodFacts is unavailable, try again later")
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found in OpenFoodFacts")

    food_values = to_food_values(product)
    if food_values is None:
        # OFF knows the product but not its macros: send what it does know, so the app can
        # open the "Add a food" form already filled in. jsonable_encoder turns Decimal into a number.
        raise HTTPException(
            status_code=422,
            detail={
                "message": "OpenFoodFacts has no nutrition facts for this product",
                "draft": jsonable_encoder(to_food_info(product)),
            },
        )

    db_food_item = FoodItem(**food_values, source=FoodSource.OPENFOODFACTS, barcode=barcode, user_id=None)
    db.add(db_food_item)
    db.commit()
    db.refresh(db_food_item)
    return db_food_item


@app.get("/api/foods/{food_id}/last-amount", response_model=LogEntryOut | None)
def get_last_amount(food_id: int, db: SessionDep, user_id: CurrentUserId):
    """Your newest log entry of this food (latest day, then latest added), or None."""
    return db.scalar(
        select(LogEntry)
        .where(LogEntry.food_item_id == food_id, LogEntry.user_id == user_id)
        .order_by(LogEntry.day.desc(), LogEntry.id.desc())
        .limit(1)
    )


# ---------- Recipes ----------


def get_own_recipe(db: Session, user_id: int, recipe_id: int) -> Recipe:
    """The caller's recipe that is not archived, or 404."""
    recipe = db.get(Recipe, recipe_id)
    if recipe is None or recipe.user_id != user_id or recipe.archived_at is not None:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return recipe


def check_food(db: Session, user_id: int, food_id: int, servings) -> FoodItem:
    """The food, if you may use it (recipe lines, log entries); otherwise 422."""
    food = db.get(FoodItem, food_id)
    # Yours or shared (user_id None); someone else's looks the same as missing.
    if food is None or food.user_id not in (user_id, None):
        raise HTTPException(status_code=422, detail=f"Food {food_id} not found")
    # "3 eggs" means 3 × serving_g, so the food must have a serving size.
    if servings is not None and food.serving_g is None:
        raise HTTPException(status_code=422, detail=f"'{food.name}' has no serving size; use grams")
    return food


def check_recipe(db: Session, user_id: int, recipe_id: int) -> Recipe:
    """The recipe, if you may use it in something new (recipe lines, log entries); otherwise 422."""
    recipe = db.get(Recipe, recipe_id)
    # Yours, and not archived: archived recipes stay only where they were already used.
    if recipe is None or recipe.user_id != user_id or recipe.archived_at is not None:
        raise HTTPException(status_code=422, detail=f"Recipe {recipe_id} not found")
    return recipe


def check_components(
    db: Session, user_id: int, components: list[RecipeComponentIn], recipe: Recipe | None = None
) -> None:
    """Raise 422 unless every component may be used. `recipe` is the one being edited (PATCH)."""
    for component in components:
        if component.food_item_id is not None:
            check_food(db, user_id, component.food_item_id, component.servings)
            continue

        sub_recipe = check_recipe(db, user_id, component.component_recipe_id)
        if recipe is not None and sub_recipe.id == recipe.id:
            raise HTTPException(status_code=422, detail="A recipe can't contain itself")
        # Rule A: one level only, so a recipe used as a component can't contain recipes itself.
        has_sub_recipes = db.scalar(
            select(
                exists().where(
                    RecipeComponent.recipe_id == sub_recipe.id,
                    RecipeComponent.component_recipe_id.is_not(None),
                )
            )
        )
        if has_sub_recipes:
            raise HTTPException(
                status_code=422,
                detail=f"'{sub_recipe.name}' already contains recipes; nesting is one level only",
            )

    # Rule B: a recipe that is already inside another recipe can't get recipes of its own.
    adds_recipes = any(component.component_recipe_id is not None for component in components)
    if recipe is not None and adds_recipes:
        is_used_as_component = db.scalar(select(exists().where(RecipeComponent.component_recipe_id == recipe.id)))
        if is_used_as_component:
            raise HTTPException(
                status_code=422,
                detail="This recipe is used inside another recipe, so it can't contain recipes",
            )


@app.get("/api/recipes", response_model=list[RecipeOut])
def list_recipes(db: SessionDep, user_id: CurrentUserId):
    stmt = select(Recipe).where(Recipe.user_id == user_id, Recipe.archived_at.is_(None)).order_by(Recipe.name.asc())
    return db.scalars(stmt).all()


@app.get("/api/recipes/{recipe_id}", response_model=RecipeOut)
def get_recipe(recipe_id: int, db: SessionDep, user_id: CurrentUserId):
    # Archived recipes are still readable here: old log entries point at them.
    recipe = db.get(Recipe, recipe_id)
    if recipe is None or recipe.user_id != user_id:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return recipe


@app.post("/api/recipes", response_model=RecipeOut, status_code=201)
def create_recipe(recipe: RecipeCreate, db: SessionDep, user_id: CurrentUserId):
    check_components(db, user_id, recipe.components)

    db_recipe = Recipe(
        **recipe.model_dump(exclude={"components"}),
        user_id=user_id,
        components=[RecipeComponent(**component.model_dump()) for component in recipe.components],
    )
    db.add(db_recipe)
    db.commit()
    db.refresh(db_recipe)
    return db_recipe


@app.patch("/api/recipes/{recipe_id}", response_model=RecipeOut)
def update_recipe(recipe_id: int, changes: RecipeUpdate, db: SessionDep, user_id: CurrentUserId):
    recipe = get_own_recipe(db, user_id, recipe_id)

    for field, value in changes.model_dump(exclude_unset=True, exclude={"components"}).items():
        setattr(recipe, field, value)

    if changes.components is not None:
        check_components(db, user_id, changes.components, recipe)
        # Assigning a new list replaces it; delete-orphan removes the old rows.
        recipe.components = [RecipeComponent(**component.model_dump()) for component in changes.components]

    db.commit()
    db.refresh(recipe)
    return recipe


@app.delete("/api/recipes/{recipe_id}", status_code=204)
def delete_recipe(recipe_id: int, db: SessionDep, user_id: CurrentUserId):
    # Archive instead of deleting, so past log entries and recipes that use it stay correct.
    recipe = get_own_recipe(db, user_id, recipe_id)
    recipe.archived_at = func.now()
    db.commit()


# ---------- register and login ----------


@app.post("/api/auth/register", response_model=UserOut, status_code=201)
def register_user(user: UserCreate, db: SessionDep):
    # Check if the email or username is already registered
    if db.scalar(select(exists().where(AppUser.email == user.email))):
        raise HTTPException(409, "Email already registered")
    if db.scalar(select(exists().where(AppUser.username == user.username))):
        raise HTTPException(409, "Username taken")

    # Create a new user
    new_user = AppUser(email=user.email, username=user.username, password_hash=hash_password(user.password))
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    return new_user


@app.post("/api/auth/token", response_model=Token)
def login_user(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: SessionDep):
    username_ = form.username.lower()
    db_user = db.scalar(select(AppUser).where(or_(AppUser.username == username_, AppUser.email == username_)))
    if db_user is None or not verify_password(form.password, db_user.password_hash):
        raise HTTPException(401, "Incorrect username or password", headers={"WWW-Authenticate": "Bearer"})

    return Token(access_token=create_access_token(db_user.id), token_type="bearer")


def get_me(db: Session, user_id: int) -> AppUser:
    """The logged-in user; 401 if the token's user no longer exists."""
    user = db.get(AppUser, user_id)
    if user is None:
        raise HTTPException(401, "Not logged in", headers={"WWW-Authenticate": "Bearer"})
    return user


@app.get("/api/auth/me", response_model=UserOut)
def read_me(db: SessionDep, user_id: CurrentUserId):
    return get_me(db, user_id)


@app.patch("/api/auth/me", response_model=UserOut)
def update_profile(changes: ProfileUpdate, db: SessionDep, user_id: CurrentUserId):
    user = get_me(db, user_id)
    updates = changes.model_dump(exclude_unset=True)

    # The same uniqueness rule as registration, but your own current email is fine.
    if "email" in updates and db.scalar(
        select(exists().where(AppUser.email == updates["email"], AppUser.id != user.id))
    ):
        raise HTTPException(409, "Email already registered")

    # Only what was sent; null clears a target or the height.
    for field, value in updates.items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return user


@app.post("/api/auth/password", status_code=204)
def change_password(change: PasswordChange, db: SessionDep, user_id: CurrentUserId):
    user = get_me(db, user_id)
    # A token alone isn't enough to change the password: whoever has a stolen token
    # could otherwise lock you out of your own account.
    if not verify_password(change.current_password, user.password_hash):
        raise HTTPException(403, "Current password is incorrect")
    user.password_hash = hash_password(change.new_password)
    db.commit()


# ---------- Weight ----------


@app.get("/api/weight", response_model=list[WeightEntryOut])
def list_weights(db: SessionDep, user_id: CurrentUserId):
    """Your weight history, newest first."""
    stmt = select(WeightEntry).where(WeightEntry.user_id == user_id).order_by(WeightEntry.day.desc())
    return db.scalars(stmt).all()


@app.put("/api/weight", response_model=WeightEntryOut)
def save_weight(weight: WeightEntryIn, db: SessionDep, user_id: CurrentUserId):
    """One weight per day: PUT creates that day's entry, or replaces it if it exists."""
    entry = db.scalar(select(WeightEntry).where(WeightEntry.user_id == user_id, WeightEntry.day == weight.day))
    if entry is None:
        entry = WeightEntry(user_id=user_id, day=weight.day)
        db.add(entry)
    entry.weight_kg = weight.weight_kg
    db.commit()
    db.refresh(entry)
    return entry


@app.delete("/api/weight/{entry_id}", status_code=204)
def delete_weight(entry_id: int, db: SessionDep, user_id: CurrentUserId):
    entry = db.get(WeightEntry, entry_id)
    if entry is None or entry.user_id != user_id:
        raise HTTPException(status_code=404, detail="Weight entry not found")
    db.delete(entry)
    db.commit()


# ---------- Log entries ----------


def get_own_entry(db: Session, user_id: int, entry_id: int) -> LogEntry:
    """The caller's log entry, or 404."""
    entry = db.get(LogEntry, entry_id)
    if entry is None or entry.user_id != user_id:
        raise HTTPException(status_code=404, detail="Log entry not found")
    return entry


@app.post("/api/log", response_model=LogEntryOut, status_code=201)
def create_log_entry(entry: LogEntryIn, db: SessionDep, user_id: CurrentUserId):
    # The schema already checked the shape (food + grams/servings, or recipe + servings).
    if entry.food_item_id is not None:
        check_food(db, user_id, entry.food_item_id, entry.servings)
    else:
        check_recipe(db, user_id, entry.recipe_id)

    new_entry = LogEntry(**entry.model_dump(), user_id=user_id)
    db.add(new_entry)
    db.commit()
    db.refresh(new_entry)
    return new_entry


@app.get("/api/log", response_model=DayLog)
def get_day_log(day: date, db: SessionDep, user_id: CurrentUserId):
    # `day: date` makes FastAPI read ?day=2026-10-31 from the URL (422 if it isn't a date).
    stmt = (
        select(LogEntry)
        .where(LogEntry.user_id == user_id, LogEntry.day == day)
        .order_by(LogEntry.id)  # the order they were added
    )
    return DayLog(day=day, entries=db.scalars(stmt).all())


# At most about two months per request, so one call can't load years of entries.
MAX_SUMMARY_DAYS = 62


@app.get("/api/log/summary", response_model=list[DaySummary])
def get_log_summary(start: date, end: date, db: SessionDep, user_id: CurrentUserId):
    """Each day from start to end (inclusive) that has entries, with its total; days without any are left out."""
    if end < start:
        raise HTTPException(status_code=422, detail="end must not be before start")
    if (end - start).days + 1 > MAX_SUMMARY_DAYS:
        raise HTTPException(status_code=422, detail=f"At most {MAX_SUMMARY_DAYS} days at a time")

    stmt = (
        select(LogEntry)
        .where(LogEntry.user_id == user_id, LogEntry.day >= start, LogEntry.day <= end)
        .order_by(LogEntry.day, LogEntry.id)
    )
    entries_by_day: dict[date, list[LogEntry]] = {}
    for entry in db.scalars(stmt):
        entries_by_day.setdefault(entry.day, []).append(entry)

    # DayLog does the adding up, so these totals always match what Today shows.
    return [
        DaySummary(day=day, total=DayLog(day=day, entries=entries).total) for day, entries in entries_by_day.items()
    ]


@app.patch("/api/log/{entry_id}", response_model=LogEntryOut)
def update_log_entry(entry_id: int, changes: LogEntryUpdate, db: SessionDep, user_id: CurrentUserId):
    entry = get_own_entry(db, user_id, entry_id)
    updates = changes.model_dump(exclude_unset=True)

    # The amount after this change. Switching grams <-> servings clears the other one.
    amount_g = updates.get("amount_g", entry.amount_g)
    servings = updates.get("servings", entry.servings)
    if "amount_g" in updates and "servings" not in updates:
        servings = None
    if "servings" in updates and "amount_g" not in updates:
        amount_g = None

    # What was eaten doesn't change, so check the new amount against the stored food or recipe.
    try:
        check_quantity(entry.food_item_id, entry.recipe_id, amount_g, servings, "recipe_id")
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    if entry.food_item_id is not None and servings is not None:
        check_food(db, user_id, entry.food_item_id, servings)  # servings need a serving_g

    entry.amount_g = amount_g
    entry.servings = servings
    if "slot" in updates:
        entry.slot = updates["slot"]

    db.commit()
    db.refresh(entry)
    return entry


@app.delete("/api/log/{entry_id}", status_code=204)
def delete_log_entry(entry_id: int, db: SessionDep, user_id: CurrentUserId):
    # A real delete: nothing points at a log entry.
    entry = get_own_entry(db, user_id, entry_id)
    db.delete(entry)
    db.commit()


# ---------- Exercises and workouts ----------


def fetch_workout(db: Session, user_id: int, workout_id: int) -> Workout:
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
        raise HTTPException(status_code=409, detail=f'You already have a workout named "{name}"')


def to_lines(lines: list[WorkoutExerciseIn]) -> list[WorkoutExercise]:
    """The workout's rows, numbered 1..n in the order the client sent them."""
    return [WorkoutExercise(**line.model_dump(), position=position) for position, line in enumerate(lines, start=1)]

@app.get("/api/exercises/search", response_model=list[ExerciseOut],dependencies=[Depends(get_current_user_id)])
def search_exercises(
    db: SessionDep, query: Annotated[str | None, Query(pattern=r"\S")] = None, muscle: Muscle | None = None
):
    """By name, by muscle, or both. At least one is needed, so the whole library is never sent at once."""
    if query is None and muscle is None:
        raise HTTPException(status_code=422, detail="Search by name, by muscle, or both")

    stmt = select(Exercise)
    if muscle is not None:
        stmt = stmt.where(Exercise.muscle == muscle)

    if query is not None:
        # Every word must appear somewhere in the name, in any order:
        words = query.split()
        word_matches = [Exercise.name.ilike(f"%{word}%") for word in words]
        stmt = stmt.where(*word_matches).order_by(
            Exercise.name.ilike(f"{words[0]}%").desc(),  # names that start with the first word
            func.length(Exercise.name),  # then shorter names: the plain exercise before its variants
        )
    else:
        # Browsing a muscle: what fits a routine first.
        stmt = stmt.order_by(
            (Exercise.category == "strength").desc(),  # strength before stretches, cardio and the rest
            (Exercise.mechanic == "compound").desc().nulls_last(),  # then compound before isolation
        )

    # Then alphabetical, so equal results keep a stable order.
    stmt = stmt.order_by(Exercise.name).limit(50)
    return db.scalars(stmt).all()

@app.get("/api/exercises/{exercise_id}", response_model=ExerciseOut, dependencies=[Depends(get_current_user_id)])
def get_exercise(exercise_id: int, db: SessionDep):
    exercise = db.get(Exercise, exercise_id)
    if exercise is None:
        raise HTTPException(status_code=404, detail="Exercise not found")
    return exercise


@app.get("/api/workouts/{workout_id}", response_model=WorkoutOut)
def get_workout(workout_id: int, db: SessionDep, user_id: CurrentUserId):
    return fetch_workout(db, user_id, workout_id)


@app.post("/api/workouts", response_model=WorkoutOut, status_code=201)
def create_workout(workout: WorkoutCreate, db: SessionDep, user_id: CurrentUserId):
    check_name_free(db, user_id, workout.name)
    check_exercises(db, workout.exercises)
    db_workout = Workout(
        **workout.model_dump(exclude={"exercises"}),
        user_id=user_id,
        exercises=to_lines(workout.exercises),
    )
    db.add(db_workout)
    db.commit()
    db.refresh(db_workout)
    return db_workout


@app.get("/api/workouts", response_model=list[WorkoutOut])
def list_workouts(db: SessionDep, user_id: CurrentUserId):
    # Ids grow as workouts are created, so this is creation order (A before B).
    stmt = select(Workout).where(Workout.user_id == user_id).order_by(Workout.id)
    return db.scalars(stmt).all()


@app.delete("/api/workouts/{workout_id}", status_code=204)
def delete_workout(workout_id: int, db: SessionDep, user_id: CurrentUserId):
    # Its lines are deleted with it (delete-orphan in the model, ON DELETE CASCADE in the database).
    workout = fetch_workout(db, user_id, workout_id)
    db.delete(workout)
    db.commit()


@app.patch("/api/workouts/{workout_id}", response_model=WorkoutOut)
def update_workout(workout_id: int, changes: WorkoutUpdate, db: SessionDep, user_id: CurrentUserId):
    workout = fetch_workout(db, user_id, workout_id)
    if changes.name is not None:
        check_name_free(db, user_id, changes.name, workout.id)
        workout.name = changes.name
    if changes.exercises is not None:
        check_exercises(db, changes.exercises)
        # Assigning a new list replaces it; delete-orphan removes the old rows.
        workout.exercises = to_lines(changes.exercises)
    db.commit()
    return workout


@app.get(
    "/api/exercises/{exercise_id}/replacements",
    response_model=list[ExerciseOut],
    dependencies=[Depends(get_current_user_id)],
)
def get_replacement_exercises(exercise_id: int, db: SessionDep):
    exercise = db.get(Exercise, exercise_id)
    if exercise is None:
        raise HTTPException(status_code=404, detail="Exercise not found")

    stmt = (
        select(Exercise)
        .where(
            and_(Exercise.muscle == exercise.muscle, Exercise.category == exercise.category, Exercise.id != exercise.id)
        )
        .order_by(
            (Exercise.mechanic == exercise.mechanic).desc().nulls_last(),
            Exercise.secondary_muscles.overlap(exercise.secondary_muscles).desc(),
            Exercise.name.asc(),
        )
        .limit(15)
    )
    return db.scalars(stmt).all()



LABEL_PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp")
MAX_LABEL_PHOTO_BYTES = 5 * 1024 * 1024  # 5 MB; the app shrinks photos well below this before sending


@app.post("/api/foods/label-scan", response_model=LabelDraft, dependencies=[Depends(get_current_user_id)])
def scan_label(photo: UploadFile, client: AiDep):
    """Reads a nutrition label photo into a food draft for the "Add a food" form. Nothing is saved."""
    if photo.content_type not in LABEL_PHOTO_TYPES:
        raise HTTPException(status_code=415, detail="Send a JPEG, PNG or WebP photo")
    if photo.size is not None and photo.size > MAX_LABEL_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="The photo is too big (at most 5 MB)")

    photo_content = photo.file.read()
    image_b64 = base64.standard_b64encode(photo_content).decode()  # bytes → base64 bytes → str

    try:
        response = client.messages.parse(
            model="claude-haiku-5-5",
            max_tokens=1024,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": photo.content_type, "data": image_b64},
                        },
                        {
                            "type": "text",
                            "text": "This is a photo of a food's nutrition facts label. Copy the calories, protein, "
                            "carbohydrates and fat exactly as printed, and say whether they are per 100 g or per "
                            "serving. If per serving, give the serving size in grams. Fill in the name and brand "
                            "only if they are printed. If the label is unreadable or isn't a nutrition label, say so.",
                        },
                    ],
                }
            ],
            output_format=LabelReading,
        )
    except anthropic.APIError:
        raise HTTPException(status_code=502, detail="The label reader is unavailable, try again later")

    reading = response.parsed_output  # None when the model refused
    if reading is None or not reading.readable:
        raise HTTPException(status_code=422, detail="The label is unreadable or isn't a nutrition label")
    if None in (reading.kcal, reading.protein, reading.carbs, reading.fat):
        raise HTTPException(status_code=422, detail="Couldn't read all of calories, protein, carbs and fat")
    if reading.per == "serving" and not reading.serving_g:
        raise HTTPException(status_code=422, detail="The label says 'per serving' but doesn't give the serving size")

    serving_g = Decimal(str(reading.serving_g)) if reading.serving_g else None
    factor = Decimal(100) / serving_g if reading.per == "serving" else Decimal(1)

    def per_100g(value: float) -> Decimal:
        return (Decimal(str(value)) * factor).quantize(Decimal("0.1"))

    try:
        return LabelDraft(
            name=reading.name or "",
            brand=reading.brand,
            serving_g=serving_g,
            kcal_100g=per_100g(reading.kcal),
            protein_100g=per_100g(reading.protein),
            carbs_100g=per_100g(reading.carbs),
            fat_100g=per_100g(reading.fat),
        )
    except ValidationError:
        # a misread, not real food data
        raise HTTPException(status_code=422, detail="The numbers read from the label don't look right, try another photo")