import type {
  DayLog,
  DaySummary,
  Exercise,
  FieldError,
  Food,
  FoodDraft,
  LogEntry,
  LogEntryChanges,
  LogEntryInput,
  MealRequest,
  MealSuggestion,
  OpenFoodFactsProduct,
  ProfileChanges,
  Recipe,
  RecipeInput,
  User,
  WeightEntry,
  Workout,
  WorkoutChatReply,
  WorkoutChatRequest,
  WorkoutInput,
} from "./types";

// An error with a message that can be shown to the user as is.
// `detail` is the response's raw detail, for errors that carry more than a message.
export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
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
async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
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
    // Our own errors (404, 409, rule checks) have `detail` as a string, or an object with a
    // `message` when they carry data too; FastAPI's validation errors (422) have a list of FieldError.
    const body: { detail?: string | FieldError[] | { message: string } } = await response.json().catch(() => ({}));
    let message = `Request failed (${response.status})`;
    if (typeof body.detail === "string") message = body.detail;
    else if (Array.isArray(body.detail)) message = body.detail.map((error) => error.msg).join("; ");
    else if (body.detail?.message) message = body.detail.message;
    throw new ApiError(response.status, message, body.detail);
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

// Change targets, height, units or email; null clears the height (targets can't be cleared).
export function updateProfile(changes: ProfileChanges): Promise<User> {
  return request("/api/auth/me", { method: "PATCH", body: JSON.stringify(changes) });
}

// 403 if the current password is wrong.
export function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  return request("/api/auth/password", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
}

// ---------- Weight ----------

// Your weight history, newest first.
export function fetchWeights(): Promise<WeightEntry[]> {
  return request("/api/weight");
}

// One weight per day: saving again for the same day replaces it.
export function saveWeight(day: string, weightKg: number): Promise<WeightEntry> {
  return request("/api/weight", { method: "PUT", body: JSON.stringify({ day, weight_kg: weightKg }) });
}

export function deleteWeight(id: number): Promise<void> {
  return request(`/api/weight/${id}`, { method: "DELETE" });
}

// ---------- Foods ----------

export function fetchFoods(): Promise<Food[]> {
  return request("/api/foods");
}

// A new manual food (yours only). 422: the error's detail is a FieldError list, one per bad field.
export function createFood(food: Record<string, unknown>): Promise<Food> {
  return request("/api/foods", { method: "POST", body: JSON.stringify(food) });
}

// Only the fields sent change. 404: not your own food; 409: a serving size that's in use can't be cleared.
export function updateFood(id: number, changes: Record<string, unknown>): Promise<Food> {
  return request(`/api/foods/${id}`, { method: "PATCH", body: JSON.stringify(changes) });
}

// Your newest log entry of this food, to suggest the same amount again; null if you never logged it.
export function fetchLastAmount(foodId: number): Promise<LogEntry | null> {
  return request(`/api/foods/${foodId}/last-amount`);
}

// 409 when a recipe or a logged day uses the food; the message says so.
export function deleteFood(id: number): Promise<void> {
  return request(`/api/foods/${id}`, { method: "DELETE" });
}

// Your foods plus shared ones whose name has every word of `query` (at most 50, your own first).
export function searchFoods(query: string): Promise<Food[]> {
  return request(`/api/foods/search?${new URLSearchParams({ query })}`);
}

// The food with this barcode: yours, a shared one, or fetched from OpenFoodFacts and saved.
// 404: OpenFoodFacts doesn't know it; 502: OpenFoodFacts is down;
// 422: it has no nutrition facts, and the error's detail.draft has what it does know (a FoodDraft).
export function lookUpBarcode(barcode: string): Promise<Food> {
  return request(`/api/foods/barcode/${barcode}`, { method: "POST" });
}

// Reads a photo of a nutrition label into a draft with the macros per 100 g; nothing is saved.
// Sent as a form upload (multipart), not JSON: the browser sets that Content-Type itself for FormData.
// 422: the label couldn't be read, try another photo; 502: the label reader is down; 413/415: too big, or not a photo.
export function scanLabel(photo: Blob): Promise<FoodDraft> {
  const body = new FormData();
  body.append("photo", photo, "label.jpg");
  return request("/api/foods/label-scan", { method: "POST", body });
}

// Products sold in Israel whose name matches, straight from OpenFoodFacts; nothing is saved.
// OpenFoodFacts allows about 10 searches a minute, so call this on a tap, never while typing.
// 502 when it's down or rate-limiting us.
export function searchOpenFoodFacts(query: string): Promise<OpenFoodFactsProduct[]> {
  return request(`/api/foods/openfoodfacts?${new URLSearchParams({ query })}`);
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

// ---------- Workouts ----------

// Your workouts in the order you created them (A before B).
export function fetchWorkouts(): Promise<Workout[]> {
  return request("/api/workouts");
}

// 409 when you already have a workout with this name; 422 for an unknown or repeated exercise.
export function createWorkout(workout: WorkoutInput): Promise<Workout> {
  return request("/api/workouts", { method: "POST", body: JSON.stringify(workout) });
}

// A new exercises list replaces the old one as a whole.
export function updateWorkout(id: number, changes: Partial<WorkoutInput>): Promise<Workout> {
  return request(`/api/workouts/${id}`, { method: "PATCH", body: JSON.stringify(changes) });
}

// Deletes the workout and its lines for good; the exercises stay in the library.
export function deleteWorkout(id: number): Promise<void> {
  return request(`/api/workouts/${id}`, { method: "DELETE" });
}

// Library exercises (at most 50) whose name has every word of `query`, for one `muscle`, or both.
// With only a muscle, strength exercises and compounds come first. Needs at least one of the two.
export function searchExercises(query: string, muscle: string): Promise<Exercise[]> {
  const params = new URLSearchParams();
  if (query) params.set("query", query);
  if (muscle) params.set("muscle", muscle);
  return request(`/api/exercises/search?${params}`);
}

// Up to 15 exercises for the same muscle and category, the most similar first.
export function fetchReplacements(exerciseId: number): Promise<Exercise[]> {
  return request(`/api/exercises/${exerciseId}/replacements`);
}

// ---------- Log ----------

// One day's entries and totals. `day` is "YYYY-MM-DD" in the user's own time zone.
export function fetchDay(day: string): Promise<DayLog> {
  return request(`/api/log?${new URLSearchParams({ day })}`);
}

// Each logged day from start to end (inclusive, at most 62 days) with its total.
export function fetchSummary(start: string, end: string): Promise<DaySummary[]> {
  return request(`/api/log/summary?${new URLSearchParams({ start, end })}`);
}

export function createLogEntry(entry: LogEntryInput): Promise<LogEntry> {
  return request("/api/log", { method: "POST", body: JSON.stringify(entry) });
}

export function updateLogEntry(id: number, changes: LogEntryChanges): Promise<LogEntry> {
  return request(`/api/log/${id}`, { method: "PATCH", body: JSON.stringify(changes) });
}

export function deleteLogEntry(id: number): Promise<void> {
  return request(`/api/log/${id}`, { method: "DELETE" });
}

// ---------- Meal assistant ----------

// A meal suggestion for `day`, from foods you eat and what's left of that day's targets; nothing is saved.
// It can take several seconds (the assistant looks things up before answering).
// 422: no usable answer, try rephrasing; 502: the assistant is down.
export function suggestMeal(body: MealRequest): Promise<MealSuggestion> {
  return request("/api/assistant/meal", { method: "POST", body: JSON.stringify(body) });
}

// ---------- Workout assistant ----------

// One reply in the routine chat: text, plus the changed routine (draft) or null if it didn't change.
// Nothing is saved. 404/409/422 for a draft that no longer fits your workouts (Claude isn't asked);
// 422 for no usable answer; 502: the assistant is down.
export function chatWorkout(body: WorkoutChatRequest): Promise<WorkoutChatReply> {
  return request("/api/assistant/workout", { method: "POST", body: JSON.stringify(body) });
}
