from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session
from auth import create_access_token, get_current_user_id, hash_password, verify_password

from db import get_db
from models import AppUser, FoodItem, FoodSource, LogEntry, Recipe, RecipeComponent
from schemas import (
    DayLog,
    FoodItemCreate,
    FoodItemOut,
    FoodItemUpdate,
    LogEntryIn,
    LogEntryOut,
    LogEntryUpdate,
    RecipeComponentIn,
    RecipeCreate,
    RecipeOut,
    RecipeUpdate,
    Token,
    UserCreate,
    UserOut,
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
def search_food_items(query: Annotated[str, Query(min_length=1)], db: SessionDep, user_id: CurrentUserId):
    stmt = (
        select(FoodItem)
        .where(
            or_(FoodItem.user_id == user_id, FoodItem.user_id.is_(None)),  # yours or shared
            FoodItem.name.ilike(f"%{query}%"),
        )
        .order_by(FoodItem.name.asc())
        .limit(20)
    )
    return db.scalars(stmt).all()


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
        is_used_as_component = db.scalar(
            select(exists().where(RecipeComponent.component_recipe_id == recipe.id))
        )
        if is_used_as_component:
            raise HTTPException(
                status_code=422,
                detail="This recipe is used inside another recipe, so it can't contain recipes",
            )


@app.get("/api/recipes", response_model=list[RecipeOut])
def list_recipes(db: SessionDep, user_id: CurrentUserId):
    stmt = (
        select(Recipe)
        .where(Recipe.user_id == user_id, Recipe.archived_at.is_(None))
        .order_by(Recipe.name.asc())
    )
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

@app.get("/api/auth/me", response_model=UserOut)
def read_me(db: SessionDep, user_id: CurrentUserId):
    user = db.get(AppUser, user_id)
    if user is None:
        raise HTTPException(401, "Not logged in", headers={"WWW-Authenticate": "Bearer"})
    return user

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