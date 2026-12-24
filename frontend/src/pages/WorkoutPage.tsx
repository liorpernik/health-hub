import { useEffect, useState } from "react";
import { fetchWorkouts } from "../api";
import { EditButton } from "../components/CardParts";
import ExerciseSheet from "../components/ExerciseSheet";
import WorkoutAssistantSheet from "../components/WorkoutAssistantSheet";
import WorkoutSheet from "../components/WorkoutSheet";
import type { Exercise, Workout } from "../types";
import { formatSetsReps, groupByMuscle } from "../workouts";

// Which editing sheet is open: none, "new workout", or "edit this workout".
type SheetState = { mode: "closed" } | { mode: "add" } | { mode: "edit"; workout: Workout };

export default function WorkoutPage() {
  const [workouts, setWorkouts] = useState<Workout[] | null>(null); // null: still loading
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [openExercise, setOpenExercise] = useState<Exercise | null>(null);
  const [sheet, setSheet] = useState<SheetState>({ mode: "closed" });
  // Count how many times each sheet was opened. Used as its key, so each opening starts fresh.
  const [exerciseOpenings, setExerciseOpenings] = useState(0);
  const [sheetOpenings, setSheetOpenings] = useState(0);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [assistantOpenings, setAssistantOpenings] = useState(0); // a new key each time: closing forgets the chat

  useEffect(() => {
    // Ignore a response that arrives after this effect was cleaned up.
    let ignore = false;
    fetchWorkouts()
      .then((result) => {
        if (!ignore) setWorkouts(result);
      })
      .catch((error: Error) => {
        if (!ignore) setLoadError(error.message);
      });
    return () => {
      ignore = true;
    };
  }, []);

  function showExercise(exercise: Exercise) {
    setExerciseOpenings((count) => count + 1);
    setOpenExercise(exercise);
  }

  function openSheet(state: SheetState) {
    setSheetOpenings((count) => count + 1);
    setSheet(state);
  }

  // After saving, show the saved workout; after deleting, the first one left.
  async function handleSaved(saved?: Workout) {
    setSheet({ mode: "closed" });
    setSelectedId(saved?.id ?? null);
    try {
      setWorkouts(await fetchWorkouts());
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load workouts");
    }
  }

  function openAssistant() {
    setAssistantOpenings((count) => count + 1);
    setAssistantOpen(true);
  }

  // The assistant saved one or more workouts: show them, and keep the chat open on "Saved ✓".
  async function reloadWorkouts() {
    try {
      setWorkouts(await fetchWorkouts());
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load workouts");
    }
  }

  // The chosen workout, or the first one until you choose.
  const workout = workouts?.find((candidate) => candidate.id === selectedId) ?? workouts?.[0];

  return (
    <>
      <header className="page-header">
        <p className="eyebrow">Routine</p>
        <h1>Workout</h1>
      </header>

      {loadError && (
        <p className="errors" role="alert">
          {loadError}
        </p>
      )}

      {workouts && workouts.length > 1 && (
        // One button per workout (A / B ...); the grid gets as many columns as there are workouts.
        <div
          className="segmented workout-switch"
          style={{ gridTemplateColumns: `repeat(${workouts.length}, minmax(0, 1fr))` }}
        >
          {workouts.map((candidate) => (
            <button
              key={candidate.id}
              type="button"
              className={candidate.id === workout?.id ? "selected" : undefined}
              aria-pressed={candidate.id === workout?.id}
              onClick={() => setSelectedId(candidate.id)}
            >
              {candidate.name}
            </button>
          ))}
        </div>
      )}

      {workouts?.length === 0 && (
        <div className="empty">
          <p className="empty-title">No workouts yet</p>
          <p>Tap + to build your first workout, or the chat button to plan one with the assistant.</p>
        </div>
      )}

      {workout && (
        <>
          <div className="workout-title-row">
            <h2 className="workout-name">{workout.name}</h2>
            <EditButton name={workout.name} onClick={() => openSheet({ mode: "edit", workout })} />
          </div>
          <div className="foods">
            {groupByMuscle(workout.exercises).map(({ group, lines }) => (
              <section key={group} className="food workout-group" aria-label={group}>
                <h3 className="list-title">{group}</h3>
                <ul className="pick-list">
                  {lines.map((line) => (
                    <li key={line.position}>
                      <button type="button" className="pick-row" onClick={() => showExercise(line.exercise)}>
                        <span className="pick-name">{line.exercise.name}</span>
                        <span className="pick-meta">
                          <span className="sets-reps">{formatSetsReps(line)}</span>
                          {line.exercise.equipment}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </>
      )}

      {/* Above the +: plan or change the routine in a chat. Round with a chat icon, like Today's meal ideas. */}
      <button
        type="button"
        className="fab assistant-fab fab-upper"
        onClick={openAssistant}
        aria-label="Plan with the assistant"
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M4 5h16v11H9l-5 4V5Z" />
          <path d="M8 9.5h8M8 12.5h5" />
        </svg>
      </button>
      <button type="button" className="fab" onClick={() => openSheet({ mode: "add" })} aria-label="New workout">
        +
      </button>

      <ExerciseSheet
        key={`exercise-${exerciseOpenings}`}
        open={openExercise !== null}
        exercise={openExercise}
        onClose={() => setOpenExercise(null)}
      />
      <WorkoutSheet
        key={`workout-${sheetOpenings}`}
        open={sheet.mode !== "closed"}
        workout={sheet.mode === "edit" ? sheet.workout : undefined}
        onClose={() => setSheet({ mode: "closed" })}
        onSaved={handleSaved}
      />
      <WorkoutAssistantSheet
        key={`assistant-${assistantOpenings}`}
        open={assistantOpen}
        workouts={workouts ?? []}
        onSaved={reloadWorkouts}
        onClose={() => setAssistantOpen(false)}
      />
    </>
  );
}
