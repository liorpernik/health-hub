export type Macros = { kcal: number; protein: number; carbs: number; fat: number };

// Matches FoodItemOut in backend/schemas.py.
export type Food = {
  id: number;
  name: string;
  brand: string | null;
  barcode: string | null;
  source: string;
  kcal_100g: number;
  protein_100g: number;
  carbs_100g: number;
  fat_100g: number;
  serving_g: number | null;
  per_serving: Macros | null; // calculated by the backend; null without serving_g
};

// Matches RecipeComponentOut: a food in grams or servings, or another recipe in portions.
export type RecipeComponent = {
  id: number;
  food_item_id: number | null;
  amount_g: number | null;
  component_recipe_id: number | null;
  servings: number | null;
  food_item: Food | null;
  component_recipe: Recipe | null;
  macros: Macros | null; // this line's total
};

// Matches RecipeOut.
export type Recipe = {
  id: number;
  name: string;
  description: string | null;
  servings_count: number;
  components: RecipeComponent[];
  per_serving: Macros | null; // one portion
};

// What we send for one line (RecipeComponentIn): exactly one of these three shapes.
export type RecipeComponentInput =
  | { food_item_id: number; amount_g: number }
  | { food_item_id: number; servings: number }
  | { component_recipe_id: number; servings: number };

// What we send to create a recipe (RecipeCreate); PATCH takes any part of it.
export type RecipeInput = {
  name: string;
  description: string | null;
  servings_count: number;
  components: RecipeComponentInput[];
};

// Matches UserOut: never includes the password hash.
export type User = { id: number; email: string; username: string };

// What App's layout hands to every page (read with useOutletContext).
export type LayoutContext = { user: User; logOut: () => void };

// One entry of FastAPI's 422 response: which field failed, and why.
export type FieldError = { loc: (string | number)[]; msg: string };
