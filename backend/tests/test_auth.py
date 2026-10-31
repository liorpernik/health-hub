from datetime import datetime, timedelta, timezone

import jwt
import pytest

from auth import ALGORITHM, SECRET_KEY, create_access_token
from models import AppUser

EMAIL = "lior@example.com"
USERNAME = "lior"
PASSWORD = "correct horse"


def register(client, email=EMAIL, username=USERNAME, password=PASSWORD):
    return client.post("/api/auth/register", json={"email": email, "username": username, "password": password})


def login(client, email=EMAIL, password=PASSWORD):
    # A form, not JSON: that's what OAuth2 (and /docs "Authorize") sends.
    # Its field is called "username" but takes an email or a username.
    return client.post("/api/auth/token", data={"username": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def token(anon_client):
    register(anon_client)
    return login(anon_client).json()["access_token"]


# ---------- register ----------


def test_register(anon_client, db):
    # Purpose: a new account is saved with a lowercased email and username and a hashed password, never returned.
    response = register(anon_client, email="Lior@Example.com", username="Lior")

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "lior@example.com"
    assert body["username"] == "lior"
    assert "password" not in body and "password_hash" not in body
    stored = db.get(AppUser, body["id"])
    assert stored.password_hash.startswith("$argon2")
    assert PASSWORD not in stored.password_hash


def test_register_duplicate_email_is_conflict(anon_client):
    # Purpose: one account per email, whatever the capital letters, and the message says which field.
    register(anon_client)

    response = register(anon_client, email="LIOR@example.com", username="someone_else")

    assert response.status_code == 409
    assert response.json()["detail"] == "Email already registered"


def test_register_duplicate_username_is_conflict(anon_client):
    # Purpose: one account per username, whatever the capital letters, and the message says which field.
    register(anon_client)

    response = register(anon_client, email="other@example.com", username="LIOR")

    assert response.status_code == 409
    assert response.json()["detail"] == "Username taken"


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "username": USERNAME, "password": PASSWORD},
        {"email": EMAIL, "username": USERNAME, "password": "short"},
        {"email": EMAIL, "username": "ab", "password": PASSWORD},  # too short
        {"email": EMAIL, "username": "a" * 31, "password": PASSWORD},  # too long
        {"email": EMAIL, "username": "li or", "password": PASSWORD},  # space
        {"email": EMAIL, "username": "lior@home", "password": PASSWORD},  # @ would look like an email
        {"email": EMAIL, "username": "ליאור", "password": PASSWORD},  # only a-z
        {"email": EMAIL, "username": 5, "password": PASSWORD},  # not text
        {"email": EMAIL, "password": PASSWORD},
        {"username": USERNAME, "password": PASSWORD},
    ],
)
def test_register_invalid_input_is_rejected(anon_client, body):
    # Purpose: bad emails, short passwords and missing fields are 422, never a saved account.
    assert anon_client.post("/api/auth/register", json=body).status_code == 422


def test_register_keeps_spaces_in_password(anon_client):
    # Purpose: the password is stored exactly as typed, so the same typing logs in.
    register(anon_client, password="  spaced out  ")

    assert login(anon_client, password="  spaced out  ").status_code == 200
    assert login(anon_client, password="spaced out").status_code == 401


# ---------- login ----------


def test_login_returns_bearer_token(anon_client):
    # Purpose: right email and password give an OAuth2 token response.
    register(anon_client)

    response = login(anon_client)

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"].count(".") == 2  # header.payload.signature


def test_login_email_is_case_insensitive(anon_client):
    # Purpose: you can log in with the email typed in any case.
    register(anon_client)

    assert login(anon_client, email="LIOR@Example.COM").status_code == 200


def test_login_with_username(anon_client):
    # Purpose: the username works instead of the email, in any case.
    register(anon_client)

    assert login(anon_client, email="lior").status_code == 200
    assert login(anon_client, email="Lior").status_code == 200


def test_login_with_unknown_username_looks_like_wrong_password(anon_client):
    # Purpose: usernames can't be probed either.
    register(anon_client)

    unknown = login(anon_client, email="nobody")
    wrong_password = login(anon_client, email="lior", password="wrong password")

    assert unknown.status_code == wrong_password.status_code == 401
    assert unknown.json() == wrong_password.json()


def test_wrong_password_and_unknown_email_look_the_same(anon_client):
    # Purpose: nobody can find out which emails have accounts.
    register(anon_client)

    wrong_password = login(anon_client, password="wrong password")
    unknown_email = login(anon_client, email="nobody@example.com")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert wrong_password.headers["WWW-Authenticate"] == "Bearer"


def test_login_with_short_password_still_checks_it(anon_client):
    # Purpose: login only compares passwords; registration rules (min 8) don't apply to it.
    register(anon_client)

    assert login(anon_client, password="x").status_code == 401


# ---------- the token on requests ----------


def test_me_with_token(anon_client, token):
    # Purpose: the token from login identifies the user on later requests.
    response = anon_client.get("/api/auth/me", headers=bearer(token))

    assert response.status_code == 200
    assert response.json()["email"] == EMAIL


def test_me_without_token_is_unauthorized(anon_client):
    # Purpose: no Authorization header means not logged in.
    assert anon_client.get("/api/auth/me").status_code == 401


def test_garbage_token_is_unauthorized(anon_client):
    # Purpose: a string that isn't a JWT is rejected, not a crash.
    response = anon_client.get("/api/auth/me", headers=bearer("not-a-token"))

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_token_signed_with_another_key_is_unauthorized(anon_client, token):
    # Purpose: only tokens signed with our SECRET_KEY are trusted.
    user_id = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])["sub"]
    forged = jwt.encode(
        {"sub": user_id, "exp": datetime.now(timezone.utc) + timedelta(days=1)}, "x" * 32, algorithm=ALGORITHM
    )

    assert anon_client.get("/api/auth/me", headers=bearer(forged)).status_code == 401


def test_expired_token_is_unauthorized(anon_client, token):
    # Purpose: a token stops working after exp.
    user_id = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])["sub"]
    expired = jwt.encode(
        {"sub": user_id, "exp": datetime.now(timezone.utc) - timedelta(seconds=1)}, SECRET_KEY, algorithm=ALGORITHM
    )

    response = anon_client.get("/api/auth/me", headers=bearer(expired))

    assert response.status_code == 401
    assert response.json()["detail"] == "Token has expired"


@pytest.mark.parametrize("claims", [{"sub": "1"}, {"exp": datetime.now(timezone.utc) + timedelta(days=1)}])
def test_token_missing_a_claim_is_unauthorized(anon_client, claims):
    # Purpose: tokens must have both sub (who) and exp (until when); 401, not 500.
    incomplete = jwt.encode(claims, SECRET_KEY, algorithm=ALGORITHM)

    assert anon_client.get("/api/auth/me", headers=bearer(incomplete)).status_code == 401


def test_token_of_deleted_user_is_unauthorized(anon_client):
    # Purpose: a correctly signed token for a user that no longer exists isn't a login.
    response = anon_client.get("/api/auth/me", headers=bearer(create_access_token(999999)))

    assert response.status_code == 401


def test_food_endpoints_need_a_token(anon_client, token):
    # Purpose: data endpoints are protected through CurrentUserId, and work with a token.
    assert anon_client.get("/api/foods").status_code == 401
    assert anon_client.get("/api/recipes").status_code == 401
    assert anon_client.get("/api/foods", headers=bearer(token)).status_code == 200


def test_each_user_sees_only_their_own_foods(anon_client):
    # Purpose: with real tokens, two accounts don't see each other's private foods.
    register(anon_client, email="a@example.com", username="user_a")
    register(anon_client, email="b@example.com", username="user_b")
    token_a = login(anon_client, email="a@example.com").json()["access_token"]
    token_b = login(anon_client, email="b@example.com").json()["access_token"]
    food = {"name": "secret soup", "kcal_100g": 50, "protein_100g": 2, "carbs_100g": 5, "fat_100g": 1}
    anon_client.post("/api/foods", json=food, headers=bearer(token_a))

    assert [f["name"] for f in anon_client.get("/api/foods", headers=bearer(token_a)).json()] == ["secret soup"]
    assert anon_client.get("/api/foods", headers=bearer(token_b)).json() == []
