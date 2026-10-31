import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

from auth import get_current_user_id
from db import get_db
from main import app
from models import AppUser

TEST_DATABASE_URL = make_url(os.environ["TEST_DATABASE_URL"])


@pytest.fixture(scope="session")
def engine():
    # CREATE DATABASE can't run inside a transaction, so connect to the default
    # "postgres" database in autocommit mode to create the test database once.
    admin = create_engine(TEST_DATABASE_URL.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": TEST_DATABASE_URL.database},
        )
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{TEST_DATABASE_URL.database}"'))
    admin.dispose()

    # Build the schema with the same migrations as the real database.
    alembic_cfg = Config(Path(__file__).parent.parent / "alembic.ini")
    url = TEST_DATABASE_URL.render_as_string(hide_password=False)
    alembic_cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine):
    # Each test runs inside one transaction that is rolled back afterwards, so
    # every test starts from empty tables. "create_savepoint" turns the
    # endpoints' db.commit() into a savepoint inside that transaction.
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        yield session
        session.close()
        transaction.rollback()


@pytest.fixture
def user(db):
    user = AppUser(email="test@example.com", username="test_user", password_hash="x")
    db.add(user)
    db.flush()  # sends the INSERT so user.id is set, without committing
    return user


@pytest.fixture
def client(db, user):
    # Logged in as `user` without a token: skips auth so other tests stay short.
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: user.id
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def anon_client(db):
    # Not logged in, and the real token check runs: for testing auth itself.
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()
