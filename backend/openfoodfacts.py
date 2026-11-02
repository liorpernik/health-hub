import re
from decimal import Decimal

import requests

from import_tzameret import to_decimal

API_URL = "https://world.openfoodfacts.org/api/v2/product"
USER_AGENT = "HealthHub/0.1 (personal project)"  # OFF asks every app to name itself
KJ_PER_KCAL = Decimal("4.184")

SEARCH_URL = "https://world.openfoodfacts.org/cgi/search.pl"
# Only products sold in Israel: without it, "cottage" finds Danone and Mercadona before Tnuva.
ISRAEL_ONLY = {"tagtype_0": "countries", "tag_contains_0": "contains", "tag_0": "israel"}
SEARCH_FIELDS = "code,product_name,product_name_he,brands"  # only what a result row shows
# The barcodes POST /api/foods/barcode/{barcode} accepts; OFF has some odd codes that aren't real barcodes.
BARCODE = re.compile(r"\d{8,14}")


def get_product(barcode: str) -> dict | None:
    """Fetch one product from OpenFoodFacts, or None if it doesn't know the barcode."""
    response = requests.get(f"{API_URL}/{barcode}.json", headers={"User-Agent": USER_AGENT}, timeout=10)
    if response.status_code == 404:
        return None
    response.raise_for_status()  # any other error: the endpoint turns it into a 502
    return response.json()["product"]


def search_products(query: str) -> list[dict]:
    """Search OpenFoodFacts by name: up to 20 products sold in Israel.

    OFF allows about 10 searches a minute and then answers with an HTML page instead of JSON;
    that raises requests.JSONDecodeError, a RequestException like any other failure.
    """
    params = {"search_terms": query, "json": 1, "page_size": 20, "fields": SEARCH_FIELDS, **ISRAEL_ONLY}
    response = requests.get(SEARCH_URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=10)
    response.raise_for_status()
    return response.json()["products"]


def to_search_result(product: dict) -> dict | None:
    """One search result for the picker, or None if it can't be picked (no name or no usable barcode)."""
    info = to_food_info(product)
    barcode = str(product.get("code") or "")
    if not info["name"] or not BARCODE.fullmatch(barcode):
        return None
    return {"barcode": barcode, "name": info["name"], "brand": info["brand"]}


def to_food_info(product: dict) -> dict:
    """The name, brand and serving size: what OFF usually has even when the nutrition facts are missing.

    The name can be "": OFF has products without one.
    """
    name = (product.get("product_name_he") or product.get("product_name") or "").strip()
    serving = product.get("serving_quantity")
    serving_g = to_decimal(serving) if serving is not None else None
    brands = product.get("brands") or ""
    return {
        "name": name,
        "brand": brands.split(",")[0].strip() or None,
        "serving_g": serving_g if serving_g and serving_g > 0 else None,
    }


def to_food_values(product: dict) -> dict | None:
    """Turn an OpenFoodFacts product into our columns, or None if it isn't usable.

    source and barcode are set by the endpoint, like source in import_foods.
    """
    info = to_food_info(product)
    nutriments = product.get("nutriments", {})
    protein = nutriments.get("proteins_100g")
    carbs = nutriments.get("carbohydrates_100g")
    fat = nutriments.get("fat_100g")
    if not info["name"] or protein is None or carbs is None or fat is None:
        return None

    # kcal from the label if given, else from kJ, else estimated with 4/4/9.
    # "is not None", not "or": a real 0 kcal (water, diet cola) must not count as missing.
    if nutriments.get("energy-kcal_100g") is not None:
        kcal = to_decimal(nutriments["energy-kcal_100g"])
    elif nutriments.get("energy-kj_100g") is not None:
        kcal = to_decimal(to_decimal(nutriments["energy-kj_100g"]) / KJ_PER_KCAL)
    else:
        kcal = to_decimal(to_decimal(protein) * 4 + to_decimal(carbs) * 4 + to_decimal(fat) * 9)

    return {
        **info,
        "kcal_100g": kcal,
        "protein_100g": to_decimal(protein),
        "carbs_100g": to_decimal(carbs),
        "fat_100g": to_decimal(fat),
    }
