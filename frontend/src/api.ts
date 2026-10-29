import type { FieldError, Food, Recipe, RecipeInput } from "./types";

// An error with a message that can be shown to the user as is.
export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// Sends a request and returns the parsed JSON, or throws an ApiError.
async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });

  if (!response.ok) {
    // Our own errors (404, 409, rule checks) have `detail` as a string;
    // FastAPI's validation errors (422) have a list of FieldError.
    const body: { detail?: string | FieldError[] } = await response.json().catch(() => ({}));
    const message =
      typeof body.detail === "string"
        ? body.detail
        : body.detail?.map((error) => error.msg).join("; ") ?? `Request failed (${response.status})`;
    throw new ApiError(response.status, message);
  }

  // 204 No Content (DELETE) has no body to parse.
  return response.status === 204 ? (undefined as T) : response.json();
}

export function fetchFoods(): Promise<Food[]> {
  return request("/api/foods");
}

// 409 when a recipe or a logged day uses the food; the message says so.
export function deleteFood(id: number): Promise<void> {
  return request(`/api/foods/${id}`, { method: "DELETE" });
}

// Your foods plus shared ones whose name contains `query` (at most 20).
export function searchFoods(query: string): Promise<Food[]> {
  return request(`/api/foods/search?${new URLSearchParams({ query })}`);
}

export function fetchRecipes(): Promise<Recipe[]> {
  return request("/api/recipes");
}

export function createRecipe(recipe: RecipeInput): Promise<Recipe> {
  return request("/api/recipes", { method: "POST", body: JSON.stringify(recipe) });
}

export function updateRecipe(id: number, changes: Partial<RecipeInput>): Promise<Recipe> {
  return request(`/api/recipes/${id}`, { method: "PATCH", body: JSON.stringify(changes) });
}

// The backend archives instead of deleting, so past logs keep working.
export function archiveRecipe(id: number): Promise<void> {
  return request(`/api/recipes/${id}`, { method: "DELETE" });
}
