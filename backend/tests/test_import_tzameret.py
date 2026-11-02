from decimal import Decimal

import pytest
from sqlalchemy import select

from import_tzameret import import_foods, is_wanted, pick_serving_g, to_food_values
from models import FoodItem


def tzameret_food(code=1561, name="ביצה שלמה", kcal=143, protein=12.6, carbs=0.7, fat=9.5, makor=1):
    # A row shaped like the API's foods table: numbers as numbers, None when missing.
    return {
        "Code": code,
        "shmmitzrach": name,
        "makor": makor,
        "food_energy": kcal,
        "protein": protein,
        "carbohydrates": carbs,
        "total_fat": fat,
    }


def portion(code, unit, grams):
    # A row shaped like the API's portions table: everything is a string.
    return {"mmitzrach": str(code), "mida": unit, "mishkal": grams}


# pick_serving_g


def test_serving_follows_preference_order():
    # Purpose: with several matching units, the one earliest in SERVING_UNITS wins
    # ("100" unit beats "103" medium unit), and units not in the list (102 small) are ignored.
    assert pick_serving_g({"102": "44", "103": "49.5", "100": "50"}) == Decimal("50.00")


def test_serving_zero_weight_falls_through_to_next_unit():
    # Purpose: serving_g must be > 0 (a CHECK), so a "0" weight is passed over, not stored.
    assert pick_serving_g({"100": "0", "103": "49.5"}) == Decimal("49.50")


def test_serving_without_any_matching_unit_is_none():
    # Purpose: foods with only tablespoons/cups (or nothing) get no serving and are logged in grams.
    assert pick_serving_g({"300": "14", "700": "1"}) is None
    assert pick_serving_g({}) is None


def test_serving_is_rounded_to_two_decimals():
    # Purpose: Tzameret has weights like "0.2000000029802322"; the column keeps 2 decimals.
    assert pick_serving_g({"100": "0.2000000029802322"}) == Decimal("0.20")


# is_wanted


@pytest.mark.parametrize("makor", [1, 2, 3, 5, 7])
def test_basic_foods_and_products_are_wanted(makor):
    # Purpose: the sources with real foods and products are imported.
    assert is_wanted(tzameret_food(makor=makor))


@pytest.mark.parametrize("makor", [4, 6, None])
def test_homemade_duplicates_and_survey_groups_are_not_wanted(makor):
    # Purpose: 4 homemade dishes, 6 foods weighed with skin/pit, None "FFQ-" survey groups.
    assert not is_wanted(tzameret_food(makor=makor))


@pytest.mark.parametrize("name", ['תמ"ל, סימילאק, אבקה', ' תמ"י, תחליף לארוחה, נוזלי'])
def test_infant_and_medical_formulas_are_not_wanted(name):
    # Purpose: formulas come from a wanted source (2), so they're caught by name, even with a leading space.
    assert not is_wanted(tzameret_food(name=name, makor=2))


# to_food_values


def test_food_values_map_to_our_columns():
    # Purpose: each Tzameret field lands in the right column, with the Code as a string source_id.
    values = to_food_values(tzameret_food(name="  ביצה שלמה  "), {"103": "49.5"})

    assert values == {
        "source_id": "1561",
        "name": "ביצה שלמה",
        "serving_g": Decimal("49.50"),
        "kcal_100g": Decimal("143.00"),
        "protein_100g": Decimal("12.60"),
        "carbs_100g": Decimal("0.70"),
        "fat_100g": Decimal("9.50"),
    }


def test_food_values_convert_floats_exactly():
    # Purpose: Decimal(str(x)) is used, not Decimal(x). As a float, 2.675 is really 2.67499...,
    # which would round down to 2.67; the value the source printed rounds to 2.68.
    assert to_food_values(tzameret_food(protein=2.675), {})["protein_100g"] == Decimal("2.68")


def test_food_with_missing_macro_is_skipped():
    # Purpose: 4 real foods have no carbs; they're skipped instead of crashing the import.
    assert to_food_values(tzameret_food(carbs=None), {}) is None


def test_food_with_blank_name_is_skipped():
    # Purpose: food_item.name can't be blank (a CHECK), so such rows are skipped up front.
    assert to_food_values(tzameret_food(name="   "), {}) is None


# import_foods


def tzameret_rows(db):
    return db.scalars(select(FoodItem).where(FoodItem.source == "tzameret").order_by(FoodItem.source_id)).all()


def test_import_adds_shared_foods_with_their_serving(db):
    # Purpose: the whole path. Rows become shared Tzameret foods (no owner), and each food
    # gets its own portions, matched by Code, not another food's.
    foods = [tzameret_food(1561), tzameret_food(1700, name="עגבניה", kcal=18, protein=0.9, carbs=3.9, fat=0.2)]
    portions = [portion(1561, "103", "49.5"), portion(1700, "100", "120"), portion(1700, "300", "15")]

    assert import_foods(db, foods, portions) == (2, 0, 0)

    egg, tomato = tzameret_rows(db)
    assert (egg.source_id, egg.serving_g, egg.user_id) == ("1561", Decimal("49.50"), None)
    assert (tomato.name, tomato.serving_g, tomato.kcal_100g) == ("עגבניה", Decimal("120.00"), Decimal("18.00"))


def test_import_counts_skipped_foods(db):
    # Purpose: skipped rows (unusable or not wanted) are counted, so the printout is honest, and not saved.
    foods = [tzameret_food(1561), tzameret_food(1562, carbs=None), tzameret_food(1563, makor=4)]

    assert import_foods(db, foods, []) == (1, 0, 2)
    assert [food.source_id for food in tzameret_rows(db)] == ["1561"]


def test_running_import_again_updates_instead_of_duplicating(db):
    # Purpose: the reason source_id exists. A second run finds each food by (source, source_id)
    # and updates it in place, so the id that logs and recipes point at stays the same.
    import_foods(db, [tzameret_food(1561)], [portion(1561, "103", "49.5")])
    first_id = tzameret_rows(db)[0].id

    assert import_foods(db, [tzameret_food(1561, kcal=150)], [portion(1561, "103", "52")]) == (0, 1, 0)

    (egg,) = tzameret_rows(db)
    assert (egg.id, egg.kcal_100g, egg.serving_g) == (first_id, Decimal("150.00"), Decimal("52.00"))


def test_import_doesnt_touch_another_sources_food_with_the_same_id(db):
    # Purpose: the lookup matches source AND source_id; a USDA food "1561" is a different food.
    usda = FoodItem(name="egg", source="usda", source_id="1561", kcal_100g=1, protein_100g=1, carbs_100g=1, fat_100g=1)
    db.add(usda)
    db.flush()

    assert import_foods(db, [tzameret_food(1561)], []) == (1, 0, 0)
    db.refresh(usda)
    assert (usda.name, usda.kcal_100g) == ("egg", Decimal("1.00"))
