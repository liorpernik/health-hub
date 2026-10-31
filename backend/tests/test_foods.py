import pytest

from models import AppUser, FoodItem


EGG = {
    "name": "egg",
    "kcal_100g": 143,
    "protein_100g": 12.6,
    "carbs_100g": 0.7,
    "fat_100g": 9.5,
}


def test_create_food(client, user):
    response = client.post("/api/foods", json=EGG)

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "egg"
    assert body["kcal_100g"] == 143
    assert body["source"] == "manual"
    assert isinstance(body["id"], int)


def test_create_food_sets_user(client, db, user):
    response = client.post("/api/foods", json=EGG)

    assert response.status_code == 201
    body = response.json()
    food = db.get(FoodItem, body["id"])
    assert food.user_id == user.id


def test_create_food_blank_name_is_rejected(client, user):
    response = client.post("/api/foods", json={**EGG, "name": " "})

    assert response.status_code == 422


def test_create_food_protein_over_100_is_rejected(client, user):
    response = client.post("/api/foods", json={**EGG, "protein_100g": 130})

    assert response.status_code == 422


def test_create_food_missing_macro_is_rejected(client, user):
    food = {key: value for key, value in EGG.items() if key != "fat_100g"}
    response = client.post("/api/foods", json=food)

    assert response.status_code == 422


def test_create_food_empty_optional_strings_are_saved_as_null(client, db):
    response = client.post("/api/foods", json={**EGG, "brand": "", "barcode": "   "})

    assert response.status_code == 201
    body = response.json()
    assert body["brand"] is None
    assert body["barcode"] is None
    food = db.get(FoodItem, body["id"])
    assert food.brand is None
    assert food.barcode is None


def test_create_food_with_serving_returns_per_serving_macros(client):
    response = client.post("/api/foods", json={**EGG, "serving_g": 50})

    assert response.status_code == 201
    assert response.json()["per_serving"] == {"kcal": 71.5, "protein": 6.3, "carbs": 0.35, "fat": 4.75}


def test_create_food_without_serving_has_no_per_serving(client):
    response = client.post("/api/foods", json=EGG)

    assert response.status_code == 201
    assert response.json()["per_serving"] is None


def test_list_foods_includes_per_serving(client):
    client.post("/api/foods", json={**EGG, "serving_g": 50})

    response = client.get("/api/foods")

    assert response.json()[0]["per_serving"]["kcal"] == 71.5


def test_list_foods_sorted_by_name(client, user):
    client.post("/api/foods", json={**EGG, "name": "rice"})
    client.post("/api/foods", json=EGG)

    response = client.get("/api/foods")

    assert response.status_code == 200
    assert [food["name"] for food in response.json()] == ["egg", "rice"]


def test_list_foods_empty(client, user):
    response = client.get("/api/foods")

    assert response.status_code == 200
    assert response.json() == []


@pytest.fixture
def other_users_food(db):
    # A manual food that belongs to someone else, created directly in the database.
    other = AppUser(email="other@example.com", username="other", password_hash="x")
    db.add(other)
    db.flush()
    food = FoodItem(
        name="theirs",
        source="manual",
        user_id=other.id,
        kcal_100g=1,
        protein_100g=1,
        carbs_100g=1,
        fat_100g=1,
    )
    db.add(food)
    db.flush()
    return food


def test_list_foods_hides_other_users_foods(client, other_users_food):
    # Purpose: private foods stay private; GET only returns the caller's own foods.
    client.post("/api/foods", json=EGG)

    response = client.get("/api/foods")

    assert [food["name"] for food in response.json()] == ["egg"]


def test_update_food_changes_only_sent_fields(client):
    # Purpose: PATCH changes what was sent and leaves every other field as it was (exclude_unset).
    food_id = client.post("/api/foods", json=EGG).json()["id"]

    response = client.patch(f"/api/foods/{food_id}", json={"kcal_100g": 150})

    assert response.status_code == 200
    body = response.json()
    assert body["kcal_100g"] == 150
    assert body["name"] == "egg"
    assert body["protein_100g"] == 12.6


def test_update_food_is_saved(client):
    # Purpose: the change is stored in the database, not only echoed back in the response.
    food_id = client.post("/api/foods", json=EGG).json()["id"]
    client.patch(f"/api/foods/{food_id}", json={"name": "egg, boiled"})

    names = [food["name"] for food in client.get("/api/foods").json()]

    assert names == ["egg, boiled"]


def test_update_food_remove_serving(client):
    # Purpose: sending null for an optional field removes it, and per_serving follows.
    food_id = client.post("/api/foods", json={**EGG, "serving_g": 50}).json()["id"]

    response = client.patch(f"/api/foods/{food_id}", json={"serving_g": None})

    assert response.status_code == 200
    assert response.json()["serving_g"] is None
    assert response.json()["per_serving"] is None


def test_update_food_null_name_is_rejected(client):
    # Purpose: null for a required field is a clear 422 (not_null validator), not a database error.
    food_id = client.post("/api/foods", json=EGG).json()["id"]

    response = client.patch(f"/api/foods/{food_id}", json={"name": None})

    assert response.status_code == 422


def test_update_food_invalid_value_is_rejected(client):
    # Purpose: editing follows the same limits as creating (protein can't exceed 100 g per 100 g).
    food_id = client.post("/api/foods", json=EGG).json()["id"]

    response = client.patch(f"/api/foods/{food_id}", json={"protein_100g": 130})

    assert response.status_code == 422


def test_update_food_not_found(client):
    # Purpose: a food id that doesn't exist gives 404 instead of crashing.
    response = client.patch("/api/foods/999999", json={"kcal_100g": 150})

    assert response.status_code == 404


def test_update_other_users_food_is_not_found(client, db, other_users_food):
    # Purpose: the security rule. You can't edit someone else's food, and you get the same 404
    # as for a missing food, so nobody can tell which ids exist.
    response = client.patch(f"/api/foods/{other_users_food.id}", json={"name": "hacked"})

    assert response.status_code == 404
    db.refresh(other_users_food)
    assert other_users_food.name == "theirs"
