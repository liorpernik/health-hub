from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PlainSerializer,
    computed_field,
    field_validator,
    model_validator,
)

# Exact Decimal in Python, but sent to the frontend as a JSON number (Pydantic's default is a string).
JsonDecimal = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]

# How weight and height are shown; same values as the app_user_units_valid CHECK.
Units = Literal["metric", "imperial"]


class UserBase(BaseModel):
    email: EmailStr = Field(description="The user's email address")

    @field_validator("email")
    @classmethod
    def email_lowercase(cls, value: str) -> str:
        return value.lower()


class UserCreate(UserBase):
    username: str = Field(pattern=r"^[a-z0-9._]{3,30}$")
    password: str = Field(min_length=8, max_length=128, description="The user's password")

    @field_validator("username", mode="before")
    @classmethod
    def username_lowercase(cls, value: str) -> str:
        return value.lower() if isinstance(value, str) else value


class UserOut(UserBase):
    username: str
    model_config = ConfigDict(from_attributes=True)

    id: int
    # Daily targets in grams; None means "not set".
    protein_target: int | None
    carbs_target: int | None
    fat_target: int | None
    height_cm: JsonDecimal | None
    units: Units

    @computed_field
    @property
    def kcal_target(self) -> int | None:
        """Calculated, never typed in: protein and carbs have 4 kcal per gram, fat has 9.
        Only when all three are set; part of them would give a misleadingly low target."""
        if self.protein_target is None or self.carbs_target is None or self.fat_target is None:
            return None
        return self.protein_target * 4 + self.carbs_target * 4 + self.fat_target * 9


class ProfileUpdate(BaseModel):
    """PATCH /api/auth/me: change any of these. null clears a target or the height.
    The kcal target can't be sent: it's calculated (unknown fields are a 422, so it isn't silently ignored)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr | None = None
    # No username: it's chosen once, at registration.
    protein_target: int | None = Field(None, ge=0, le=1000)
    carbs_target: int | None = Field(None, ge=0, le=1000)
    fat_target: int | None = Field(None, ge=0, le=1000)
    height_cm: JsonDecimal | None = Field(None, gt=0, le=300)
    units: Units | None = None

    # Same cleanup as at registration, so "Lior@X.com" is stored the same way.
    @field_validator("email")
    @classmethod
    def email_lowercase(cls, value: str | None) -> str | None:
        return value.lower() if value is not None else None

    @field_validator("email", "units")
    @classmethod
    def not_null(cls, value):
        # Leaving one out means "don't change it"; these can't be cleared.
        if value is None:
            raise ValueError("cannot be null")
        return value


class PasswordChange(BaseModel):
    """POST /api/auth/password: the current password proves it's really you, not just a stolen token."""

    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class WeightEntryIn(BaseModel):
    day: date = Field(description="The user's local date, like log entries")
    weight_kg: JsonDecimal = Field(gt=0, le=500)


class WeightEntryOut(WeightEntryIn):
    model_config = ConfigDict(from_attributes=True)

    id: int


class Token(BaseModel):
    access_token: str
    token_type: str


class FoodItemBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, description="The name of the food item")
    brand: str | None = Field(None, description="The brand of the food item")
    barcode: str | None = Field(None, description="The barcode of the food item")
    kcal_100g: JsonDecimal = Field(ge=0, le=1000, description="Calories per 100g")
    protein_100g: JsonDecimal = Field(ge=0, le=100, description="Protein per 100g")
    carbs_100g: JsonDecimal = Field(ge=0, le=100, description="Carbohydrates per 100g")
    fat_100g: JsonDecimal = Field(ge=0, le=100, description="Fat per 100g")
    serving_g: JsonDecimal | None = Field(None, gt=0, le=10000, description="Serving size in grams")

    @field_validator("brand", "barcode")
    @classmethod
    def empty_to_none(cls, value: str | None) -> str | None:
        # An empty form input sends "" for "no value"; store it as NULL instead.
        return value or None


class FoodItemCreate(FoodItemBase):
    pass


class FoodItemUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(None, min_length=1)
    brand: str | None = None
    barcode: str | None = None
    kcal_100g: JsonDecimal | None = Field(None, ge=0, le=1000)
    protein_100g: JsonDecimal | None = Field(None, ge=0, le=100)
    carbs_100g: JsonDecimal | None = Field(None, ge=0, le=100)
    fat_100g: JsonDecimal | None = Field(None, ge=0, le=100)
    serving_g: JsonDecimal | None = Field(None, gt=0, le=10000)

    @field_validator("name", "kcal_100g", "protein_100g", "carbs_100g", "fat_100g")
    @classmethod
    def not_null(cls, value):
        # Leaving a field out means "don't change it"; sending null for a required field is an error.
        if value is None:
            raise ValueError("cannot be null")
        return value

    @field_validator("brand", "barcode")
    @classmethod
    def empty_to_none(cls, value: str | None) -> str | None:
        return value or None


class OpenFoodFactsProduct(BaseModel):
    """A search result from OpenFoodFacts. Not saved: picking it calls POST /api/foods/barcode/{barcode}."""

    barcode: str
    name: str
    brand: str | None


class Macros(BaseModel):
    kcal: JsonDecimal
    protein: JsonDecimal
    carbs: JsonDecimal
    fat: JsonDecimal


# ---------- Shared by recipe lines and log entries ----------
# Both are "a food in grams or servings, or a recipe in portions", so the rule and the math live here once.


def check_quantity(
    food_id: int | None,
    recipe_id: int | None,
    amount_g: Decimal | None,
    servings: Decimal | None,
    recipe_field: str,
) -> None:
    """Raise ValueError unless it's one of the three valid shapes (same rule as the *_valid_quantity CHECKs).

    `recipe_field` is the name of the recipe column in the caller's table, for the error message.
    """
    is_food = food_id is not None
    is_recipe = recipe_id is not None
    if is_food == is_recipe:  # both or neither
        raise ValueError(f"Send exactly one of food_item_id or {recipe_field}")
    if is_food and (amount_g is None) == (servings is None):
        raise ValueError("A food needs exactly one of amount_g or servings")
    if is_recipe and (servings is None or amount_g is not None):
        raise ValueError("A recipe needs servings, not amount_g")


def line_macros(
    food: "FoodItemOut | None",
    recipe: "RecipeOut | None",
    amount_g: Decimal | None,
    servings: Decimal | None,
) -> Macros | None:
    """Macros of one line: its amount of the food or recipe."""
    if amount_g is not None:
        # A food in grams: its per-100 g values scaled to the grams used.
        factor = amount_g / 100
        return Macros(
            kcal=food.kcal_100g * factor,
            protein=food.protein_100g * factor,
            carbs=food.carbs_100g * factor,
            fat=food.fat_100g * factor,
        )

    # In servings: one serving of the food, or one portion of the recipe, times how many.
    using = food or recipe
    one = using.per_serving
    if one is None:  # a food without serving_g (the API blocks this, but don't crash)
        return None
    return Macros(
        kcal=one.kcal * servings,
        protein=one.protein * servings,
        carbs=one.carbs * servings,
        fat=one.fat * servings,
    )


def sum_macros(all_macros: list[Macros]) -> Macros:
    """Add up macros, e.g. every line of a recipe or every entry of a day. An empty list is all zeros."""
    return Macros(
        kcal=sum((m.kcal for m in all_macros), Decimal(0)),
        protein=sum((m.protein for m in all_macros), Decimal(0)),
        carbs=sum((m.carbs for m in all_macros), Decimal(0)),
        fat=sum((m.fat for m in all_macros), Decimal(0)),
    )


class FoodItemOut(FoodItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str

    @computed_field
    @property
    def per_serving(self) -> Macros | None:
        if self.serving_g is None:
            return None
        factor = self.serving_g / 100
        return Macros(
            kcal=self.kcal_100g * factor,
            protein=self.protein_100g * factor,
            carbs=self.carbs_100g * factor,
            fat=self.fat_100g * factor,
        )

class LabelDraft(FoodItemBase):
    """What POST /api/foods/label-scan returns: a food for FoodSheet to show, not saved yet."""

    name: str = ""  # often not on the label; you type it in FoodSheet before saving


class LabelReading(BaseModel):
    """What the AI fills from a label photo: the numbers exactly as printed, not converted.

    The descriptions are part of the schema the model sees, so they work as instructions.
    """

    readable: bool = Field(
        description="True only if this is a nutrition facts label and its numbers can be read clearly"
    )
    name: str | None = Field(None, description="The product name, only if printed on the label")
    brand: str | None = Field(None, description="The brand, only if printed on the label")
    per: Literal["100g", "serving"] | None = Field(
        None, description="Whether the numbers are per 100 g (or 100 ml) or per serving; prefer 100g if both are shown"
    )
    serving_g: float | None = Field(None, description="The serving size in grams (or ml), if printed")
    kcal: float | None = Field(None, description="Energy in kcal (not kJ), as printed")
    protein: float | None = Field(None, description="Protein in grams, as printed")
    carbs: float | None = Field(None, description="Total carbohydrates in grams, as printed")
    fat: float | None = Field(None, description="Total fat in grams, as printed")

class RecipeComponentIn(BaseModel):
    """One line of a recipe, as the client sends it: a food in grams or servings, or another recipe in portions."""

    food_item_id: int | None = Field(None, description="A food, measured in grams (amount_g) or servings")
    amount_g: JsonDecimal | None = Field(None, gt=0, le=10000, description="Grams of the food")
    component_recipe_id: int | None = Field(None, description="Another recipe, measured in portions (servings)")
    servings: JsonDecimal | None = Field(
        None, gt=0, le=100, description="Servings of the food (its serving_g each), or portions of the other recipe"
    )

    @model_validator(mode="after")
    def food_or_recipe(self) -> "RecipeComponentIn":
        check_quantity(self.food_item_id, self.component_recipe_id, self.amount_g, self.servings, "component_recipe_id")
        return self


class RecipeComponentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    food_item_id: int | None
    amount_g: JsonDecimal | None
    component_recipe_id: int | None
    servings: JsonDecimal | None
    food_item: FoodItemOut | None
    component_recipe: "RecipeOut | None"

    @computed_field
    @property
    def macros(self) -> Macros | None:
        """This line's total: what its amount of the food or recipe adds to the recipe."""
        return line_macros(self.food_item, self.component_recipe, self.amount_g, self.servings)


class RecipeBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, description="The name of the recipe")
    description: str | None = Field(None, description="Free text: steps, notes")
    servings_count: JsonDecimal = Field(Decimal(1), gt=0, le=100, description="How many portions the recipe makes")

    @field_validator("description")
    @classmethod
    def empty_to_none(cls, value: str | None) -> str | None:
        return value or None


class RecipeCreate(RecipeBase):
    # At least 2: a recipe of one item is just that food (or recipe) times an amount.
    components: list[RecipeComponentIn] = Field(min_length=2, description="The foods and recipes it is made of")


class RecipeUpdate(BaseModel):
    """PATCH: every field optional. Sending `components` replaces the whole list."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(None, min_length=1)
    description: str | None = None
    servings_count: JsonDecimal | None = Field(None, gt=0, le=100)
    components: list[RecipeComponentIn] | None = Field(None, min_length=2)

    @field_validator("name", "servings_count", "components")
    @classmethod
    def not_null(cls, value):
        # Leaving a field out means "don't change it"; sending null for a required field is an error.
        if value is None:
            raise ValueError("cannot be null")
        return value

    @field_validator("description")
    @classmethod
    def empty_to_none(cls, value: str | None) -> str | None:
        return value or None


class RecipeOut(RecipeBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    components: list[RecipeComponentOut]

    @computed_field
    @property
    def per_serving(self) -> Macros | None:
        """One portion: the sum of all lines divided by servings_count."""
        lines = [component.macros for component in self.components]
        if None in lines:  # a line that can't be calculated makes the whole recipe unknown
            return None
        total = sum_macros(lines)
        return Macros(
            kcal=total.kcal / self.servings_count,
            protein=total.protein / self.servings_count,
            carbs=total.carbs / self.servings_count,
            fat=total.fat / self.servings_count,
        )


# ---------- Log ----------

# The four parts of a day; same values as the log_entry_slot_valid CHECK.
Slot = Literal["breakfast", "lunch", "dinner", "snack"]


class LogEntryIn(BaseModel):
    """Something eaten: a food in grams or servings, or a recipe in portions, on a day, in a slot."""

    day: date = Field(description="The user's local date; sent by the client, whose clock knows the time zone")
    slot: Slot
    food_item_id: int | None = Field(None, description="A food, measured in grams (amount_g) or servings")
    recipe_id: int | None = Field(None, description="A recipe, measured in portions (servings)")
    amount_g: JsonDecimal | None = Field(None, gt=0, le=10000, description="Grams of the food")
    servings: JsonDecimal | None = Field(
        None, gt=0, le=100, description="Servings of the food (its serving_g each), or portions of the recipe"
    )

    @model_validator(mode="after")
    def food_or_recipe(self) -> "LogEntryIn":
        check_quantity(self.food_item_id, self.recipe_id, self.amount_g, self.servings, "recipe_id")
        return self


class LogEntryUpdate(BaseModel):
    """PATCH: move to another slot and/or change the amount. Changing what was eaten is delete + add."""

    slot: Slot | None = None
    amount_g: JsonDecimal | None = Field(None, gt=0, le=10000)
    servings: JsonDecimal | None = Field(None, gt=0, le=100)

    @field_validator("slot")
    @classmethod
    def not_null(cls, value):
        # Leaving it out means "don't change it"; sending null is an error.
        if value is None:
            raise ValueError("cannot be null")
        return value

    # Whether amount_g or servings fits depends on the stored entry (food or recipe),
    # so the endpoint merges the change into the entry and runs check_quantity on the result.


class LogEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    day: date
    slot: Slot
    food_item_id: int | None
    recipe_id: int | None
    amount_g: JsonDecimal | None
    servings: JsonDecimal | None
    food_item: FoodItemOut | None
    recipe: RecipeOut | None

    @computed_field
    @property
    def macros(self) -> Macros | None:
        """This entry's total; the same math as a recipe line."""
        return line_macros(self.food_item, self.recipe, self.amount_g, self.servings)


class DayLog(BaseModel):
    """Everything for the Today screen in one response: the entries and the totals."""

    day: date
    entries: list[LogEntryOut]

    def _total(self, entries: list[LogEntryOut]) -> Macros:
        # An entry that can't be calculated is left out rather than hiding the whole day.
        return sum_macros([entry.macros for entry in entries if entry.macros is not None])

    @computed_field
    @property
    def slot_totals(self) -> dict[Slot, Macros]:
        """Each slot's total; every slot is present, empty ones are zeros."""
        return {slot: self._total([e for e in self.entries if e.slot == slot]) for slot in get_args(Slot)}

    @computed_field
    @property
    def total(self) -> Macros:
        """The whole day."""
        return self._total(self.entries)


class DaySummary(BaseModel):
    """One day's total, for the Progress calendar (no entries, so a whole month stays small)."""

    day: date
    total: Macros


# ---------- Exercises and workouts ----------

ExerciseCategory = Literal[
    "strength", "powerlifting", "olympic weightlifting", "strongman", "plyometrics", "stretching", "cardio"
]
Muscle = Literal[
    "abdominals",
    "abductors",
    "adductors",
    "biceps",
    "calves",
    "chest",
    "forearms",
    "glutes",
    "hamstrings",
    "lats",
    "lower back",
    "middle back",
    "neck",
    "quadriceps",
    "shoulders",
    "traps",
    "triceps",
]


class ExerciseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: str
    name: str
    muscle: Muscle
    secondary_muscles: list[str]
    mechanic: str | None
    equipment: str | None
    instructions: str | None
    images: list[str] = Field(description="Paths in free-exercise-db's exercises/ folder: start and end photos")
    category: ExerciseCategory


class WorkoutExerciseIn(BaseModel):
    """One line of a workout, as the client sends it. Its position is its place in the list."""

    exercise_id: int
    sets: int = Field(gt=0, le=20, description="Number of sets")
    min_reps: int = Field(gt=0, le=100, description="Fewest reps per set")
    max_reps: int = Field(gt=0, le=100, description="Most reps per set; equal to min_reps for a fixed number")

    @model_validator(mode="after")
    def rep_range(self) -> "WorkoutExerciseIn":
        if self.max_reps < self.min_reps:
            raise ValueError("max_reps can't be less than min_reps")
        return self


class WorkoutExerciseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    sets: int
    min_reps: int
    max_reps: int
    exercise: ExerciseOut


def check_no_repeats(lines: list[WorkoutExerciseIn]) -> list[WorkoutExerciseIn]:
    """Each exercise at most once per workout; set() drops repeats, so a shorter set means one repeated."""
    ids = [line.exercise_id for line in lines]
    if len(ids) != len(set(ids)):
        raise ValueError("an exercise can appear only once in a workout")
    return lines


class WorkoutBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, description='The name of the workout, like "Full body" or "A"')


class WorkoutCreate(WorkoutBase):
    exercises: list[WorkoutExerciseIn] = Field(min_length=1, max_length=20, description="The exercises, in order")

    @field_validator("exercises")
    @classmethod
    def no_repeats(cls, lines: list[WorkoutExerciseIn]) -> list[WorkoutExerciseIn]:
        return check_no_repeats(lines)


class WorkoutUpdate(BaseModel):
    """PATCH: every field optional. Sending `exercises` replaces the whole list."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(None, min_length=1)
    exercises: list[WorkoutExerciseIn] | None = Field(
        None, min_length=1, max_length=20, description="The exercises, in order"
    )

    @field_validator("name", "exercises")
    @classmethod
    def not_null(cls, value):
        # Leaving a field out means "don't change it"; sending null for a required field is an error.
        if value is None:
            raise ValueError("cannot be null")
        return value

    @field_validator("exercises")
    @classmethod
    def no_repeats(cls, lines: list[WorkoutExerciseIn]) -> list[WorkoutExerciseIn]:
        # not_null runs first and has already rejected None.
        return check_no_repeats(lines)


class WorkoutOut(WorkoutBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    exercises: list[WorkoutExerciseOut]
