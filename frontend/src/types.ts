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

// One entry of FastAPI's 422 response: which field failed, and why.
export type FieldError = { loc: (string | number)[]; msg: string };
