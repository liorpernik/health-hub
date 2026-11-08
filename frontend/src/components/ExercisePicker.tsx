import { useEffect, useRef, useState } from "react";
import { searchExercises } from "../api";
import type { Exercise } from "../types";
import { musclesByGroup } from "../workouts";

// The results of one search, kept with what was searched, so we can tell
// "still searching" apart from "nothing found".
type SearchResults = { query: string; muscle: string; exercises: Exercise[] };

// `addedIds`: exercises already in the workout. A workout can't have one twice, so they can't be picked.
type Props = { open: boolean; addedIds: number[]; onClose: () => void; onPick: (exercise: Exercise) => void };

export default function ExercisePicker({ open, addedIds, onClose, onPick }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [muscle, setMuscle] = useState(""); // "" means every muscle
  const [results, setResults] = useState<SearchResults | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      searchInputRef.current?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Search 300 ms after the last keystroke (or muscle change) instead of on every key.
  // A muscle alone is enough: that lists its exercises, the best fits for a routine first.
  const trimmedQuery = query.trim();
  const hasSearch = trimmedQuery !== "" || muscle !== "";
  useEffect(() => {
    if (!hasSearch) return; // the backend needs a name or a muscle
    let ignore = false;
    const timer = setTimeout(() => {
      searchExercises(trimmedQuery, muscle)
        .then((exercises) => {
          if (ignore) return;
          setResults({ query: trimmedQuery, muscle, exercises });
          setSearchError(null);
        })
        .catch((error: Error) => {
          if (!ignore) setSearchError(error.message);
        });
    }, 300);
    // Typing again cancels the waiting search, and ignores one already sent.
    return () => {
      ignore = true;
      clearTimeout(timer);
    };
  }, [hasSearch, trimmedQuery, muscle]);

  function close() {
    setQuery("");
    setResults(null);
    setSearchError(null);
    onClose();
  }

  function pick(exercise: Exercise) {
    onPick(exercise);
    close();
  }

  // Only results for what's in the box now; older ones would be misleading.
  const shown = results?.query === trimmedQuery && results.muscle === muscle ? results : null;

  return (
    <dialog
      ref={dialogRef}
      className="sheet picker"
      aria-labelledby="exercise-picker-title"
      onClose={close}
      // A click on the dialog element itself (not its content) is a click on the backdrop.
      onClick={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div className="sheet-body">
        <div className="sheet-header">
          <h2 id="exercise-picker-title">Add an exercise</h2>
          <button type="button" className="icon-button" onClick={close} aria-label="Close">
            ✕
          </button>
        </div>

        <div className="exercise-search">
          <input
            ref={searchInputRef}
            type="search"
            aria-label="Search exercises"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search, e.g. bench press"
          />
          <select aria-label="Muscle" value={muscle} onChange={(event) => setMuscle(event.target.value)}>
            <option value="">All muscles</option>
            {musclesByGroup().map(({ group, muscles }) => (
              <optgroup key={group} label={group}>
                {muscles.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>

        {searchError && (
          <p className="errors" role="alert">
            {searchError}
          </p>
        )}
        {!hasSearch && <p className="hint">Type part of a name, or choose a muscle to see its exercises.</p>}
        {hasSearch && !shown && !searchError && <p className="hint">Searching…</p>}
        {shown && shown.exercises.length === 0 && <p className="hint">No exercise matches.</p>}
        {shown && shown.exercises.length === 50 && (
          <p className="hint">Showing the first 50. Type part of a name to narrow it down.</p>
        )}

        {shown && shown.exercises.length > 0 && (
          <ul className="pick-list">
            {shown.exercises.map((exercise) => {
              const added = addedIds.includes(exercise.id);
              return (
                <li key={exercise.id}>
                  <button type="button" className="pick-row" onClick={() => pick(exercise)} disabled={added}>
                    <span className="pick-name">{exercise.name}</span>
                    <span className="pick-meta">
                      {added ? "already in this workout" : [exercise.muscle, exercise.equipment].filter(Boolean).join(" · ")}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </dialog>
  );
}
