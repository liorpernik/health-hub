# Health Hub

A personal health web app for daily use on a phone: log food and macros, plan a workout
routine, and get help from two AI assistants, one that suggests meals and one that builds the
routine with you.

**Stack:** FastAPI · SQLAlchemy 2.0 · Alembic · PostgreSQL 17 · React + Vite + TypeScript · Docker Compose

## Screenshots

| Today | Meal assistant | Workout assistant | Exercise |
|---|---|---|---|
| <img src="docs/screenshots/today.png" width="200" alt="Today: calorie and macro rings, meal tabs and the foods logged to dinner"> | <img src="docs/screenshots/meal-assistant.png" width="200" alt="The meal assistant: a Hebrew breakfast request and the suggested meal card with a Log button"> | <img src="docs/screenshots/workout-assistant.png" width="200" alt="The workout assistant: a request and the routine card with Changes A and New labels"> | <img src="docs/screenshots/workout-exercise.png" width="200" alt="An exercise's photo, muscles and how-to steps"> |

## Features

- **Food log:** log foods and recipes to breakfast, lunch, dinner or snack, with totals per meal
  and day. The picker suggests the amount you logged last time.
- **Foods:** your own plus ~2,800 shared Israeli foods (Tzameret). Search matches every word and
  ranks the foods you log most first. OpenFoodFacts search by name, barcode scanning (camera or
  typed), and an AI that reads a nutrition label photo into the "Add a food" form.
- **Recipes:** built from foods and other recipes, with macros per portion.
- **Targets and progress:** daily protein, carbs and fat targets (calories calculated) shown as
  rings; a weight chart and a month calendar with each day's rings.
- **Meal assistant:** a chat that suggests a meal from the food database fitting what's left of the
  day. Ask for changes, adjust the grams, log it.
- **Workouts:** routines (A/B…) with sets × rep ranges, from an 876-exercise library with photos,
  steps and replacement suggestions.
- **Workout assistant:** a chat that asks about your goal and builds or changes the whole routine
  with you, until you save it.
- **Accounts and settings:** register and log in (JWT), units (kg/cm or lb/in), theme, weight history.
- **Under the hood:** Docker Compose, Alembic migrations, HTTPS dev server (so the camera works on a
  phone), and tests run by GitHub Actions on every push.

## Run with Docker

```powershell
cp .env.example .env                # first time only; set POSTGRES_PASSWORD, SECRET_KEY and ANTHROPIC_API_KEY
docker compose up -d --build        # starts db, backend and frontend
docker compose exec backend alembic upgrade head    # create/update the tables
docker compose exec backend python import_tzameret.py     # first time: the shared foods
docker compose exec backend python import_exercises.py    # first time: the exercise library
```

`ANTHROPIC_API_KEY` is needed only for the AI features (label photo, both assistants); the rest
of the app works without it.

| Service | URL |
|---|---|
| Frontend | https://localhost:5173 |
| API docs (try the endpoints) | http://localhost:8000/docs |
| Postgres | localhost:5432 (user, password and db name from `.env`) |

Code changes reload automatically (`backend/` and `frontend/` are mounted into
the containers). Rebuild with `--build` only after changing `requirements.txt`
or `package.json`.

Open the frontend and use **Create account**; everything you add belongs to
that account.

**HTTPS and the phone.** The dev server uses https with a self-signed
certificate (`@vitejs/plugin-basic-ssl`), because phones allow the camera
(barcode scanning) only on https pages. Each browser warns once that the
connection is not private: choose *Advanced → Proceed* (Chrome) or *Show
details → visit this website* (Safari). To use the app on your phone, connect
it to the same Wi-Fi and open `https://<your PC's IP>:5173` (find the IP with
`ipconfig`, "IPv4 Address").

Stop with `docker compose down`. `docker compose down -v` also deletes the
database volume, and all data with it.

## API

Every endpoint except `register` and `token` needs the header
`Authorization: Bearer <access_token>`; without a valid one it returns 401.
In `/docs`, click **Authorize** and log in to try them.

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/auth/register` | `UserCreate` (email, username, password) | `UserOut`, 201; 409 if the email or username is taken |
| POST | `/api/auth/token` | form: `username` (username or email), `password` | `{"access_token", "token_type": "bearer"}`; 401 if wrong |
| GET | `/api/auth/me` | – | `UserOut`: who you are, targets (`kcal_target` calculated as protein×4 + carbs×4 + fat×9), height, units |
| PATCH | `/api/auth/me` | `ProfileUpdate` (macro targets, height, units, email; targets can be changed but not cleared; `null` clears the height; the username is fixed) | `UserOut`; 409 if the email is taken |
| POST | `/api/auth/password` | `PasswordChange` (current + new password) | 204; 403 if the current password is wrong |
| GET | `/api/weight` | – | `list[WeightEntryOut]`: your weight history, newest first |
| PUT | `/api/weight` | `WeightEntryIn` (day, weight_kg) | `WeightEntryOut`; one per day, so the same day replaces it |
| DELETE | `/api/weight/{id}` | – | 204 |
| POST | `/api/log` | `LogEntryIn` (day, slot, and a food or recipe with its amount) | `LogEntryOut` with its `macros`, 201 |
| GET | `/api/log?day=YYYY-MM-DD` | – | `DayLog`: that day's entries, `slot_totals` and `total` |
| GET | `/api/log/summary?start=…&end=…` | – | `list[DaySummary]`: each logged day's total (at most 62 days), for the Progress calendar |
| PATCH | `/api/log/{id}` | `LogEntryUpdate` (slot and/or amount) | `LogEntryOut` |
| DELETE | `/api/log/{id}` | – | 204; also deletes its recipe if that was archived and nothing else uses it |
| POST | `/api/foods` | `FoodItemCreate` | `FoodItemOut`, 201 |
| GET | `/api/foods` | – | `list[FoodItemOut]`: your own foods, by name |
| GET | `/api/foods/search?query=` | – | `list[FoodItemOut]`: yours + shared whose name contains every word of `query`; yours first, then the ones you log most, then names starting with the first word, then shorter names; at most 20 |
| POST | `/api/foods/barcode/{barcode}` | – | `FoodItemOut`: yours, else the shared one, else fetched from OpenFoodFacts and saved as shared; 404 unknown, 422 no nutrition facts (`detail.draft` has name, brand, serving), 502 OpenFoodFacts down |
| GET | `/api/foods/{id}/last-amount` | – | `LogEntryOut` or `null`: your newest log entry of this food (latest day, then latest added), to suggest the same amount |
| GET | `/api/foods/openfoodfacts?query=` | – | `list[OpenFoodFactsProduct]` (barcode, name, brand): OpenFoodFacts products sold in Israel, at most 20; nothing saved; 502 when it's down or rate-limiting |
| POST | `/api/foods/label-scan` | form upload `photo` (JPEG/PNG/WebP, at most 5 MB) | `LabelDraft`: the label read by Claude (Haiku), macros per 100 g (per-serving labels converted), name often ""; nothing saved; 415 not a photo, 413 too big, 422 unreadable or impossible numbers, 502 the AI is down |
| PATCH | `/api/foods/{id}` | `FoodItemUpdate` (only changed fields) | `FoodItemOut`; 404 if missing or not yours |
| DELETE | `/api/foods/{id}` | – | 204; 409 if a recipe or a logged day uses it |
| GET | `/api/recipes` | – | `list[RecipeOut]`: your recipes, not deleted |
| GET | `/api/recipes/{id}` | – | `RecipeOut` (deleted ones too, for old logs) |
| POST | `/api/recipes` | `RecipeCreate` | `RecipeOut`, 201 |
| PATCH | `/api/recipes/{id}` | `RecipeUpdate` (`components` replaces the whole list) | `RecipeOut` |
| DELETE | `/api/recipes/{id}` | – | 204; archives it (`archived_at`) if a log entry or another recipe uses it, otherwise deletes it |
| GET | `/api/exercises/search?query=&muscle=` | – | `list[ExerciseOut]`, at most 50; needs `query`, `muscle` or both (422 otherwise). With `query`: every word matches, names starting with the first word first, then shorter names. With only `muscle`: strength first, then compound, then by name |
| GET | `/api/exercises/{id}` | – | `ExerciseOut`: muscles, mechanic, equipment, instructions (one step per line), `images` (paths in free-exercise-db), category |
| GET | `/api/exercises/{id}/replacements` | – | `list[ExerciseOut]`, at most 15: same muscle and category, not itself; same mechanic first, then sharing a secondary muscle, then by name |
| GET | `/api/workouts` | – | `list[WorkoutOut]`: your workouts in creation order, each with its exercises in order |
| GET | `/api/workouts/{id}` | – | `WorkoutOut`; 404 if missing or not yours |
| POST | `/api/workouts` | `WorkoutCreate` (name, exercises) | `WorkoutOut`, 201; 409 if you have a workout with that name |
| PATCH | `/api/workouts/{id}` | `WorkoutUpdate` (name and/or `exercises`, which replaces the whole list) | `WorkoutOut`; 409 if the new name is taken |
| DELETE | `/api/workouts/{id}` | – | 204; deletes it and its lines |
| POST | `/api/assistant/meal` | `MealRequest` (request, day, optional slot; for a change also `previous` and `feedback`, at most 5, oldest first) | `MealSuggestion` (text, items with name, grams and per-100 g macros, total `macros`); nothing logged. 422 for a bad body, no answer, or more than 10 rounds of tool calls; 502 the AI is down |
| POST | `/api/assistant/workout` | `WorkoutChatReq` (`turns`: every message so far, `{role, text}`, at most 30, starting and ending with the user; optional `draft`: the routine on screen, in `RoutineIn`'s shape, so each line has `exercise_id`, not the reply's `exercise` object) | `WorkoutChatReply` (`text`; `draft` with exercise names, or `null` if unchanged); nothing saved. 404/409/422 for a draft that no longer fits the database (Claude isn't called); 422 for a bad body, no answer, or more than 10 rounds of tool calls; 502 the AI is down |

**Recipe rules** (422 when broken):
- At least 2 components. Each is a food in grams (`amount_g`) or servings
  (`servings` × the food's `serving_g`), or another recipe in portions (`servings`).
- Servings of a food need a `serving_g`; it can't be cleared while used that way (409).
- Recipes nest one level only: a recipe inside another can contain only foods.

**Workout rules** (422 when broken):
- 1 to 20 exercises, each at most once. Each line is `exercise_id`, `sets`
  (1–20), `min_reps` and `max_reps` (1–100, max ≥ min; equal for a fixed count).
- The order of `exercises` is the order of the workout: the backend numbers the
  lines 1..n (`position`); clients don't send positions.
- Names are unique per user and case-sensitive ("A" and "a" are different).

**Meal assistant** ([backend/assistant.py](backend/assistant.py)): Claude
(`claude-haiku-5-5`) runs in a tool-calling loop over the app's own services:
`get_remaining_macros`, `get_frequent_foods`, `search_foods` (in Hebrew, since
the shared foods are), `get_recipes` and `calc_macros`. It answers by calling
`propose_meal`, whose input is validated like any request; the names and
macros on the card come from the database, never from the model. The server
keeps no chat history: each change request resends the request, the last
suggestion and all feedback.

**Workout assistant** ([backend/workout_assistant.py](backend/workout_assistant.py)):
the same kind of loop, as a chat. Its tools are `get_workouts`,
`search_exercises`, `get_replacements`, `get_exercise` and `propose_routine`.
It answers in plain text (a question or an explanation, draft unchanged) or by
calling `propose_routine` with the whole routine, which `check_routine`
validates against the database. The phone keeps the conversation and the draft
and resends them with every message; the server stores nothing. Saving the
routine uses the normal workout endpoints.

**Languages:** both assistants support Hebrew and English only. The code picks
the reply language (`reply_language`) and names it in the message: Hebrew if your
latest message has a Hebrew letter, English if it has an English word; a message
with neither (like "3") keeps the language of the one before. Anything else,
another language included, gets English.

`RecipeOut` includes each component's `macros` (that line's total) and the
recipe's `per_serving` (all lines ÷ `servings_count`), calculated by the backend.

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

## Shared foods

Tzameret (the Ministry of Health food database) is imported with a script; run
it once on a new database, and again to pick up updates. It finds foods by
their Tzameret code, so a second run updates them in place:

```powershell
docker compose exec backend python import_tzameret.py
```

It skips homemade dishes, survey categories, duplicates weighed with skin or
pits, and infant/medical formulas (see `is_wanted`). OpenFoodFacts products are
not imported: each is saved the first time someone scans or picks it.

## Exercise library

The exercises come from [free-exercise-db](https://github.com/yuhonas/free-exercise-db)
(public domain). Import them once on a new database; a second run finds each
exercise by its free-exercise-db id (`source_id`) and updates it in place:

```powershell
docker compose exec backend python import_exercises.py
```

All 7 categories are imported (strength, powerlifting, olympic weightlifting,
strongman, plyometrics, stretching, cardio). The photos are not copied: the API
returns their paths, and the frontend loads them from the project's GitHub
repository.

## Tests

```powershell
docker compose exec backend pytest
```

The tests use their own database (`<POSTGRES_DB>_test`), built from the same
migrations; each test runs in a transaction that is rolled back, so your data
is never touched. GitHub Actions runs them on every push and pull request
([.github/workflows/tests.yml](.github/workflows/tests.yml)).
