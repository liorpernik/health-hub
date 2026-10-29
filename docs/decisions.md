# Design decisions

Why things are the way they are. Newest first. Each entry: the decision, the
reason, and what it costs or rules out.

## 2026-10-29 · A recipe has at least 2 components

**Decision:** Creating a recipe, or replacing its components with PATCH,
needs at least 2 components (foods or recipes).

**Why:** One item is not a recipe: it is just that food in grams, or that
recipe in portions, and both can already be logged directly.

**Consequence:** Checked by the API schema only. The database can't check it,
because a CHECK sees one row and this rule counts rows.

## 2026-10-28 · "Meal" is now "recipe"; the day's meals are log slots

**Decision:** The `meal` table is renamed `recipe` (and `meal_component` to
`recipe_component`, `meal_id` columns to `recipe_id`). Recipes get a
`description` and a `servings_count` (how many portions it makes, default 1).
Breakfast, lunch, dinner and snack are not rows: they are the `slot` of each
`log_entry`.

**Why:** A saved combination of foods is a recipe; "today's lunch" is just
everything logged in that slot. Using one word for both was confusing.
`servings_count` lets a pot of soup be 4 portions.

**Consequence:** Recipes nest one level only: a recipe can contain recipes
that contain only foods. The API enforces this. One portion of a recipe is its
total divided by `servings_count`.

## 2026-10-26 · Foods are managed only inside the food picker

**Decision:** There is no Foods page in the long run. Foods are searched,
created and edited inside one picker, used by the meal builder and by the
Today log. The current Foods tab stays only until that picker exists.

**Why:** Shared foods (OpenFoodFacts, USDA) only matter when you use them, and
managing your own foods is occasional, so a permanent tab is clutter. Log
entries can point at a food directly, so the picker is needed on Today anyway.

**Consequence:** The picker needs its own search endpoint that returns your
foods plus shared foods, limited to a small number of results.

## 2026-10-26 · The food list shows only your own foods

**Decision:** `GET /api/foods` returns the caller's manual foods, not shared
foods and not other users' foods.

**Why:** Manual foods are private to their creator (data model rule). Shared
foods appear in the picker's search instead.

**Consequence:** Changing a shared food means saving a copy as your own food;
the shared original stays the same for everyone.

## 2026-10-26 · Editing a food: PATCH, owner only, same 404 for "not yours"

**Decision:** `PATCH /api/foods/{id}` changes only the fields that are sent.
Only the owner can edit a manual food. A food that does not exist and a food
that is not yours both return 404.

**Why:** PATCH lets the client send just what changed. One 404 for both cases
means nobody can probe which food ids exist. Shared foods have no owner, so
they fail the same check.

**Consequence:** Sending `null` for a required field is rejected (422);
sending `null` for an optional one (`serving_g`, `brand`, `barcode`) clears it.

## 2026-10-26 · Editing a food changes past totals

**Decision:** Fixing a food's macros also changes every past day and meal that
used it.

**Why:** Totals are always calculated from per-100 g values, never stored
(data model rule). For fixing a typo, that is the wanted result.

**Consequence:** A product whose recipe really changed should be a new food,
not an edit, or old days would show the new numbers.

## 2026-10-26 · Per-serving macros are calculated in the backend

**Decision:** `FoodItemOut.per_serving` is computed by the API with `Decimal`;
the frontend only rounds for display.

**Why:** Meal and daily totals need the same math in the backend, so all macro
calculations live in one place and are covered by tests.

**Consequence:** Values are rounded only when shown, never before being added
up, so totals don't drift.

## 2026-10-26 · Tables are created only by Alembic migrations

**Decision:** The schema is built and changed with Alembic. `docs/schema.sql`
stays as the reference model, not as a startup script.

**Why:** Migrations change existing tables without losing data and keep a
history that every database (local, tests, server) can replay.

**Consequence:** Alembic's autogenerate does not detect changes to CHECK
constraints; those migrations are written by hand.
