from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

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


class FoodItemCreate(FoodItemBase):
    pass


class FoodItemOut(FoodItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
