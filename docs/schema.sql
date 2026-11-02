CREATE TABLE app_user (            -- "user" is a reserved word in Postgres
  id            SERIAL PRIMARY KEY,
  email         TEXT NOT NULL UNIQUE,
  username      TEXT NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9._]{3,30}$'), -- log in with this or the email
  password_hash TEXT NOT NULL,
  protein_target INTEGER,           -- daily targets in grams; the kcal target is calculated
  carbs_target  INTEGER,            --   from them (protein×4 + carbs×4 + fat×9), never stored
  fat_target    INTEGER,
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

-- A user's saved recipe: foods and other recipes combined. The day's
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

CREATE INDEX recipe_user_id_idx ON recipe(user_id);
CREATE INDEX recipe_component_recipe_id_idx ON recipe_component(recipe_id);
CREATE INDEX recipe_component_component_recipe_id_idx ON recipe_component(component_recipe_id);
CREATE INDEX log_entry_user_day_idx ON log_entry(user_id, day);
CREATE UNIQUE INDEX food_item_barcode_unique_idx ON food_item(barcode) WHERE user_id IS NULL AND barcode IS NOT NULL AND barcode <> '';
