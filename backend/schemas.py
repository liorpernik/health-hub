from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, PlainSerializer, computed_field, field_validator, model_validator

# Exact Decimal in Python, but sent to the frontend as a JSON number (Pydantic's default is a string).
JsonDecimal = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]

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


class Macros(BaseModel):
    kcal: JsonDecimal
    protein: JsonDecimal
    carbs: JsonDecimal
    fat: JsonDecimal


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
        # Same rule as the recipe_component_valid_quantity CHECK.
        is_food = self.food_item_id is not None
        is_recipe = self.component_recipe_id is not None
        if is_food == is_recipe:  # both or neither
            raise ValueError("Send exactly one of food_item_id or component_recipe_id")
        if is_food and (self.amount_g is None) == (self.servings is None):
            raise ValueError("A food needs exactly one of amount_g or servings")
        if is_recipe and (self.servings is None or self.amount_g is not None):
            raise ValueError("A recipe needs servings, not amount_g")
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
        if self.amount_g is not None:
            # A food in grams: its per-100 g values scaled to the grams used.
            factor = self.amount_g / 100
            return Macros(
                kcal=self.food_item.kcal_100g * factor,
                protein=self.food_item.protein_100g * factor,
                carbs=self.food_item.carbs_100g * factor,
                fat=self.food_item.fat_100g * factor,
            )

        # In servings: one serving of the food, or one portion of the recipe, times how many.
        using = self.food_item or self.component_recipe
        one = using.per_serving
        if one is None:  # a food without serving_g (the API blocks this, but don't crash)
            return None
        return Macros(
            kcal=one.kcal * self.servings,
            protein=one.protein * self.servings,
            carbs=one.carbs * self.servings,
            fat=one.fat * self.servings,
        )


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
        total_kcal = Decimal(0)
        total_protein = Decimal(0)
        total_carbs = Decimal(0)
        total_fat = Decimal(0)
        for component in self.components:
            if component.macros is None:
                return None
            total_kcal += component.macros.kcal
            total_protein += component.macros.protein
            total_carbs += component.macros.carbs
            total_fat += component.macros.fat
        factor = Decimal(1) / self.servings_count
        return Macros(
            kcal=total_kcal * factor,
            protein=total_protein * factor,
            carbs=total_carbs * factor,
            fat=total_fat * factor,
        )

