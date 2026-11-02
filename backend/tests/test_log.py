from datetime import date

import pytest

from models import AppUser, FoodItem, LogEntry

DAY = "2026-10-31"
EGG = {"name": "egg", "kcal_100g": 143, "protein_100g": 12.6, "carbs_100g": 0.7, "fat_100g": 9.5, "serving_g": 50}
RICE = {"name": "rice", "kcal_100g": 130, "protein_100g": 2.7, "carbs_100g": 28, "fat_100g": 0.3}


@pytest.fixture
def egg_id(client):
    return client.post("/api/foods", json=EGG).json()["id"]


@pytest.fixture
def rice_id(client):
    return client.post("/api/foods", json=RICE).json()["id"]


@pytest.fixture
def soup_id(client, egg_id, rice_id):
    """egg 100 g (143) + rice 150 g (195) = 338 kcal in 2 portions, so 169 per portion."""
    body = {
        "name": "soup",
        "servings_count": 2,
        "components": [{"food_item_id": egg_id, "amount_g": 100}, {"food_item_id": rice_id, "amount_g": 150}],
    }
    return client.post("/api/recipes", json=body).json()["id"]


@pytest.fixture
def other_user(db):
    other = AppUser(email="other@example.com", username="other", password_hash="x")
    db.add(other)
    db.flush()
    return other


def log(client, slot="breakfast", day=DAY, **what):
    return client.post("/api/log", json={"day": day, "slot": slot, **what})


def day_log(client, day=DAY):
    response = client.get("/api/log", params={"day": day})
    assert response.status_code == 200, response.text
    return response.json()


# ---------- adding ----------


def test_log_food_in_grams(client, egg_id):
    # Purpose: an entry is saved and its macros are per-100 g × grams / 100.
    response = log(client, food_item_id=egg_id, amount_g=200)

    assert response.status_code == 201
    body = response.json()
    assert body["slot"] == "breakfast"
    assert body["day"] == DAY
    assert body["food_item"]["name"] == "egg"
    assert body["macros"]["kcal"] == pytest.approx(286)


def test_log_food_in_servings(client, egg_id):
    # Purpose: "3 eggs" is 3 × one serving (50 g = 71.5 kcal).
    response = log(client, food_item_id=egg_id, servings=3)

    assert response.status_code == 201
    assert response.json()["macros"]["kcal"] == pytest.approx(214.5)


def test_log_recipe_in_portions(client, soup_id):
    # Purpose: a recipe entry is portions × the recipe's per-portion macros (169).
    response = log(client, slot="lunch", recipe_id=soup_id, servings=1.5)

    assert response.status_code == 201
    body = response.json()
    assert body["recipe"]["name"] == "soup"
    assert body["macros"]["kcal"] == pytest.approx(253.5)


def test_log_shared_food(client, db):
    # Purpose: shared foods (no owner) can be logged.
    shared = FoodItem(name="oats", source="usda", kcal_100g=389, protein_100g=17, carbs_100g=66, fat_100g=7)
    db.add(shared)
    db.flush()

    assert log(client, food_item_id=shared.id, amount_g=40).status_code == 201


@pytest.mark.parametrize(
    "body",
    [
        {"day": DAY, "slot": "brunch", "food_item_id": 1, "amount_g": 100},  # not one of the 4 slots
        {"day": "31/10/2026", "slot": "lunch", "food_item_id": 1, "amount_g": 100},  # not a date
        {"slot": "lunch", "food_item_id": 1, "amount_g": 100},  # no day
        {"day": DAY, "food_item_id": 1, "amount_g": 100},  # no slot
        {"day": DAY, "slot": "lunch", "food_item_id": 1},  # no amount
        {"day": DAY, "slot": "lunch", "food_item_id": 1, "amount_g": 100, "servings": 1},  # both amounts
        {"day": DAY, "slot": "lunch", "recipe_id": 1, "amount_g": 100},  # a recipe in grams
        {"day": DAY, "slot": "lunch", "food_item_id": 1, "recipe_id": 1, "servings": 1},  # both food and recipe
        {"day": DAY, "slot": "lunch", "food_item_id": 1, "amount_g": 0},  # zero
    ],
)
def test_invalid_entry_is_rejected(client, body):
    # Purpose: the shape rules (shared with recipes through check_quantity) reject bad entries.
    assert client.post("/api/log", json=body).status_code == 422


def test_missing_food_is_rejected(client):
    # Purpose: an unknown food id is a clear 422, not a foreign-key crash.
    response = log(client, food_item_id=999999, amount_g=100)

    assert response.status_code == 422
    assert "not found" in response.json()["detail"]


def test_other_users_food_is_rejected(client, db, other_user):
    # Purpose: someone else's private food can't be logged.
    theirs = FoodItem(name="theirs", source="manual", user_id=other_user.id, kcal_100g=1, protein_100g=1, carbs_100g=1, fat_100g=1)
    db.add(theirs)
    db.flush()

    assert log(client, food_item_id=theirs.id, amount_g=100).status_code == 422


def test_servings_without_serving_size_is_rejected(client, rice_id):
    # Purpose: servings mean × serving_g, so a food without one must be logged in grams.
    response = log(client, food_item_id=rice_id, servings=2)

    assert response.status_code == 422
    assert "serving size" in response.json()["detail"]


def test_archived_recipe_cant_be_logged(client, soup_id):
    # Purpose: deleted (archived) recipes don't appear as options for new entries.
    client.delete(f"/api/recipes/{soup_id}")

    assert log(client, recipe_id=soup_id, servings=1).status_code == 422


def test_entry_of_recipe_archived_later_still_counts(client, soup_id):
    # Purpose: archiving keeps old entries correct, which is why recipes are archived, not deleted.
    log(client, slot="dinner", recipe_id=soup_id, servings=1)
    client.delete(f"/api/recipes/{soup_id}")

    assert day_log(client)["total"]["kcal"] == pytest.approx(169)


# ---------- the day and its totals ----------


def test_day_totals(client, egg_id, rice_id, soup_id):
    # Purpose: totals per slot and for the day add up the entries' macros.
    # breakfast: egg 100 g = 143
    # lunch:     rice 150 g = 195, soup 1 portion = 169 -> 364
    # total:     507
    log(client, "breakfast", food_item_id=egg_id, amount_g=100)
    log(client, "lunch", food_item_id=rice_id, amount_g=150)
    log(client, "lunch", recipe_id=soup_id, servings=1)

    body = day_log(client)

    assert body["day"] == DAY
    assert [entry["slot"] for entry in body["entries"]] == ["breakfast", "lunch", "lunch"]  # order added
    slots = body["slot_totals"]
    assert slots["breakfast"]["kcal"] == pytest.approx(143)
    assert slots["lunch"]["kcal"] == pytest.approx(364)
    assert slots["dinner"]["kcal"] == 0
    assert slots["snack"]["kcal"] == 0
    assert body["total"]["kcal"] == pytest.approx(507)
    # protein: egg 12.6 + rice 2.7 × 1.5 + soup (12.6 + 4.05) / 2
    assert body["total"]["protein"] == pytest.approx(12.6 + 4.05 + 8.325)
    assert body["total"]["carbs"] == pytest.approx(0.7 + 42 + 21.35)
    assert body["total"]["fat"] == pytest.approx(9.5 + 0.45 + 4.975)


def test_empty_day_is_all_zeros(client):
    # Purpose: the Today screen always gets all four slots, even with nothing logged.
    body = day_log(client)

    assert body["entries"] == []
    assert set(body["slot_totals"]) == {"breakfast", "lunch", "dinner", "snack"}
    assert body["total"] == {"kcal": 0, "protein": 0, "carbs": 0, "fat": 0}


def test_day_shows_only_that_day(client, egg_id):
    # Purpose: entries of other days aren't counted.
    log(client, day="2026-10-30", food_item_id=egg_id, amount_g=100)
    log(client, day=DAY, food_item_id=egg_id, amount_g=50)

    body = day_log(client)

    assert len(body["entries"]) == 1
    assert body["total"]["kcal"] == pytest.approx(71.5)


def test_day_shows_only_your_entries(client, db, other_user, egg_id):
    # Purpose: other users' entries never appear in your day.
    db.add(LogEntry(user_id=other_user.id, day=date(2026, 10, 31), slot="lunch", food_item_id=egg_id, amount_g=100))
    db.flush()

    assert day_log(client)["entries"] == []


@pytest.mark.parametrize("params", [{}, {"day": "yesterday"}])
def test_day_needs_a_valid_date(client, params):
    # Purpose: the client must say which day (the server doesn't guess the user's time zone).
    assert client.get("/api/log", params=params).status_code == 422


# ---------- the summary for the Progress calendar ----------


def summary(client, start, end):
    return client.get("/api/log/summary", params={"start": start, "end": end})


def test_summary_has_a_total_per_logged_day(client, egg_id, rice_id):
    # Purpose: each day with entries gets its total; days without entries are left out.
    log(client, day="2026-10-29", food_item_id=egg_id, amount_g=100)  # 143
    log(client, day="2026-10-31", food_item_id=egg_id, amount_g=100)  # 143
    log(client, day="2026-10-31", slot="lunch", food_item_id=rice_id, amount_g=150)  # 195

    response = summary(client, "2026-10-01", "2026-10-31")

    assert response.status_code == 200
    days = {item["day"]: item["total"]["kcal"] for item in response.json()}
    assert days == pytest.approx({"2026-10-29": 143, "2026-10-31": 338})


def test_summary_matches_the_day_log(client, egg_id, soup_id):
    # Purpose: the calendar and Today add up the same way (both use DayLog).
    log(client, food_item_id=egg_id, servings=3)
    log(client, slot="dinner", recipe_id=soup_id, servings=1.5)

    (item,) = summary(client, DAY, DAY).json()

    assert item["total"] == day_log(client)["total"]


def test_summary_range_is_inclusive_and_yours_only(client, db, other_user, egg_id):
    # Purpose: start and end days count; days outside, and other users' entries, don't.
    log(client, day="2026-10-01", food_item_id=egg_id, amount_g=100)
    log(client, day="2026-10-31", food_item_id=egg_id, amount_g=100)
    log(client, day="2026-11-01", food_item_id=egg_id, amount_g=100)
    db.add(LogEntry(user_id=other_user.id, day=date(2026, 10, 15), slot="lunch", food_item_id=egg_id, amount_g=100))
    db.flush()

    days = [item["day"] for item in summary(client, "2026-10-01", "2026-10-31").json()]

    assert days == ["2026-10-01", "2026-10-31"]


@pytest.mark.parametrize(
    ("start", "end"),
    [("2026-10-31", "2026-10-01"), ("2026-01-01", "2026-12-31"), ("2026-10-01", "soon")],
)
def test_summary_rejects_bad_ranges(client, start, end):
    # Purpose: backwards, too long (over 62 days) or not-a-date ranges are a 422.
    assert summary(client, start, end).status_code == 422


# ---------- changing ----------


def test_change_amount(client, egg_id):
    # Purpose: PATCH changes the grams, and the macros follow.
    entry_id = log(client, food_item_id=egg_id, amount_g=100).json()["id"]

    response = client.patch(f"/api/log/{entry_id}", json={"amount_g": 200})

    assert response.status_code == 200
    assert response.json()["macros"]["kcal"] == pytest.approx(286)


def test_switch_grams_to_servings(client, egg_id):
    # Purpose: sending servings on an entry in grams switches units (amount_g is cleared).
    entry_id = log(client, food_item_id=egg_id, amount_g=100).json()["id"]

    body = client.patch(f"/api/log/{entry_id}", json={"servings": 2}).json()

    assert body["amount_g"] is None
    assert body["servings"] == 2
    assert body["macros"]["kcal"] == pytest.approx(143)


def test_move_to_another_slot(client, egg_id):
    # Purpose: an entry can move between slots and keeps its amount.
    entry_id = log(client, "breakfast", food_item_id=egg_id, amount_g=100).json()["id"]

    body = client.patch(f"/api/log/{entry_id}", json={"slot": "snack"}).json()

    assert body["slot"] == "snack"
    assert body["amount_g"] == 100


@pytest.mark.parametrize(
    "changes",
    [
        {"slot": None},
        {"slot": "brunch"},
        {"amount_g": 0},
        {"amount_g": 100, "servings": 1},
    ],
)
def test_invalid_change_is_rejected(client, egg_id, changes):
    # Purpose: PATCH follows the same rules as POST.
    entry_id = log(client, food_item_id=egg_id, amount_g=100).json()["id"]

    assert client.patch(f"/api/log/{entry_id}", json=changes).status_code == 422


def test_recipe_entry_cant_switch_to_grams(client, soup_id):
    # Purpose: the merged result is checked: a recipe is always in portions.
    entry_id = log(client, recipe_id=soup_id, servings=1).json()["id"]

    assert client.patch(f"/api/log/{entry_id}", json={"amount_g": 100}).status_code == 422


def test_food_without_serving_size_cant_switch_to_servings(client, rice_id):
    # Purpose: switching to servings needs a serving_g, as when adding.
    entry_id = log(client, food_item_id=rice_id, amount_g=100).json()["id"]

    assert client.patch(f"/api/log/{entry_id}", json={"servings": 2}).status_code == 422


# ---------- deleting, and other users ----------


def test_delete_entry(client, egg_id):
    # Purpose: a deleted entry is gone and no longer counted.
    entry_id = log(client, food_item_id=egg_id, amount_g=100).json()["id"]

    assert client.delete(f"/api/log/{entry_id}").status_code == 204
    assert day_log(client)["entries"] == []
    assert client.delete(f"/api/log/{entry_id}").status_code == 404


def test_other_users_entry_is_not_found(client, db, other_user, egg_id):
    # Purpose: you can't change or delete someone else's entry.
    theirs = LogEntry(user_id=other_user.id, day=date(2026, 10, 31), slot="lunch", food_item_id=egg_id, amount_g=100)
    db.add(theirs)
    db.flush()

    assert client.patch(f"/api/log/{theirs.id}", json={"amount_g": 1}).status_code == 404
    assert client.delete(f"/api/log/{theirs.id}").status_code == 404


def test_logged_food_cant_be_deleted(client, egg_id):
    # Purpose: a food used in a logged day can't be deleted, so past days never break.
    log(client, food_item_id=egg_id, amount_g=100)

    assert client.delete(f"/api/foods/{egg_id}").status_code == 409


def test_serving_size_used_by_log_cant_be_cleared(client, egg_id):
    # Purpose: entries in servings need serving_g, so it can't be cleared while they exist.
    log(client, food_item_id=egg_id, servings=2)

    assert client.patch(f"/api/foods/{egg_id}", json={"serving_g": None}).status_code == 409


# ---------- last amount (the picker's suggestion) ----------


def last_amount(client, food_id):
    response = client.get(f"/api/foods/{food_id}/last-amount")
    assert response.status_code == 200, response.text
    return response.json()


def test_last_amount_is_null_when_never_logged(client, egg_id):
    # Purpose: no history is a normal answer (nothing to suggest), not an error.
    assert last_amount(client, egg_id) is None


def test_last_amount_is_from_the_latest_day_not_the_latest_added(client, egg_id):
    # Purpose: logging yesterday's dinner today must not beat today's breakfast.
    log(client, day="2026-10-31", food_item_id=egg_id, servings=2)
    log(client, day="2026-10-30", food_item_id=egg_id, amount_g=80)

    entry = last_amount(client, egg_id)
    assert (entry["day"], entry["servings"], entry["amount_g"]) == ("2026-10-31", 2, None)


def test_last_amount_on_the_same_day_is_the_one_added_last(client, egg_id):
    # Purpose: the id tie-break; two eggs at breakfast, then 3 at dinner -> suggest 3.
    log(client, food_item_id=egg_id, servings=2)
    log(client, slot="dinner", food_item_id=egg_id, servings=3)

    assert last_amount(client, egg_id)["servings"] == 3


def test_last_amount_ignores_other_users_and_other_foods(client, db, other_user, egg_id, rice_id):
    # Purpose: only your own log of this food counts; someone else's amounts never leak.
    db.add(LogEntry(user_id=other_user.id, day=date(2026, 11, 1), slot="lunch", food_item_id=egg_id, amount_g=300))
    db.flush()
    log(client, food_item_id=rice_id, amount_g=150)

    assert last_amount(client, egg_id) is None


def test_last_amount_works_for_shared_foods(client, db):
    # Purpose: shared foods are logged too, so they get a suggestion like your own.
    shared = FoodItem(name="oats", source="usda", kcal_100g=389, protein_100g=17, carbs_100g=66, fat_100g=7)
    db.add(shared)
    db.flush()
    log(client, food_item_id=shared.id, amount_g=40)

    assert last_amount(client, shared.id)["amount_g"] == 40


def test_last_amount_of_unknown_food_is_null(client):
    # Purpose: your choice: no 404, an unknown or foreign food just has nothing to suggest.
    assert last_amount(client, 999999) is None


def test_last_amount_needs_login(anon_client):
    # Purpose: like every log endpoint, it requires a token. (No egg_id fixture: it uses the
    # logged-in client, whose login would then apply to anon_client too.)
    assert anon_client.get("/api/foods/1/last-amount").status_code == 401
