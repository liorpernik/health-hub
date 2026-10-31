from datetime import date

import pytest

from models import AppUser, WeightEntry


def me(client):
    return client.get("/api/auth/me").json()


def patch_me(client, changes):
    return client.patch("/api/auth/me", json=changes)


# ---------- targets, with the kcal target calculated ----------


def test_new_account_has_no_targets(client):
    # Purpose: targets start empty ("not set"), not as zeros, so no kcal target either.
    body = me(client)

    assert (body["protein_target"], body["carbs_target"], body["fat_target"], body["kcal_target"]) == (None, None, None, None)


def test_kcal_target_is_calculated(client):
    # Purpose: kcal = protein × 4 + carbs × 4 + fat × 9; 150 × 4 + 200 × 4 + 70 × 9 = 2030.
    body = patch_me(client, {"protein_target": 150, "carbs_target": 200, "fat_target": 70}).json()

    assert body["kcal_target"] == 2030
    assert me(client)["kcal_target"] == 2030


def test_kcal_target_needs_all_three_macros(client):
    # Purpose: with a macro target missing, a kcal target would be misleadingly low, so there is none.
    body = patch_me(client, {"protein_target": 150, "carbs_target": 200}).json()

    assert body["kcal_target"] is None


def test_kcal_target_follows_the_macros(client):
    # Purpose: it's never stored, so changing a macro target changes it right away.
    patch_me(client, {"protein_target": 150, "carbs_target": 200, "fat_target": 70})

    assert patch_me(client, {"fat_target": 80}).json()["kcal_target"] == 2120


def test_kcal_target_cant_be_sent(client):
    # Purpose: it's calculated; sending it is a clear 422 instead of being silently ignored.
    assert patch_me(client, {"kcal_target": 2000}).status_code == 422


def test_patch_changes_only_what_was_sent(client):
    # Purpose: fields left out keep their values.
    patch_me(client, {"protein_target": 150, "height_cm": 180})

    body = patch_me(client, {"fat_target": 70}).json()

    assert (body["protein_target"], body["fat_target"], body["height_cm"]) == (150, 70, 180)


def test_clear_a_target(client):
    # Purpose: sending null removes a target (and with it the kcal target).
    patch_me(client, {"protein_target": 150, "carbs_target": 200, "fat_target": 70})

    body = patch_me(client, {"fat_target": None}).json()

    assert body["fat_target"] is None
    assert body["kcal_target"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"protein_target": -1},
        {"protein_target": 5000},
        {"carbs_target": 1.5},
        {"fat_target": "lots"},
        {"height_cm": 0},
        {"height_cm": 400},
        {"units": "furlongs"},
        {"units": None},
        {"email": None},
        {"email": "not-an-email"},
        {"username": "new_name"},  # chosen once, at registration
    ],
)
def test_invalid_profile_changes_are_rejected(client, changes):
    # Purpose: bad values are a 422 and nothing is saved.
    assert patch_me(client, changes).status_code == 422


# ---------- body and units ----------


def test_set_height_and_units(client):
    # Purpose: height is stored in cm with one decimal; units only change how things are shown.
    body = patch_me(client, {"height_cm": 178.5, "units": "imperial"}).json()

    assert body["height_cm"] == 178.5
    assert body["units"] == "imperial"


def test_units_default_to_metric(client):
    assert me(client)["units"] == "metric"


# ---------- account ----------


def test_change_email(client):
    # Purpose: the email can change, stored lowercase like at registration.
    assert patch_me(client, {"email": "New@Example.com"}).json()["email"] == "new@example.com"


def test_keeping_your_own_email_is_fine(client, user):
    # Purpose: sending your current email isn't a "taken" conflict with yourself.
    assert patch_me(client, {"email": user.email}).status_code == 200


def test_taken_email_is_conflict(client, db):
    # Purpose: another account's email can't be taken over.
    db.add(AppUser(email="taken@example.com", username="taken", password_hash="x"))
    db.flush()

    response = patch_me(client, {"email": "TAKEN@example.com"})

    assert (response.status_code, response.json()["detail"]) == (409, "Email already registered")


# ---------- password (needs the real login flow, so anon_client + tokens) ----------


def register_and_login(anon_client, password="old password"):
    anon_client.post("/api/auth/register", json={"email": "p@example.com", "username": "pw_user", "password": password})
    token = anon_client.post("/api/auth/token", data={"username": "pw_user", "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_change_password(anon_client):
    # Purpose: after a change, the new password logs in and the old one doesn't.
    headers = register_and_login(anon_client)

    response = anon_client.post(
        "/api/auth/password", json={"current_password": "old password", "new_password": "new password"}, headers=headers
    )

    assert response.status_code == 204
    assert anon_client.post("/api/auth/token", data={"username": "pw_user", "password": "new password"}).status_code == 200
    assert anon_client.post("/api/auth/token", data={"username": "pw_user", "password": "old password"}).status_code == 401


def test_change_password_needs_the_current_one(anon_client):
    # Purpose: a token alone (maybe stolen) can't change the password.
    headers = register_and_login(anon_client)

    response = anon_client.post(
        "/api/auth/password", json={"current_password": "wrong guess", "new_password": "new password"}, headers=headers
    )

    assert response.status_code == 403
    assert anon_client.post("/api/auth/token", data={"username": "pw_user", "password": "old password"}).status_code == 200


def test_new_password_must_be_long_enough(anon_client):
    # Purpose: the same minimum as registration.
    headers = register_and_login(anon_client)

    response = anon_client.post(
        "/api/auth/password", json={"current_password": "old password", "new_password": "short"}, headers=headers
    )

    assert response.status_code == 422


def test_settings_need_a_login(anon_client):
    # Purpose: none of this works without a token.
    assert anon_client.patch("/api/auth/me", json={"protein_target": 1}).status_code == 401
    assert anon_client.post("/api/auth/password", json={"current_password": "a", "new_password": "bbbbbbbb"}).status_code == 401
    assert anon_client.get("/api/weight").status_code == 401


# ---------- weight history ----------


def test_save_weight(client):
    # Purpose: a weight is saved for a day, rounded to 0.1 kg by the database.
    response = client.put("/api/weight", json={"day": "2026-10-31", "weight_kg": 72.5747})

    assert response.status_code == 200
    assert response.json()["weight_kg"] == 72.6


def test_same_day_replaces_the_weight(client):
    # Purpose: one weight per day; weighing again that day updates it instead of adding a second.
    first = client.put("/api/weight", json={"day": "2026-10-31", "weight_kg": 73}).json()
    second = client.put("/api/weight", json={"day": "2026-10-31", "weight_kg": 72.4}).json()

    assert second["id"] == first["id"]
    assert [entry["weight_kg"] for entry in client.get("/api/weight").json()] == [72.4]


def test_weight_history_is_newest_first(client):
    # Purpose: the latest weight is first, for Settings to show it.
    client.put("/api/weight", json={"day": "2026-10-29", "weight_kg": 73})
    client.put("/api/weight", json={"day": "2026-10-31", "weight_kg": 72})
    client.put("/api/weight", json={"day": "2026-10-30", "weight_kg": 72.5})

    days = [entry["day"] for entry in client.get("/api/weight").json()]

    assert days == ["2026-10-31", "2026-10-30", "2026-10-29"]


@pytest.mark.parametrize("body", [{"day": "2026-10-31", "weight_kg": 0}, {"day": "2026-10-31", "weight_kg": 600}, {"weight_kg": 70}])
def test_invalid_weight_is_rejected(client, body):
    assert client.put("/api/weight", json=body).status_code == 422


def test_delete_weight(client):
    # Purpose: a wrong entry can be removed.
    entry_id = client.put("/api/weight", json={"day": "2026-10-31", "weight_kg": 72}).json()["id"]

    assert client.delete(f"/api/weight/{entry_id}").status_code == 204
    assert client.get("/api/weight").json() == []


def test_other_users_weight_is_private(client, db):
    # Purpose: you never see or delete someone else's weight.
    other = AppUser(email="w@example.com", username="weigher", password_hash="x")
    db.add(other)
    db.flush()
    theirs = WeightEntry(user_id=other.id, day=date(2026, 10, 31), weight_kg=80)
    db.add(theirs)
    db.flush()

    assert client.get("/api/weight").json() == []
    assert client.delete(f"/api/weight/{theirs.id}").status_code == 404
