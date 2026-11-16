CREATE TABLE app_user (            -- "user" is a reserved word in Postgres
  id            SERIAL PRIMARY KEY,
  email         TEXT NOT NULL UNIQUE,
  username      TEXT NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9._]{3,30}$'), -- log in with this or the email
  password_hash TEXT NOT NULL,
  protein_target INTEGER NOT NULL DEFAULT 150, -- daily targets in grams; the kcal target is calculated
  carbs_target  INTEGER NOT NULL DEFAULT 200,  --   from them (protein×4 + carbs×4 + fat×9), never stored
  fat_target    INTEGER NOT NULL DEFAULT 70,   --   defaults = 2030 kcal; always set, only changed
  height_cm     NUMERIC(5, 1) CHECK (height_cm > 0 AND height_cm <= 300),
  units         TEXT NOT NULL DEFAULT 'metric' CHECK (units IN ('metric', 'imperial')), -- display only
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Weight over time: one value per day (logging again that day replaces it).
CREATE TABLE weight_entry (
  id          SERIAL PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  day         DATE NOT NULL,
  weight_kg   NUMERIC(5, 1) NOT NULL CHECK (weight_kg > 0 AND weight_kg <= 500),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (user_id, day)
);

CREATE TABLE food_item (
  id            SERIAL PRIMARY KEY,
  name          TEXT NOT NULL CHECK (btrim(name) <> ''),
  brand         TEXT,
  barcode       TEXT,
  source        TEXT NOT NULL CHECK (source IN ('manual', 'openfoodfacts', 'usda', 'tzameret')),
  source_id     TEXT,
  kcal_100g     NUMERIC(10, 2) NOT NULL CHECK (kcal_100g >= 0),
  protein_100g  NUMERIC(10, 2) NOT NULL CHECK (protein_100g >= 0),
  carbs_100g    NUMERIC(10, 2) NOT NULL CHECK (carbs_100g >= 0),
  fat_100g      NUMERIC(10, 2) NOT NULL CHECK (fat_100g >= 0),
  serving_g     NUMERIC(10, 2) CHECK (serving_g > 0),
  user_id       INTEGER REFERENCES app_user(id) ON DELETE CASCADE,
  CHECK ((source = 'manual') = (user_id IS NOT NULL)),
  UNIQUE (source, source_id)  -- the food's id in its source(tzameret)
);

-- A user's saved recipe: foods and other recipes combined. Archived, never deleted.
CREATE TABLE recipe (
  id          SERIAL PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  name        TEXT NOT NULL CHECK (btrim(name) <> ''),
  description     TEXT,
  servings_count  NUMERIC(10, 2) NOT NULL DEFAULT 1 CHECK (servings_count > 0),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  archived_at TIMESTAMPTZ
);

-- Each row links a recipe to one food or nested recipe and records its quantity.
CREATE TABLE recipe_component (
  id              SERIAL PRIMARY KEY,
  recipe_id       INTEGER NOT NULL REFERENCES recipe(id) ON DELETE CASCADE,
  food_item_id    INTEGER REFERENCES food_item(id),
  component_recipe_id INTEGER REFERENCES recipe(id),
  amount_g        NUMERIC(10, 2),
  servings        NUMERIC(10, 2),
  CHECK (
    -- a food in grams or in servings (needs food_item.serving_g, checked by the API)
    (food_item_id IS NOT NULL AND component_recipe_id IS NULL AND
      ((amount_g > 0 AND servings IS NULL) OR (servings > 0 AND amount_g IS NULL)))
    OR
    (component_recipe_id IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)
  ),
  CHECK (component_recipe_id <> recipe_id) -- blocks direct self-reference
);

CREATE TABLE log_entry (
  id            SERIAL PRIMARY KEY,
  user_id       INTEGER NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  day           DATE NOT NULL,
  slot          TEXT NOT NULL CHECK (slot IN ('breakfast', 'lunch', 'dinner', 'snack')),
  food_item_id  INTEGER REFERENCES food_item(id), -- CHECK: exactly one of food_item_id or recipe_id
  recipe_id     INTEGER REFERENCES recipe(id) ON DELETE RESTRICT,
  amount_g      NUMERIC(10, 2),
  servings      NUMERIC(10, 2),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (
    (food_item_id IS NOT NULL AND recipe_id IS NULL AND
      ((amount_g > 0 AND servings IS NULL) OR (servings > 0 AND amount_g IS NULL)))
    OR
    (recipe_id IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)
  )
);

-- The shared exercise library, imported from free-exercise-db.
CREATE TABLE exercise (
  id                SERIAL PRIMARY KEY,
  source_id         TEXT NOT NULL UNIQUE,  -- its id in free-exercise-db; re-imports update by it
  name              TEXT NOT NULL CHECK (btrim(name) <> ''),
  muscle            TEXT NOT NULL CHECK (muscle IN (
                      'abdominals', 'abductors', 'adductors', 'biceps', 'calves', 'chest',
                      'forearms', 'glutes', 'hamstrings', 'lats', 'lower back', 'middle back',
                      'neck', 'quadriceps', 'shoulders', 'traps', 'triceps')),
  secondary_muscles TEXT[] NOT NULL DEFAULT '{}',
  mechanic          TEXT CHECK (mechanic IN ('compound', 'isolation')),
  equipment         TEXT,
  instructions      TEXT,
  images            TEXT[] NOT NULL DEFAULT '{}',  -- paths in free-exercise-db: start and end position
  category          TEXT NOT NULL CHECK (category IN (
                      'strength', 'powerlifting', 'olympic weightlifting', 'strongman',
                      'plyometrics', 'stretching', 'cardio')),  -- replacements stay in one category
  CHECK (NOT (muscle = ANY (secondary_muscles)) AND secondary_muscles <@ ARRAY[
    'abdominals', 'abductors', 'adductors', 'biceps', 'calves', 'chest',
    'forearms', 'glutes', 'hamstrings', 'lats', 'lower back', 'middle back',
    'neck', 'quadriceps', 'shoulders', 'traps', 'triceps'])
);

-- One training day of a user's routine ("Full body", or "A" and "B"). Deleting it deletes its lines.
CREATE TABLE workout (
  id          SERIAL PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  name        TEXT NOT NULL CHECK (btrim(name) <> ''),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One exercise in a workout: sets × a rep range (3 × 8–12; a fixed 3 × 10 has min = max).
CREATE TABLE workout_exercise (
  id          SERIAL PRIMARY KEY,
  workout_id  INTEGER NOT NULL REFERENCES workout(id) ON DELETE CASCADE,
  exercise_id INTEGER NOT NULL REFERENCES exercise(id) ON DELETE RESTRICT,
  position    INTEGER NOT NULL CHECK (position > 0),
  sets        INTEGER NOT NULL CHECK (sets > 0),
  min_reps    INTEGER NOT NULL CHECK (min_reps > 0),
  max_reps    INTEGER NOT NULL,
  CHECK (max_reps >= min_reps)
);

CREATE INDEX workout_user_id_idx ON workout(user_id);
CREATE INDEX workout_exercise_workout_id_idx ON workout_exercise(workout_id);
CREATE INDEX workout_exercise_exercise_id_idx ON workout_exercise(exercise_id);
CREATE INDEX recipe_user_id_idx ON recipe(user_id);
CREATE INDEX recipe_component_recipe_id_idx ON recipe_component(recipe_id);
CREATE INDEX recipe_component_component_recipe_id_idx ON recipe_component(component_recipe_id);
CREATE INDEX log_entry_user_day_idx ON log_entry(user_id, day);
CREATE UNIQUE INDEX food_item_barcode_unique_idx ON food_item(barcode) WHERE user_id IS NULL AND barcode IS NOT NULL AND barcode <> '';
-- One name per user ("A" and "a" are different).
CREATE UNIQUE INDEX workout_user_name_unique_idx ON workout(user_id, name);
