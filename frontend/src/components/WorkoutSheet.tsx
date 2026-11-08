import { useEffect, useRef, useState, type FormEvent } from "react";
import { createWorkout, deleteWorkout, updateWorkout } from "../api";
import type { Exercise, Workout, WorkoutExerciseInput } from "../types";
import ExercisePicker from "./ExercisePicker";

// One exercise line on screen, before it is saved. The numbers stay input text until saving.
type DraftLine = { exercise: Exercise; sets: string; min_reps: string; max_reps: string };

// Same limits as WorkoutCreate and WorkoutExerciseIn in the backend.
const MAX_LINES = 20;
const MAX_SETS = 20;
const MAX_REPS = 100;

// A new line starts as 3 × 8–12; you change it before saving.
function newLine(exercise: Exercise): DraftLine {
  return { exercise, sets: "3", min_reps: "8", max_reps: "12" };
}

function lineToInput(line: DraftLine): WorkoutExerciseInput {
  return {
    exercise_id: line.exercise.id,
    sets: Number(line.sets),
    min_reps: Number(line.min_reps),
    max_reps: Number(line.max_reps),
  };
}

// With `workout`: edit it (PATCH). Without: create a new one (POST).
// `onSaved` gets the saved workout, or nothing when it was deleted.
type Props = {
  open: boolean;
  workout?: Workout;
  onClose: () => void;
  onSaved: (workout?: Workout) => void;
};

export default function WorkoutSheet({ open, workout, onClose, onSaved }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(workout?.name ?? "");
  const [lines, setLines] = useState<DraftLine[]>(
    workout?.exercises.map((line) => ({
      exercise: line.exercise,
      sets: String(line.sets),
      min_reps: String(line.min_reps),
      max_reps: String(line.max_reps),
    })) ?? [],
  );
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      // Editing opens on the list; a new workout starts by naming it.
      if (!workout) nameInputRef.current?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open, workout]);

  function updateLine(index: number, field: "sets" | "min_reps" | "max_reps", text: string) {
    setLines((current) => current.map((line, i) => (i === index ? { ...line, [field]: text } : line)));
  }

  // Swaps a line with its neighbor: -1 moves it up, +1 down. The order on screen is the saved order.
  function moveLine(index: number, step: -1 | 1) {
    setLines((current) => {
      const moved = [...current];
      [moved[index], moved[index + step]] = [moved[index + step], moved[index]];
      return moved;
    });
  }

  function removeLine(index: number) {
    setLines((current) => current.filter((_, i) => i !== index));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // The same rules as the backend, checked here first for a clearer message.
    if (lines.length === 0) {
      setError("Add at least 1 exercise");
      return;
    }
    const backwards = lines.find((line) => Number(line.max_reps) < Number(line.min_reps));
    if (backwards) {
      setError(`${backwards.exercise.name}: the most reps can't be less than the fewest`);
      return;
    }

    const body = { name, exercises: lines.map(lineToInput) };
    setSaving(true);
    setError(null);
    try {
      // Editing sends everything: the exercises list is replaced as a whole anyway.
      onSaved(workout ? await updateWorkout(workout.id, body) : await createWorkout(body));
    } catch (error) {
      // e.g. 409: 'You already have a workout named "A"'
      setError(error instanceof Error ? error.message : "Could not save");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!workout || !window.confirm(`Delete "${workout.name}"? This can't be undone.`)) return;
    setSaving(true);
    setError(null);
    try {
      await deleteWorkout(workout.id);
      onSaved();
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not delete");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <dialog
        ref={dialogRef}
        className="sheet workout-sheet"
        aria-labelledby="workout-sheet-title"
        onClose={onClose}
        onClick={(event) => {
          if (event.target === event.currentTarget) onClose();
        }}
      >
        <div className="sheet-body">
          <div className="sheet-header">
            <h2 id="workout-sheet-title">{workout ? "Edit workout" : "New workout"}</h2>
            <button type="button" className="icon-button" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>

          <form onSubmit={handleSubmit}>
            <input
              ref={nameInputRef}
              className="name-input"
              aria-label="Name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Workout name, e.g. Full body or A"
              required
            />

            <section className="ingredients" aria-labelledby="workout-exercises-title">
              <h3 id="workout-exercises-title">
                Exercises {lines.length > 0 && <span className="unit">{lines.length} of {MAX_LINES}</span>}
              </h3>
              {lines.length === 0 ? (
                <p className="hint">No exercises yet. Add the first one below.</p>
              ) : (
                <ol className="lines">
                  {lines.map((line, index) => (
                    // An exercise appears once per workout, so its id is a stable key while lines move.
                    <li key={line.exercise.id} className="workout-line">
                      <div className="workout-line-top">
                        <span className="line-name">{line.exercise.name}</span>
                        <button
                          type="button"
                          className="icon-button"
                          onClick={() => moveLine(index, -1)}
                          disabled={index === 0}
                          aria-label={`Move ${line.exercise.name} up`}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          className="icon-button"
                          onClick={() => moveLine(index, 1)}
                          disabled={index === lines.length - 1}
                          aria-label={`Move ${line.exercise.name} down`}
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          className="icon-button"
                          onClick={() => removeLine(index)}
                          aria-label={`Remove ${line.exercise.name}`}
                        >
                          ✕
                        </button>
                      </div>
                      <div className="workout-line-numbers">
                        <label className="field">
                          <span className="field-label">Sets</span>
                          <input
                            type="number"
                            inputMode="numeric"
                            min="1"
                            max={MAX_SETS}
                            value={line.sets}
                            onChange={(event) => updateLine(index, "sets", event.target.value)}
                            required
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Reps from</span>
                          <input
                            type="number"
                            inputMode="numeric"
                            min="1"
                            max={MAX_REPS}
                            value={line.min_reps}
                            onChange={(event) => updateLine(index, "min_reps", event.target.value)}
                            required
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">to</span>
                          <input
                            type="number"
                            inputMode="numeric"
                            min="1"
                            max={MAX_REPS}
                            value={line.max_reps}
                            onChange={(event) => updateLine(index, "max_reps", event.target.value)}
                            required
                          />
                        </label>
                      </div>
                    </li>
                  ))}
                </ol>
              )}

              {lines.length < MAX_LINES && (
                <div className="line-actions">
                  <button type="button" className="link-button" onClick={() => setPickerOpen(true)}>
                    + Add exercise
                  </button>
                </div>
              )}
            </section>

            {error && (
              <p className="errors" role="alert">
                {error}
              </p>
            )}

            <button type="submit" className="primary" disabled={saving}>
              {saving ? "Saving…" : workout ? "Save changes" : "Save workout"}
            </button>
            {workout && (
              <button type="button" className="danger-link" onClick={handleDelete} disabled={saving}>
                Delete workout
              </button>
            )}
          </form>
        </div>
      </dialog>

      {/* Outside the sheet's <dialog>, so its clicks don't count as clicks on this sheet's backdrop. */}
      <ExercisePicker
        open={pickerOpen}
        addedIds={lines.map((line) => line.exercise.id)}
        onClose={() => setPickerOpen(false)}
        onPick={(exercise) => setLines((current) => [...current, newLine(exercise)])}
      />
    </>
  );
}
