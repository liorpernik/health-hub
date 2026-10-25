CREATE TABLE app_user (            -- "user" is a reserved word in Postgres
  id            SERIAL PRIMARY KEY,
  email         TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  kcal_target   INTEGER,
  protein_target INTEGER,
  carbs_target  INTEGER,
  fat_target    INTEGER,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE food_item (
  id            SERIAL PRIMARY KEY,
  name          TEXT NOT NULL CHECK (btrim(name) <> ''),
  brand         TEXT,
  barcode       TEXT,
  source        TEXT NOT NULL CHECK (source IN ('manual', 'openfoodfacts', 'usda')),
  kcal_100g     NUMERIC(10, 2) NOT NULL CHECK (kcal_100g >= 0),
  protein_100g  NUMERIC(10, 2) NOT NULL CHECK (protein_100g >= 0),
  carbs_100g    NUMERIC(10, 2) NOT NULL CHECK (carbs_100g >= 0),
  fat_100g      NUMERIC(10, 2) NOT NULL CHECK (fat_100g >= 0),
  serving_g     NUMERIC(10, 2) CHECK (serving_g > 0),
  user_id       INTEGER REFERENCES app_user(id) ON DELETE CASCADE,
  CHECK ((source = 'manual') = (user_id IS NOT NULL))
);

CREATE TABLE meal (
  id          SERIAL PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  name        TEXT NOT NULL CHECK (btrim(name) <> ''),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  archived_at TIMESTAMPTZ
);

-- Each row links a meal to one food or nested meal and records its quantity.
CREATE TABLE meal_component (
  id              SERIAL PRIMARY KEY,
  meal_id         INTEGER NOT NULL REFERENCES meal(id) ON DELETE CASCADE,
  food_item_id    INTEGER REFERENCES food_item(id),
  component_meal_id INTEGER REFERENCES meal(id),
  amount_g        NUMERIC(10, 2),
  servings        NUMERIC(10, 2),
  CHECK (
    (food_item_id IS NOT NULL AND component_meal_id IS NULL AND amount_g IS NOT NULL AND amount_g > 0 AND servings IS NULL)
    OR
    (component_meal_id IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)
  ),
  CHECK (component_meal_id <> meal_id) -- blocks direct self-reference 
);

CREATE TABLE log_entry (
  id            SERIAL PRIMARY KEY,
  user_id       INTEGER NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  day           DATE NOT NULL,
  slot          TEXT NOT NULL CHECK (slot IN ('breakfast', 'lunch', 'dinner', 'snack')),
  food_item_id  INTEGER REFERENCES food_item(id), -- CHECK: exactly one of food_item_id or meal_id
  meal_id       INTEGER REFERENCES meal(id) ON DELETE RESTRICT,
  amount_g      NUMERIC(10, 2),
  servings      NUMERIC(10, 2),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (
    (food_item_id IS NOT NULL AND meal_id IS NULL AND amount_g IS NOT NULL AND amount_g > 0 AND servings IS NULL)
    OR
    (meal_id IS NOT NULL AND food_item_id IS NULL AND servings IS NOT NULL AND servings > 0 AND amount_g IS NULL)
  )
);

CREATE INDEX meal_user_id_idx ON meal(user_id);
CREATE INDEX meal_component_meal_id_idx ON meal_component(meal_id);
CREATE INDEX meal_component_component_meal_id_idx ON meal_component(component_meal_id);
CREATE INDEX log_entry_user_day_idx ON log_entry(user_id, day);
CREATE UNIQUE INDEX food_item_barcode_unique_idx ON food_item(barcode)
  WHERE barcode IS NOT NULL AND barcode <> '';