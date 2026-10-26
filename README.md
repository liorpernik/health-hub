# Health Hub

A personal health web app for daily use on a phone: food logging with macros,
saved meals, barcode scanning, and later a workout routine.

**Stack:** FastAPI · SQLAlchemy 2.0 · Alembic · PostgreSQL 17 · React + Vite + TypeScript · Docker Compose

## Status

| Feature | State |
|---|---|
| Docker Compose setup (db, backend, frontend) | done |
| Database schema + first Alembic migration (all tables) | done |
| Add, list and edit your foods (API + frontend) | done |
| Tab bar (Today, Meals, Foods) | done; Today and Meals are placeholders |
| Build a meal, log a meal, today's totals | planned |
| Login | planned (until then, every food belongs to user 1) |
| Barcode scanning (OpenFoodFacts) | planned |

## Run with Docker (recommended)

```powershell
cp .env.example .env                # first time only; then set a real POSTGRES_PASSWORD
docker compose up -d --build        # starts db, backend and frontend
docker compose exec backend alembic upgrade head    # create/update the tables
```

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| API docs (try the endpoints) | http://localhost:8000/docs |
| Postgres | localhost:5432 (user, password and db name from `.env`) |

Code changes reload automatically (`backend/` and `frontend/` are mounted into
the containers). Rebuild with `--build` only after changing `requirements.txt`
or `package.json`.

**First run only:** until login exists, the API saves foods as user 1, so that
user must exist:

```powershell
docker compose exec db psql -U healthhub -d healthhub -c "INSERT INTO app_user (email, password_hash) VALUES ('you@example.com', 'not-set-yet');"
```

Stop with `docker compose down`. `docker compose down -v` also deletes the
database volume, and all data with it.

## API

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/hello` | – | `{"message": ...}` |
| POST | `/api/foods` | `FoodItemCreate` | `FoodItemOut`, 201 |
| GET | `/api/foods` | – | `list[FoodItemOut]`: your own foods, by name |
| PATCH | `/api/foods/{id}` | `FoodItemUpdate` (only changed fields) | `FoodItemOut`; 404 if missing or not yours |

Design decisions and their reasons are in [docs/decisions.md](docs/decisions.md).

Schemas are in [backend/schemas.py](backend/schemas.py); the full, interactive
reference is at `/docs`.

## Database and migrations

The data model is in [docs/schema.sql](docs/schema.sql), and the SQLAlchemy
models in [backend/models.py](backend/models.py) follow it. Tables are created
and changed only through Alembic migrations in `backend/migrations/versions/`.

```powershell
# after changing models.py:
docker compose exec backend alembic revision --autogenerate -m "describe the change"
# read the generated file, then:
docker compose exec backend alembic upgrade head
```

Autogenerate does not detect changes to CHECK constraints; write those
migrations by hand.

Open a SQL prompt: `docker compose exec db psql -U healthhub -d healthhub`

## Tests

```powershell
docker compose exec backend pytest
```

## Run without Docker

Postgres still runs in Docker; the backend and frontend run on your machine.

```powershell
docker compose up -d db

cd backend
python -m venv .venv                # first time only
.\.venv\Scripts\Activate.ps1        # every new terminal
pip install -r requirements.txt     # first time / when deps change
$env:DATABASE_URL = "postgresql+psycopg://<user>:<password>@localhost:5432/<db>"
fastapi dev main.py                 # http://127.0.0.1:8000

cd frontend
npm install                         # first time / when deps change
npm run dev                         # http://localhost:5173, proxies /api to :8000
```

Stop the Docker `backend` and `frontend` first (`docker compose stop backend frontend`),
since they use the same ports.

## Updating backend dependencies

```powershell
cd backend
pip install <package>
pip freeze | Set-Content -Encoding ascii requirements.txt
docker compose up -d --build backend
```

Use `Set-Content -Encoding ascii`: in Windows PowerShell, `>` writes UTF-16,
which pip and git handle badly.
