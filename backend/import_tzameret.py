from decimal import Decimal

import requests
from db import SessionLocal
from models import FoodItem, FoodSource
from sqlalchemy import select
from sqlalchemy.orm import Session

# Tzameret's resource IDs for the tables
FOOD_RESOURCE_ID = "c3cb0630-0650-46c1-a068-82d575c094b2"
PORTION_RESOURCE_ID = "755d28c0-75f7-40e1-9c8c-ecdd106f9b2d"

PAGE_SIZE = 1000  # how many rows to request from data.gov.il at once
# Unit codes that count as "one serving", most preferred first.
SERVING_UNITS = ("100", "103", "800", "802", "502")

# Tzameret's per-100 g columns we need; a food missing any of them is skipped.
MACRO_FIELDS = ("food_energy", "protein", "carbohydrates", "total_fat")

# Values of "makor" (where Tzameret got the food) worth importing:
# 1 basic foods, 2 and 3 Israeli products, 5 odds and ends (water, MSG), 7 Israeli farmed fish.
# Left out: 4 homemade dishes, 6 duplicates weighed with skin/pit/shell, None "FFQ-" survey groups.
WANTED_MAKOR = (1, 2, 3, 5, 7)
# Infant formulas (תמ"ל) and medical foods (תמ"י), named with these prefixes.
FORMULA_PREFIXES = ('תמ"ל', 'תמ"י')


def to_decimal(value) -> Decimal:
    # str() first: Decimal(12.6) keeps the float's binary error, Decimal("12.6") is exact.
    return Decimal(str(value)).quantize(Decimal("0.01"))


def pick_serving_g(portions: dict[str, str]) -> Decimal | None:
    """Choose one serving size for a food, or None if it has none of SERVING_UNITS."""
    for unit in SERVING_UNITS:
        if unit in portions:
            g = to_decimal(portions[unit])
            if g > 0:
                return g
    return None


def is_wanted(food: dict) -> bool:
    """Whether a Tzameret row is a food you'd buy and log: not a homemade dish, duplicate or formula."""
    name = (food["shmmitzrach"] or "").strip()
    return food["makor"] in WANTED_MAKOR and not name.startswith(FORMULA_PREFIXES)


def to_food_values(food: dict, portions: dict[str, str]) -> dict | None:
    """Turn a Tzameret row into our columns, or None to skip it."""
    name = food["shmmitzrach"].strip()
    if not name or any(food[field] is None for field in MACRO_FIELDS):
        return None
    return {
        "source_id": str(food["Code"]),
        "name": name,
        "serving_g": pick_serving_g(portions),
        "kcal_100g": to_decimal(food["food_energy"]),
        "protein_100g": to_decimal(food["protein"]),
        "carbs_100g": to_decimal(food["carbohydrates"]),
        "fat_100g": to_decimal(food["total_fat"]),
    }


def import_foods(
    db: Session, foods: list[dict], portions: list[dict]
) -> tuple[int, int, int]:
    """Add or update rows, return counts of added, updated, and skipped."""

    added = updated = skipped = 0
    portions_by_food: dict[str, dict[str, str]] = {}
    for row in portions:
        portions_by_food.setdefault(row["mmitzrach"], {})[row["mida"]] = row["mishkal"]

    for food in foods:
        values = is_wanted(food) and to_food_values(food, portions_by_food.get(str(food["Code"]), {}))
        if not values:
            skipped += 1
            continue
        values["source"] = FoodSource.TZAMERET
        existing = db.scalar(
            select(FoodItem).where(
                FoodItem.source == values["source"],
                FoodItem.source_id == values["source_id"],
            )
        )
        if existing:
            for key, value in values.items():
                setattr(existing, key, value)
            updated += 1
        else:
            db.add(FoodItem(**values))
            added += 1
    db.commit()
    return added, updated, skipped


def fetch_records(resource_id: str) -> list[dict]:
    """Download every row of one data.gov.il table, page by page."""
    records = []
    offset = 0
    while True:
        response = requests.get(
            "https://data.gov.il/api/3/action/datastore_search",
            params={"resource_id": resource_id, "limit": PAGE_SIZE, "offset": offset},
            timeout=30,
        )
        response.raise_for_status()
        page = response.json()["result"]["records"]
        if not page:  # an empty page means we've read everything
            break
        records.extend(page)  # add this page's rows to the full list
        offset += PAGE_SIZE  # next request starts where this one ended
    return records


def main():

    foods = fetch_records(FOOD_RESOURCE_ID)
    portions = fetch_records(PORTION_RESOURCE_ID)

    with SessionLocal() as db:
        added, updated, skipped = import_foods(db, foods, portions)

    print(f"Added {added}, updated {updated}, skipped {skipped} foods.")


if __name__ == "__main__":
    main()
