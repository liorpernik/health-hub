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

// Matches OpenFoodFactsProduct: a search result, not saved until picked.
export type OpenFoodFactsProduct = { barcode: string; name: string; brand: string | null };

// A food to start the "Add a food" form with; not saved. Two places send one:
// - a barcode lookup's 422: what OpenFoodFacts knows about a product without nutrition facts (no macros);
// - a label photo (LabelDraft): the macros per 100 g too, and often no name ("").
export type FoodDraft = {
  name: string;
  brand: string | null;
  serving_g: number | null;
  kcal_100g?: number;
  protein_100g?: number;
  carbs_100g?: number;
  fat_100g?: number;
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

// The four parts of a day (Slot in the backend).
export type Slot = "breakfast" | "lunch" | "dinner" | "snack";

// Matches LogEntryOut: something eaten, with its macros.
export type LogEntry = {
  id: number;
  day: string; // "2026-10-31"
  slot: Slot;
  food_item_id: number | null;
  recipe_id: number | null;
  amount_g: number | null;
  servings: number | null;
  food_item: Food | null;
  recipe: Recipe | null;
  macros: Macros | null;
};

// Matches DayLog: everything the Today screen shows.
export type DayLog = {
  day: string;
  entries: LogEntry[];
  slot_totals: Record<Slot, Macros>;
  total: Macros;
};

// Matches DaySummary: one logged day's total, for the Progress calendar.
export type DaySummary = { day: string; total: Macros };

// What we send to log something (LogEntryIn): where, plus one of the three shapes.
export type LogEntryInput = { day: string; slot: Slot } & (
  | { food_item_id: number; amount_g: number }
  | { food_item_id: number; servings: number }
  | { recipe_id: number; servings: number }
);

// What PATCH takes (LogEntryUpdate): move it, and/or change the amount.
export type LogEntryChanges = { slot?: Slot; amount_g?: number; servings?: number };

// Daily targets in grams; always set (new accounts start with defaults).
export type MacroTargets = {
  protein_target: number;
  carbs_target: number;
  fat_target: number;
};

// The macro targets plus the kcal target the backend calculates from them (read-only).
export type Targets = MacroTargets & { kcal_target: number };

export type Units = "metric" | "imperial";

// Matches UserOut: never includes the password hash.
export type User = {
  id: number;
  email: string;
  username: string;
  height_cm: number | null; // always cm; `units` only changes how it's shown
  units: Units;
} & Targets;

// What PATCH /api/auth/me takes (ProfileUpdate): any of these. No kcal_target: it's calculated.
// The username isn't here: it's chosen once, at registration.
export type ProfileChanges = Partial<MacroTargets & { email: string; height_cm: number | null; units: Units }>;

// Matches WeightEntryOut: your weight on one day, always in kg.
export type WeightEntry = { id: number; day: string; weight_kg: number };

// Matches ExerciseCategory: a stretch is never offered as a replacement for a strength exercise.
export type ExerciseCategory =
  | "strength"
  | "powerlifting"
  | "olympic weightlifting"
  | "strongman"
  | "plyometrics"
  | "stretching"
  | "cardio";

// Matches ExerciseOut: one exercise from the shared library.
export type Exercise = {
  id: number;
  source_id: string;
  name: string;
  muscle: string; // one of the 17 muscles
  secondary_muscles: string[];
  mechanic: "compound" | "isolation" | null;
  equipment: string | null;
  instructions: string | null; // one step per line
  images: string[]; // paths inside free-exercise-db: start position, then end position
  category: ExerciseCategory;
};

// Matches WorkoutExerciseOut: one line of a workout, e.g. 3 × 8–12 bench press.
export type WorkoutExercise = {
  position: number; // 1..n, the order the lines were sent in
  sets: number;
  min_reps: number;
  max_reps: number; // equal to min_reps for a fixed count (3 × 10)
  exercise: Exercise;
};

// Matches WorkoutOut: one training day of the routine ("Full body", "A", "B").
export type Workout = { id: number; name: string; exercises: WorkoutExercise[] };

// What we send for one line (WorkoutExerciseIn). No position: the list order is the order.
export type WorkoutExerciseInput = { exercise_id: number; sets: number; min_reps: number; max_reps: number };

// What we send to create a workout (WorkoutCreate); PATCH takes any part of it.
export type WorkoutInput = { name: string; exercises: WorkoutExerciseInput[] };

// Matches SuggestedItem in backend/assistant.py. `name` comes from the database, so it's
// exactly the food that Log it saves; `food_id` is for logging and never shown.
// `per_100g` is the food's own values, so the card can recalculate its total when you edit the grams.
export type SuggestedItem = { food_id: number; name: string; grams: number; per_100g: Macros };

// Matches MealSuggestion: the assistant's answer. A words-only answer ("you're over your
// fat target") has no items and null macros, so there's nothing to log.
export type MealSuggestion = { text: string; items: SuggestedItem[]; macros: Macros | null };

// What we send (MealRequest). The first ask is request + day (+ slot, which meal it's for); each
// "try again" adds the suggestion being shown (previous) and every change asked for so far (feedback, oldest first).
export type MealRequest = {
  request: string;
  day: string;
  slot?: Slot;
  previous?: MealSuggestion;
  feedback?: string[];
};

// ---------- Workout assistant (backend/workout_assistant.py) ----------

// Matches ExerciseBrief: an exercise without instructions and photos, to keep the chat's answers small.
export type ExerciseBrief = Pick<Exercise, "id" | "name" | "muscle" | "mechanic" | "equipment" | "category">;

// Matches DraftLine: one line of a proposed workout. The name comes from the database, never from the model.
export type RoutineDraftLine = { exercise: ExerciseBrief; sets: number; min_reps: number; max_reps: number };

// Matches DraftWorkout. workout_id null: a new workout; a number: changes to that saved workout.
export type RoutineDraftWorkout = { workout_id: number | null; name: string; exercises: RoutineDraftLine[] };

// Matches RoutineDraft: the whole routine the assistant proposes. Nothing is saved until you tap Save.
export type RoutineDraft = { workouts: RoutineDraftWorkout[] };

// Matches WorkoutChatReply. draft null: the routine didn't change (a question or an explanation).
export type WorkoutChatReply = { text: string; draft: RoutineDraft | null };

// Matches ChatTurn: one bubble of the chat, sent back with every message (the server remembers nothing).
export type ChatTurn = { role: "user" | "assistant"; text: string };

// Matches RoutineIn: the draft as it's sent back, with exercise_id on each line instead of the exercise.
export type RoutineInput = { workouts: (WorkoutInput & { workout_id: number | null })[] };

// Matches WorkoutChatReq: every turn so far (starting and ending with the user) and the routine on screen.
export type WorkoutChatRequest = { turns: ChatTurn[]; draft: RoutineInput | null };

// What App's layout hands to every page (read with useOutletContext).
// `setUser` replaces the logged-in user after a change, e.g. new targets.
export type LayoutContext = { user: User; logOut: () => void; setUser: (user: User) => void };

// One entry of FastAPI's 422 response: which field failed, and why.
export type FieldError = { loc: (string | number)[]; msg: string };
