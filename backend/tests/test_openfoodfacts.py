from decimal import Decimal

import pytest
import requests
from sqlalchemy import select

import main
from models import AppUser, FoodItem
from openfoodfacts import to_food_info, to_food_values, to_search_result

BARCODE = "7290004131074"
MILK = {
    "product_name_he": "חלב טרי 3%",
    "product_name": "Fresh milk 3%",
    "brands": "תנובה,Tnuva",
    "serving_quantity": 250,
    "nutriments": {"energy-kcal_100g": 60, "proteins_100g": 3.3, "carbohydrates_100g": 4.95, "fat_100g": 3},
}


def milk(**nutriments):
    # MILK with some nutriments replaced; None removes that key, like a product missing it.
    merged = {**MILK["nutriments"], **nutriments}
    return {**MILK, "nutriments": {k: v for k, v in merged.items() if v is not None}}


# to_food_values


def test_product_maps_to_our_columns():
    # Purpose: Hebrew name preferred, first brand only, serving and macros as exact Decimals.
    assert to_food_values(MILK) == {
        "name": "חלב טרי 3%",
        "brand": "תנובה",
        "serving_g": Decimal("250.00"),
        "kcal_100g": Decimal("60.00"),
        "protein_100g": Decimal("3.30"),
        "carbs_100g": Decimal("4.95"),
        "fat_100g": Decimal("3.00"),
    }


def test_name_falls_back_to_product_name():
    # Purpose: many products have no Hebrew name; the general one is used instead.
    assert to_food_values({**MILK, "product_name_he": ""})["name"] == "Fresh milk 3%"


def test_kcal_from_kj_when_kcal_missing():
    # Purpose: fallback 1. 251 kJ / 4.184 = 59.99 kcal.
    assert to_food_values(milk(**{"energy-kcal_100g": None, "energy-kj_100g": 251}))["kcal_100g"] == Decimal("59.99")


def test_kcal_from_macros_when_no_energy_at_all():
    # Purpose: fallback 2, Atwater 4/4/9: 3.3*4 + 4.95*4 + 3*9 = 60.
    assert to_food_values(milk(**{"energy-kcal_100g": None}))["kcal_100g"] == Decimal("60.00")


def test_zero_kcal_is_kept():
    # Purpose: "is not None", not "or". A real 0 (water, diet cola) must not fall through to kJ.
    product = milk(**{"energy-kcal_100g": 0, "energy-kj_100g": 999})
    assert to_food_values(product)["kcal_100g"] == Decimal("0.00")


@pytest.mark.parametrize("missing", ["proteins_100g", "carbohydrates_100g", "fat_100g"])
def test_product_missing_a_macro_is_unusable(missing):
    # Purpose: without all three macros we can't calculate anything, so it isn't saved.
    assert to_food_values(milk(**{missing: None})) is None


def test_product_without_any_name_is_unusable():
    # Purpose: food_item.name can't be empty.
    assert to_food_values({**MILK, "product_name_he": None, "product_name": "  "}) is None


def test_missing_or_zero_serving_and_brand_become_none():
    # Purpose: serving_g must be > 0 (a CHECK), and an empty brand is stored as NULL.
    values = to_food_values({**MILK, "serving_quantity": 0, "brands": ""})
    assert (values["serving_g"], values["brand"]) == (None, None)


def test_food_info_without_any_nutriments():
    # Purpose: name, brand and serving come out even when OFF has no nutrition facts at all.
    # serving_g is Decimal("250.00"), which equals 250.
    assert to_food_info({**MILK, "nutriments": {}}) == {"name": "חלב טרי 3%", "brand": "תנובה", "serving_g": 250}


def test_food_info_of_empty_product():
    # Purpose: a product with nothing filled in gives an empty draft, not a crash.
    assert to_food_info({}) == {"name": "", "brand": None, "serving_g": None}


# POST /api/foods/barcode/{barcode}


@pytest.fixture
def off(monkeypatch):
    # Replaces the network call with a fake; .product is what "OpenFoodFacts" returns,
    # .calls counts how often it was asked.
    class FakeOff:
        product = MILK
        calls = 0

    def fake_get_product(barcode):
        FakeOff.calls += 1
        if isinstance(FakeOff.product, Exception):
            raise FakeOff.product
        return FakeOff.product

    monkeypatch.setattr(main, "get_product", fake_get_product)
    return FakeOff


def scan(client, barcode=BARCODE):
    return client.post(f"/api/foods/barcode/{barcode}")


def test_scan_saves_product_as_shared_food(client, db, off):
    # Purpose: an unknown barcode is fetched and saved for everyone (no owner) with its barcode.
    response = scan(client)

    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["source"], body["kcal_100g"]) == ("חלב טרי 3%", "openfoodfacts", 60)
    food = db.get(FoodItem, body["id"])
    assert (food.barcode, food.user_id, food.source_id) == (BARCODE, None, None)


def test_second_scan_reuses_saved_food(client, db, off):
    # Purpose: OFF is asked once per product; after that everyone gets our copy, never a duplicate.
    first = scan(client).json()
    second = scan(client).json()

    assert first["id"] == second["id"]
    assert off.calls == 1
    assert len(db.scalars(select(FoodItem).where(FoodItem.barcode == BARCODE)).all()) == 1


def test_scan_prefers_your_own_food(client, db, off):
    # Purpose: if you saved your own version of a product, the scan returns it, not the shared one.
    shared = scan(client).json()
    mine = client.post("/api/foods", json={"name": "my milk", "barcode": BARCODE, "kcal_100g": 50,
                                           "protein_100g": 3, "carbs_100g": 5, "fat_100g": 1}).json()

    assert scan(client).json()["id"] == mine["id"] != shared["id"]


def test_scan_ignores_other_users_private_food(client, db, off):
    # Purpose: someone else's private food with this barcode is never shown; OFF is asked instead.
    other = AppUser(email="other@example.com", username="other", password_hash="x")
    db.add(other)
    db.flush()
    db.add(FoodItem(name="theirs", source="manual", barcode=BARCODE, user_id=other.id,
                    kcal_100g=1, protein_100g=1, carbs_100g=1, fat_100g=1))
    db.flush()

    assert scan(client).json()["name"] == "חלב טרי 3%"
    assert off.calls == 1


def test_unknown_barcode_is_404_and_nothing_saved(client, db, off):
    # Purpose: the frontend shows "not found, add it yourself"; no empty row is left behind.
    off.product = None

    assert scan(client).status_code == 404
    assert db.scalars(select(FoodItem).where(FoodItem.barcode == BARCODE)).first() is None


def test_product_without_nutrition_is_422_with_a_draft(client, db, off):
    # Purpose: OFF knows the product but not its macros. The 422 carries what it does know,
    # so the app can open the "Add a food" form filled in; nothing is saved yet.
    off.product = milk(proteins_100g=None)

    response = scan(client)

    assert response.status_code == 422
    assert response.json()["detail"]["draft"] == {"name": "חלב טרי 3%", "brand": "תנובה", "serving_g": 250}
    assert db.scalars(select(FoodItem).where(FoodItem.barcode == BARCODE)).first() is None


def test_openfoodfacts_down_is_502(client, off):
    # Purpose: a timeout or OFF error is "Bad Gateway" (their problem), not a 500 (ours).
    off.product = requests.ConnectionError("timeout")

    assert scan(client).status_code == 502


@pytest.mark.parametrize("barcode", ["1234567", "123456789012345", "72900abc31074"])
def test_invalid_barcode_is_rejected_without_calling_off(client, off, barcode):
    # Purpose: the path pattern (8-14 digits) stops junk before any network call.
    assert scan(client, barcode).status_code == 422
    assert off.calls == 0


def test_scan_needs_login(anon_client, off):
    # Purpose: like every food endpoint, scanning requires a token.
    assert scan(anon_client).status_code == 401


# to_search_result


def test_search_result_has_barcode_name_and_brand():
    # Purpose: a result row is only what the picker shows; the full product is fetched when it's picked.
    assert to_search_result({**MILK, "code": BARCODE}) == {"barcode": BARCODE, "name": "חלב טרי 3%", "brand": "תנובה"}


@pytest.mark.parametrize("code", [None, "", "123", "72900abc31074", "123456789012345"])
def test_search_result_without_a_usable_barcode_is_dropped(code):
    # Purpose: picking calls POST /api/foods/barcode/{barcode}, which only accepts 8-14 digits.
    assert to_search_result({**MILK, "code": code}) is None


def test_search_result_without_a_name_is_dropped():
    # Purpose: a nameless row can't be recognized in the list (and couldn't be saved anyway).
    assert to_search_result({"code": BARCODE, "product_name": " "}) is None


# GET /api/foods/openfoodfacts


@pytest.fixture
def off_search(monkeypatch):
    # Replaces the network call; .products is what "OpenFoodFacts" returns (or an exception it raises).
    class FakeSearch:
        products = [{**MILK, "code": BARCODE}]
        queries = []

    def fake_search_products(query):
        FakeSearch.queries.append(query)
        if isinstance(FakeSearch.products, Exception):
            raise FakeSearch.products
        return FakeSearch.products

    monkeypatch.setattr(main, "search_products", fake_search_products)
    return FakeSearch


def search_off(client, query="חלב"):
    return client.get("/api/foods/openfoodfacts", params={"query": query})


def test_off_search_returns_pickable_results_and_saves_nothing(client, db, off_search):
    # Purpose: unusable rows are left out, and searching never adds foods to the database.
    off_search.products = [{**MILK, "code": BARCODE}, {**MILK, "code": "123"}, {"code": "7290000000001"}]

    response = search_off(client)

    assert response.status_code == 200
    assert response.json() == [{"barcode": BARCODE, "name": "חלב טרי 3%", "brand": "תנובה"}]
    assert db.scalars(select(FoodItem).where(FoodItem.source == "openfoodfacts")).first() is None


@pytest.mark.parametrize(
    "error", [requests.ConnectionError("timeout"), requests.JSONDecodeError("rate limited", "<html>", 0)]
)
def test_off_search_failure_is_502(client, off_search, error):
    # Purpose: OFF down, or rate-limiting us with an HTML page instead of JSON, is "their problem" (502).
    off_search.products = error

    assert search_off(client).status_code == 502


@pytest.mark.parametrize("query", ["", "   "])
def test_off_search_empty_query_is_rejected_without_calling_off(client, off_search, query):
    # Purpose: OFF allows few searches a minute; an empty one must not use one up.
    assert search_off(client, query).status_code == 422
    assert off_search.queries == []


def test_off_search_needs_login(anon_client, off_search):
    # Purpose: like every food endpoint, it requires a token (and so can't be used by strangers to spend our OFF quota).
    assert search_off(anon_client).status_code == 401
