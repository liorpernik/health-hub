import { useEffect, useState } from "react";
import { fetchWorkouts } from "../api";
import ExerciseSheet from "../components/ExerciseSheet";
import type { Exercise, Workout } from "../types";
import { formatSetsReps, groupByMuscle } from "../workouts";

export default function WorkoutPage() {
  const [workouts, setWorkouts] = useState<Workout[] | null>(null); // null: still loading
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [openExercise, setOpenExercise] = useState<Exercise | null>(null);
  // Counts how many times the sheet was opened. Used as its key, so each opening starts fresh.
  const [sheetOpenings, setSheetOpenings] = useState(0);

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
    setSheetOpenings((count) => count + 1);
    setOpenExercise(exercise);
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
          <p>Building a workout here comes next.</p>
        </div>
      )}

      {workout && (
        <>
          {workouts && workouts.length === 1 && <h2 className="workout-name">{workout.name}</h2>}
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

      <ExerciseSheet
        key={sheetOpenings}
        open={openExercise !== null}
        exercise={openExercise}
        onClose={() => setOpenExercise(null)}
      />
    </>
  );
}
