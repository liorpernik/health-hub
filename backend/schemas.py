from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, computed_field, field_validator

# Exact Decimal in Python, but sent to the frontend as a JSON number (Pydantic's default is a string).
JsonDecimal = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]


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

