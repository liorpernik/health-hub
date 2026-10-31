import type { FieldError, Food, Recipe, RecipeInput, User } from "./types";

// An error with a message that can be shown to the user as is.
export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// ---------- The login token ----------

const TOKEN_KEY = "token";

// localStorage can throw (e.g. private mode with storage blocked), so every access is guarded.
export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function saveToken(token: string) {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // Not saved: you stay logged in until the page is reloaded.
  }
}

// Logging out is only this: the browser forgets its copy of the token.
export function clearToken() {
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Nothing to remove.
  }
}

// App sets this, so a 401 anywhere sends you back to the login screen.
let onLoggedOut: () => void = () => {};
export function setLoggedOutHandler(handler: () => void) {
  onLoggedOut = handler;
}

// fetch, plus "Authorization: Bearer <token>" when logged in.
// A 401 on a request that sent a token means the login expired or is invalid.
export async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(url, { ...init, headers });
  if (response.status === 401 && token) {
    clearToken();
    onLoggedOut();
  }
  return response;
}

// Sends a JSON request and returns the parsed JSON, or throws an ApiError.
async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const response = await apiFetch(url, {
    ...init,
    headers: init.body && typeof init.body === "string" ? { "Content-Type": "application/json" } : undefined,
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

// ---------- Auth ----------

// `login` is a username or an email. OAuth2 says the login is a form, not JSON,
// and calls the field "username" whichever of the two it holds.
export async function logIn(login: string, password: string): Promise<void> {
  const { access_token } = await request<{ access_token: string }>("/api/auth/token", {
    method: "POST",
    body: new URLSearchParams({ username: login, password }),
  });
  saveToken(access_token);
}

export function register(account: { email: string; username: string; password: string }): Promise<User> {
  return request("/api/auth/register", { method: "POST", body: JSON.stringify(account) });
}

// Who the saved token belongs to; 401 (and logged out) if it's no longer valid.
export function fetchMe(): Promise<User> {
  return request("/api/auth/me");
}

// ---------- Foods ----------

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

// ---------- Recipes ----------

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
