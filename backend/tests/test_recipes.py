import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select

from models import AppUser, FoodItem, Recipe, RecipeComponent

EGG = {"name": "egg", "kcal_100g": 143, "protein_100g": 12.6, "carbs_100g": 0.7, "fat_100g": 9.5}
RICE = {"name": "rice", "kcal_100g": 130, "protein_100g": 2.7, "carbs_100g": 28, "fat_100g": 0.3}


@pytest.fixture
def egg_id(client):
    return client.post("/api/foods", json=EGG).json()["id"]


@pytest.fixture
def rice(client):
    """A valid food component, used to fill recipes up to the 2-item minimum."""
    rice_id = client.post("/api/foods", json=RICE).json()["id"]
    return {"food_item_id": rice_id, "amount_g": 150}


@pytest.fixture
def foods(egg_id, rice):
    """The smallest valid recipe: two foods."""
    return [{"food_item_id": egg_id, "amount_g": 100}, rice]


def make_recipe(client, name, components):
    response = client.post("/api/recipes", json={"name": name, "components": components})
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def other_user(db):
    other = AppUser(email="other@example.com", username="other", password_hash="x")
    db.add(other)
    db.flush()
    return other


def test_create_recipe(client, foods, egg_id):
    # Purpose: a recipe is saved with its components and sensible defaults.
    response = client.post("/api/recipes", json={"name": "  omelette ", "description": "", "components": foods})

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "omelette"
    assert body["description"] is None
    assert body["servings_count"] == 1
    assert body["components"][0]["food_item_id"] == egg_id
    assert body["components"][0]["amount_g"] == 100
    assert len(body["components"]) == 2


def test_recipe_with_one_component_is_rejected(client, egg_id):
    # Purpose: a single item isn't a recipe, it's just that food times an amount.
    response = client.post("/api/recipes", json={"name": "x", "components": [{"food_item_id": egg_id, "amount_g": 100}]})

    assert response.status_code == 422


def test_recipe_with_no_components_is_rejected(client):
    # Purpose: an empty recipe has nothing to count.
    assert client.post("/api/recipes", json={"name": "x", "components": []}).status_code == 422


def test_patch_recipe_down_to_one_component_is_rejected(client, foods, egg_id):
    # Purpose: the 2-item minimum also applies when PATCH replaces the list.
    soup = make_recipe(client, "soup", foods)

    response = client.patch(f"/api/recipes/{soup}", json={"components": [{"food_item_id": egg_id, "amount_g": 50}]})

    assert response.status_code == 422


@pytest.fixture
def egg_with_serving_id(client):
    return client.post("/api/foods", json={**EGG, "name": "big egg", "serving_g": 50}).json()["id"]


def test_food_in_servings_is_accepted(client, egg_with_serving_id, rice):
    # Purpose: "3 eggs" is stored as 3 servings, not converted to grams.
    response = client.post("/api/recipes", json={"name": "omelette", "components": [{"food_item_id": egg_with_serving_id, "servings": 3}, rice]})

    assert response.status_code == 201
    line = response.json()["components"][0]
    assert line["servings"] == 3
    assert line["amount_g"] is None


def test_food_in_grams_and_servings_is_rejected(client, egg_with_serving_id, rice):
    # Purpose: a food line has exactly one quantity, otherwise the total is ambiguous.
    component = {"food_item_id": egg_with_serving_id, "amount_g": 100, "servings": 3}

    assert client.post("/api/recipes", json={"name": "x", "components": [component, rice]}).status_code == 422


def test_food_with_no_quantity_is_rejected(client, egg_id, rice):
    # Purpose: a food line without grams or servings can't be counted.
    assert client.post("/api/recipes", json={"name": "x", "components": [{"food_item_id": egg_id}, rice]}).status_code == 422


def test_food_in_servings_without_serving_size_is_rejected(client, egg_id, rice):
    # Purpose: servings mean "× serving_g", so a food without serving_g must use grams.
    response = client.post("/api/recipes", json={"name": "x", "components": [{"food_item_id": egg_id, "servings": 3}, rice]})

    assert response.status_code == 422
    assert "serving size" in response.json()["detail"]


def test_recipe_line_in_grams_is_rejected(client, foods, rice):
    # Purpose: a recipe line is still measured in portions only.
    soup = make_recipe(client, "soup", foods)
    component = {"component_recipe_id": soup, "amount_g": 100}

    assert client.post("/api/recipes", json={"name": "x", "components": [component, rice]}).status_code == 422


def test_clearing_serving_size_used_in_servings_is_conflict(client, egg_with_serving_id, rice):
    # Purpose: lines stored as servings would have no way to be calculated without serving_g.
    make_recipe(client, "omelette", [{"food_item_id": egg_with_serving_id, "servings": 3}, rice])

    response = client.patch(f"/api/foods/{egg_with_serving_id}", json={"serving_g": None})

    assert response.status_code == 409


def test_clearing_serving_size_used_only_in_grams_is_allowed(client, egg_with_serving_id, rice):
    # Purpose: lines in grams don't need serving_g, so clearing it is fine.
    make_recipe(client, "omelette", [{"food_item_id": egg_with_serving_id, "amount_g": 100}, rice])

    response = client.patch(f"/api/foods/{egg_with_serving_id}", json={"serving_g": None})

    assert response.status_code == 200
    assert response.json()["serving_g"] is None


def test_macros_for_food_in_grams(client, foods):
    # Purpose: a line in grams is per-100 g × grams / 100, and a portion is the total / servings_count.
    # egg 100 g = 143 kcal, rice 150 g = 195 kcal, total 338, 2 portions = 169 each.
    response = client.post("/api/recipes", json={"name": "egg rice", "servings_count": 2, "components": foods})

    body = response.json()
    assert [line["macros"]["kcal"] for line in body["components"]] == [143, 195]
    assert body["per_serving"]["kcal"] == pytest.approx(169)
    assert body["per_serving"]["protein"] == pytest.approx((12.6 + 2.7 * 1.5) / 2)
    assert body["per_serving"]["carbs"] == pytest.approx((0.7 + 28 * 1.5) / 2)
    assert body["per_serving"]["fat"] == pytest.approx((9.5 + 0.3 * 1.5) / 2)


def test_macros_for_food_in_servings(client, egg_with_serving_id, rice):
    # Purpose: "3 eggs" is 3 × one serving (50 g = 71.5 kcal) = 214.5 kcal.
    response = client.post("/api/recipes", json={"name": "omelette", "components": [{"food_item_id": egg_with_serving_id, "servings": 3}, rice]})

    body = response.json()
    assert body["components"][0]["macros"]["kcal"] == pytest.approx(214.5)
    assert body["per_serving"]["kcal"] == pytest.approx(214.5 + 195)


def test_macros_for_recipe_line(client, foods, rice):
    # Purpose: a recipe line is the sub-recipe's portion × portions used.
    # soup: 338 kcal in 2 portions = 169 each; 2 portions of soup + rice 195 = 533.
    soup = client.post("/api/recipes", json={"name": "soup", "servings_count": 2, "components": foods}).json()["id"]

    response = client.post("/api/recipes", json={"name": "lunch", "components": [{"component_recipe_id": soup, "servings": 2}, rice]})

    body = response.json()
    assert body["components"][0]["macros"]["kcal"] == pytest.approx(338)
    assert body["per_serving"]["kcal"] == pytest.approx(533)


def test_create_recipe_with_shared_food(client, db, rice):
    # Purpose: shared foods (OpenFoodFacts/USDA, no owner) can be used in recipes.
    shared = FoodItem(name="oats", source="usda", kcal_100g=389, protein_100g=17, carbs_100g=66, fat_100g=7)
    db.add(shared)
    db.flush()

    response = client.post("/api/recipes", json={"name": "porridge", "components": [{"food_item_id": shared.id, "amount_g": 50}, rice]})

    assert response.status_code == 201


def test_create_recipe_with_other_users_food_is_rejected(client, db, other_user, rice):
    # Purpose: you can't build recipes out of someone else's private foods.
    theirs = FoodItem(name="theirs", source="manual", user_id=other_user.id, kcal_100g=1, protein_100g=1, carbs_100g=1, fat_100g=1)
    db.add(theirs)
    db.flush()

    response = client.post("/api/recipes", json={"name": "x", "components": [{"food_item_id": theirs.id, "amount_g": 10}, rice]})

    assert response.status_code == 422
    assert "not found" in response.json()["detail"]


def test_create_recipe_with_missing_food_is_rejected(client, rice):
    # Purpose: an unknown id is a clear 422, not a foreign-key crash (500).
    response = client.post("/api/recipes", json={"name": "x", "components": [{"food_item_id": 999999, "amount_g": 10}, rice]})

    assert response.status_code == 422
    assert "not found" in response.json()["detail"]


def test_create_recipe_with_other_users_recipe_is_rejected(client, db, other_user, rice):
    # Purpose: other people's recipes can't be used as components.
    theirs = Recipe(name="theirs", user_id=other_user.id)
    db.add(theirs)
    db.flush()

    response = client.post("/api/recipes", json={"name": "x", "components": [{"component_recipe_id": theirs.id, "servings": 1}, rice]})

    assert response.status_code == 422
    assert "not found" in response.json()["detail"]


def test_one_level_of_nesting_is_allowed(client, foods, rice):
    # Purpose: a recipe can contain a recipe made of foods.
    soup = make_recipe(client, "soup", foods)

    response = client.post("/api/recipes", json={"name": "lunch", "components": [{"component_recipe_id": soup, "servings": 1}, rice]})

    assert response.status_code == 201


def test_two_levels_of_nesting_are_rejected(client, foods, rice):
    # Purpose: Rule A. A recipe that already contains recipes can't be used as a component.
    soup = make_recipe(client, "soup", foods)
    lunch = make_recipe(client, "lunch", [{"component_recipe_id": soup, "servings": 1}, rice])

    response = client.post("/api/recipes", json={"name": "dinner", "components": [{"component_recipe_id": lunch, "servings": 1}, rice]})

    assert response.status_code == 422
    assert "one level" in response.json()["detail"]


def test_recipe_used_inside_another_cant_get_recipes(client, foods, rice):
    # Purpose: Rule B. Making soup contain a recipe while soup is inside lunch would create two levels.
    soup = make_recipe(client, "soup", foods)
    make_recipe(client, "lunch", [{"component_recipe_id": soup, "servings": 1}, rice])
    stock = make_recipe(client, "stock", foods)

    response = client.patch(f"/api/recipes/{soup}", json={"components": [{"component_recipe_id": stock, "servings": 1}, rice]})

    assert response.status_code == 422
    assert "used inside another recipe" in response.json()["detail"]


def test_recipe_cant_contain_itself(client, foods, rice):
    # Purpose: self-reference is a clear 422 instead of hitting the database CHECK (500).
    soup = make_recipe(client, "soup", foods)

    response = client.patch(f"/api/recipes/{soup}", json={"components": [{"component_recipe_id": soup, "servings": 1}, rice]})

    assert response.status_code == 422
    assert "itself" in response.json()["detail"]


def test_update_recipe_replaces_components(client, foods, egg_id, rice):
    # Purpose: sending components replaces the whole list (old rows are removed).
    soup = make_recipe(client, "soup", foods)

    response = client.patch(f"/api/recipes/{soup}", json={"components": [{"food_item_id": egg_id, "amount_g": 50}, rice]})

    assert response.status_code == 200
    components = client.get(f"/api/recipes/{soup}").json()["components"]
    assert [component["amount_g"] for component in components] == [50, 150]


def test_update_recipe_name_keeps_components(client, foods):
    # Purpose: PATCH without components leaves them untouched (exclude_unset).
    soup = make_recipe(client, "soup", foods)

    response = client.patch(f"/api/recipes/{soup}", json={"name": "egg soup", "servings_count": 4})

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "egg soup"
    assert body["servings_count"] == 4
    assert len(body["components"]) == 2


def log_recipe(client, recipe_id):
    """Log one portion of the recipe; returns the log entry's id."""
    response = client.post(
        "/api/log", json={"day": "2026-12-24", "slot": "lunch", "recipe_id": recipe_id, "servings": 1}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_delete_logged_recipe_archives_it(client, foods):
    # Purpose: a logged day calculates its totals from the recipe, so delete only hides it:
    # it leaves the list but stays readable for that day.
    soup = make_recipe(client, "soup", foods)
    log_recipe(client, soup)

    response = client.delete(f"/api/recipes/{soup}")

    assert response.status_code == 204
    assert client.get("/api/recipes").json() == []
    assert client.get(f"/api/recipes/{soup}").status_code == 200
    assert client.delete(f"/api/recipes/{soup}").status_code == 404  # already archived


def test_delete_recipe_inside_another_is_archived(client, foods, rice):
    # Purpose: the outer recipe needs the inner one for its totals, so the inner one is kept too.
    soup = make_recipe(client, "soup", foods)
    make_recipe(client, "lunch", [{"component_recipe_id": soup, "servings": 1}, rice])

    client.delete(f"/api/recipes/{soup}")

    assert client.get(f"/api/recipes/{soup}").status_code == 200


def test_delete_unused_recipe_deletes_it(client, db, foods):
    # Purpose: a recipe no day or recipe uses leaves nothing behind, not even its components.
    soup = make_recipe(client, "soup", foods)

    response = client.delete(f"/api/recipes/{soup}")

    assert response.status_code == 204
    assert db.get(Recipe, soup) is None
    assert db.scalar(select(func.count()).where(RecipeComponent.recipe_id == soup)) == 0


def test_food_from_a_deleted_unused_recipe_can_be_deleted(client, foods, egg_id):
    # Purpose: the bug from the manual test. A food used only in a deleted recipe stayed blocked
    # ("used in a recipe") for good, because the recipe was archived, not deleted.
    soup = make_recipe(client, "soup", foods)
    client.delete(f"/api/recipes/{soup}")

    assert client.delete(f"/api/foods/{egg_id}").status_code == 204


def test_food_in_an_archived_recipe_still_cant_be_deleted(client, foods, egg_id):
    # Purpose: the archived recipe still needs its foods for the day it was logged.
    soup = make_recipe(client, "soup", foods)
    log_recipe(client, soup)
    client.delete(f"/api/recipes/{soup}")

    assert client.delete(f"/api/foods/{egg_id}").status_code == 409


def test_deleting_the_last_log_entry_deletes_the_archived_recipe(client, foods, egg_id):
    # Purpose: the bug from the manual test, by another route. Log a recipe, delete it (archived,
    # because it's logged), then delete the log entry: the archived recipe is now unused, and kept
    # it would hold its foods forever. It's deleted, and so the food can be deleted.
    soup = make_recipe(client, "soup", foods)
    entry = log_recipe(client, soup)
    client.delete(f"/api/recipes/{soup}")

    assert client.delete(f"/api/log/{entry}").status_code == 204

    assert client.get(f"/api/recipes/{soup}").status_code == 404
    assert client.delete(f"/api/foods/{egg_id}").status_code == 204


def test_archived_recipe_stays_while_another_entry_uses_it(client, foods):
    # Purpose: only the last use frees it; a second logged day still needs it.
    soup = make_recipe(client, "soup", foods)
    first = log_recipe(client, soup)
    log_recipe(client, soup)
    client.delete(f"/api/recipes/{soup}")

    client.delete(f"/api/log/{first}")

    assert client.get(f"/api/recipes/{soup}").status_code == 200


def test_deleting_a_log_entry_keeps_a_recipe_that_isnt_archived(client, foods):
    # Purpose: the cleanup is only for archived recipes; a recipe in your list stays in it.
    soup = make_recipe(client, "soup", foods)
    entry = log_recipe(client, soup)

    client.delete(f"/api/log/{entry}")

    assert [recipe["id"] for recipe in client.get("/api/recipes").json()] == [soup]


def test_deleting_the_outer_recipe_deletes_an_archived_inner_one(client, foods, rice):
    # Purpose: the inner recipe was archived only because the outer one used it. When the unused
    # outer recipe is deleted, nothing needs the inner one any more.
    soup = make_recipe(client, "soup", foods)
    lunch = make_recipe(client, "lunch", [{"component_recipe_id": soup, "servings": 1}, rice])
    client.delete(f"/api/recipes/{soup}")  # archived: lunch uses it

    client.delete(f"/api/recipes/{lunch}")  # unused: deleted

    assert client.get(f"/api/recipes/{lunch}").status_code == 404
    assert client.get(f"/api/recipes/{soup}").status_code == 404


def test_deleting_the_log_entry_also_deletes_an_archived_inner_recipe(client, foods, rice):
    # Purpose: the review's finding. Soup is archived because lunch uses it; lunch is archived because
    # it's logged. Deleting the log entry deletes lunch, and then nothing needs soup either.
    soup = make_recipe(client, "soup", foods)
    lunch = make_recipe(client, "lunch", [{"component_recipe_id": soup, "servings": 1}, rice])
    client.delete(f"/api/recipes/{soup}")  # archived: lunch uses it
    entry = log_recipe(client, lunch)
    client.delete(f"/api/recipes/{lunch}")  # archived: it's logged

    client.delete(f"/api/log/{entry}")

    assert client.get(f"/api/recipes/{lunch}").status_code == 404
    assert client.get(f"/api/recipes/{soup}").status_code == 404


def test_taking_an_archived_recipe_out_of_another_deletes_it(client, foods, egg_id, rice):
    # Purpose: the review's finding. Editing lunch to drop the archived soup leaves soup unused;
    # kept, it would block its foods forever.
    soup = make_recipe(client, "soup", foods)
    lunch = make_recipe(client, "lunch", [{"component_recipe_id": soup, "servings": 1}, rice])
    client.delete(f"/api/recipes/{soup}")  # archived: lunch uses it

    response = client.patch(
        f"/api/recipes/{lunch}", json={"components": [rice, {"food_item_id": egg_id, "amount_g": 50}]}
    )

    assert response.status_code == 200, response.text
    assert client.get(f"/api/recipes/{soup}").status_code == 404


def test_taking_out_a_recipe_that_isnt_archived_keeps_it(client, foods, egg_id, rice):
    # Purpose: the clean-up is only for archived recipes; one still in your list stays.
    soup = make_recipe(client, "soup", foods)
    lunch = make_recipe(client, "lunch", [{"component_recipe_id": soup, "servings": 1}, rice])

    client.patch(f"/api/recipes/{lunch}", json={"components": [rice, {"food_item_id": egg_id, "amount_g": 50}]})

    assert [recipe["id"] for recipe in client.get("/api/recipes").json()] == [lunch, soup]


def test_recipe_can_keep_an_inner_recipe_that_was_archived(client, foods, egg_id, rice):
    # Purpose: the review's finding. Lunch already contains soup, so editing lunch may keep it,
    # even though soup was archived since. Before, any edit had to drop soup (422).
    soup = make_recipe(client, "soup", foods)
    lunch = make_recipe(client, "lunch", [{"component_recipe_id": soup, "servings": 1}, rice])
    client.delete(f"/api/recipes/{soup}")  # archived: lunch uses it
    components = [{"component_recipe_id": soup, "servings": 2}, rice, {"food_item_id": egg_id, "amount_g": 50}]

    response = client.patch(f"/api/recipes/{lunch}", json={"components": components})

    assert response.status_code == 200, response.text
    assert client.get(f"/api/recipes/{soup}").status_code == 200


def test_archived_recipe_cant_be_used(client, foods, rice):
    # Purpose: archived recipes don't appear as options for new recipes.
    soup = make_recipe(client, "soup", foods)
    log_recipe(client, soup)  # logged, so delete archives it
    client.delete(f"/api/recipes/{soup}")

    response = client.post("/api/recipes", json={"name": "lunch", "components": [{"component_recipe_id": soup, "servings": 1}, rice]})

    assert response.status_code == 422
    assert "not found" in response.json()["detail"]


def test_other_users_recipe_is_not_found(client, db, other_user):
    # Purpose: you can't read, edit or delete someone else's recipe.
    theirs = Recipe(name="theirs", user_id=other_user.id)
    db.add(theirs)
    db.flush()

    assert client.get(f"/api/recipes/{theirs.id}").status_code == 404
    assert client.patch(f"/api/recipes/{theirs.id}", json={"name": "x"}).status_code == 404
    assert client.delete(f"/api/recipes/{theirs.id}").status_code == 404


def test_delete_food_used_in_recipe_is_conflict(client, foods, egg_id):
    # Purpose: a food inside a recipe can't be deleted (409), so recipes never break.
    make_recipe(client, "soup", foods)

    response = client.delete(f"/api/foods/{egg_id}")

    assert response.status_code == 409


def test_delete_unused_food(client, egg_id):
    # Purpose: a food nothing points at is really deleted.
    assert client.delete(f"/api/foods/{egg_id}").status_code == 204
    assert client.get("/api/foods").json() == []


def test_search_foods_finds_yours_and_shared(client, db, egg_id, other_user):
    # Purpose: the picker finds your foods and shared ones, never other users' private foods.
    db.add(FoodItem(name="egg white", source="usda", kcal_100g=52, protein_100g=11, carbs_100g=1, fat_100g=0))
    db.add(FoodItem(name="egg theirs", source="manual", user_id=other_user.id, kcal_100g=1, protein_100g=1, carbs_100g=1, fat_100g=1))
    db.flush()

    response = client.get("/api/foods/search", params={"query": "EGG"})

    assert response.status_code == 200
    assert [food["name"] for food in response.json()] == ["egg", "egg white"]


@pytest.mark.parametrize("query", ["", "   "])
def test_search_foods_empty_query_is_rejected(client, query):
    # Purpose: an empty search (or only spaces, which has no words) is a 422 instead of returning every food.
    assert client.get("/api/foods/search", params={"query": query}).status_code == 422


def test_search_foods_matches_every_word_in_any_order(client, db):
    # Purpose: the words don't need to be next to each other or in order, but all must be there.
    db.add(FoodItem(name="שמן ליפתית - קנולה", source="tzameret", kcal_100g=884, protein_100g=0, carbs_100g=0, fat_100g=100))
    db.add(FoodItem(name="שמן זית", source="tzameret", kcal_100g=884, protein_100g=0, carbs_100g=0, fat_100g=100))
    db.flush()

    def names(query):
        return [food["name"] for food in client.get("/api/foods/search", params={"query": query}).json()]

    assert names("שמן קנולה") == ["שמן ליפתית - קנולה"]
    assert names("  קנולה   שמן ") == ["שמן ליפתית - קנולה"]  # any order, extra spaces ignored
    assert names("שמן") == ["שמן זית", "שמן ליפתית - קנולה"]


def shared_food(name):
    return FoodItem(name=name, source="tzameret", kcal_100g=1, protein_100g=1, carbs_100g=1, fat_100g=1)


def test_search_puts_names_starting_with_the_query_first_then_shorter_ones(client, db):
    # Purpose: "חלב" should list milk before "ביצה חלבון", even though ב sorts before ח;
    # among the milks, the shorter (plainer) name comes first.
    db.add_all([shared_food("ביצה חלבון"), shared_food("חלב 3% שומן"), shared_food("חלב אם")])
    db.flush()

    response = client.get("/api/foods/search", params={"query": "חלב"})

    assert [food["name"] for food in response.json()] == ["חלב אם", "חלב 3% שומן", "ביצה חלבון"]


def test_search_puts_your_own_foods_first(client, db):
    # Purpose: a food you created is probably the one you want, even with a longer name
    # that doesn't start with the query.
    db.add(shared_food("חלב"))
    db.flush()
    mine = client.post("/api/foods", json={"name": "קפה עם חלב", "kcal_100g": 30, "protein_100g": 2,
                                           "carbs_100g": 3, "fat_100g": 1}).json()

    response = client.get("/api/foods/search", params={"query": "חלב"})

    assert [food["name"] for food in response.json()] == [mine["name"], "חלב"]


def run_migration(db, filename):
    """Run one migration's upgrade() on the test session's connection, as Alembic would."""
    path = Path(__file__).parent.parent / "migrations" / "versions" / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with Operations.context(MigrationContext.configure(db.connection())):
        migration.upgrade()
    db.expire_all()  # the rows changed behind the session's back


def test_migration_deletes_only_archived_recipes_nothing_uses(client, db, foods, rice):
    # Purpose: the migration deletes data for good, and CI only runs it on an empty database. Recipes
    # archived by the old code, in every case: only the unused ones go, an inner one with its outer.
    logged = make_recipe(client, "logged", foods)
    log_recipe(client, logged)
    used_inside = make_recipe(client, "used inside", foods)
    make_recipe(client, "lunch", [{"component_recipe_id": used_inside, "servings": 1}, rice])
    unused = make_recipe(client, "unused", foods)
    inner = make_recipe(client, "inner", foods)
    outer = make_recipe(client, "outer", [{"component_recipe_id": inner, "servings": 1}, rice])
    in_list = make_recipe(client, "in the list", foods)
    for recipe_id in [logged, used_inside, unused, inner, outer]:
        db.get(Recipe, recipe_id).archived_at = func.now()  # archived the old way, without the API
    db.flush()

    run_migration(db, "5d1e7c0a9b42_delete_unused_archived_recipes.py")

    remaining = set(db.scalars(select(Recipe.id)))
    assert {logged, used_inside, in_list} <= remaining  # still needed, or not archived
    assert not {unused, inner, outer} & remaining  # unused, and inner once outer is gone
    assert db.scalar(select(func.count()).where(RecipeComponent.recipe_id.in_([unused, inner, outer]))) == 0
