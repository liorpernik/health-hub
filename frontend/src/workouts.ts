import type { RoutineDraft, RoutineDraftWorkout, RoutineInput, WorkoutExercise, WorkoutInput } from "./types";

// The page groups the 17 library muscles into 6 sections. Display only: the backend stores the muscle.
const MUSCLE_GROUPS: Record<string, string> = {
  chest: "Chest",
  lats: "Back",
  "middle back": "Back",
  "lower back": "Back",
  traps: "Back",
  shoulders: "Shoulders",
  neck: "Shoulders",
  biceps: "Arms",
  triceps: "Arms",
  forearms: "Arms",
  quadriceps: "Legs",
  hamstrings: "Legs",
  glutes: "Legs",
  calves: "Legs",
  adductors: "Legs",
  abductors: "Legs",
  abdominals: "Core",
};

function muscleGroup(muscle: string): string {
  return MUSCLE_GROUPS[muscle] ?? "Other";
}

// The 17 muscles under their group, for the picker's muscle filter.
export function musclesByGroup(): { group: string; muscles: string[] }[] {
  const groups = new Map<string, string[]>();
  for (const [muscle, group] of Object.entries(MUSCLE_GROUPS)) {
    groups.set(group, [...(groups.get(group) ?? []), muscle]);
  }
  return [...groups].map(([group, muscles]) => ({ group, muscles }));
}

// The workout's lines by muscle group. Groups come in the order their first exercise
// appears, and lines keep their workout order inside a group.
export function groupByMuscle(lines: WorkoutExercise[]): { group: string; lines: WorkoutExercise[] }[] {
  const groups = new Map<string, WorkoutExercise[]>();
  for (const line of lines) {
    const group = muscleGroup(line.exercise.muscle);
    groups.set(group, [...(groups.get(group) ?? []), line]);
  }
  return [...groups].map(([group, groupLines]) => ({ group, lines: groupLines }));
}

// "3 × 8–12", or "3 × 10" when the range is a single number. Works for saved lines and the assistant's drafts.
export function formatSetsReps(line: Pick<WorkoutExercise, "sets" | "min_reps" | "max_reps">): string {
  const reps = line.min_reps === line.max_reps ? `${line.min_reps}` : `${line.min_reps}–${line.max_reps}`;
  return `${line.sets} × ${reps}`;
}

// The API stores image paths inside free-exercise-db; the photos are served from its GitHub repository.
const IMAGE_BASE_URL = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises/";

export function imageUrl(path: string): string {
  return IMAGE_BASE_URL + path;
}

// The library has photos but no videos, so link to a YouTube search for the exercise.
export function videoSearchUrl(exerciseName: string): string {
  return `https://www.youtube.com/results?${new URLSearchParams({ search_query: `${exerciseName} exercise form` })}`;
}

// A workout from the assistant's draft as the workout endpoints take it: exercise_id instead of the exercise.
export function toWorkoutInput(workout: RoutineDraftWorkout): WorkoutInput {
  return {
    name: workout.name,
    exercises: workout.exercises.map((line) => ({
      exercise_id: line.exercise.id,
      sets: line.sets,
      min_reps: line.min_reps,
      max_reps: line.max_reps,
    })),
  };
}

// The draft as the chat endpoint takes it back (RoutineIn): the same workouts, each keeping its workout_id.
export function toRoutineInput(draft: RoutineDraft): RoutineInput {
  return {
    workouts: draft.workouts.map((workout) => ({ workout_id: workout.workout_id, ...toWorkoutInput(workout) })),
  };
}
