import { useEffect, useRef, useState } from "react";
import { fetchReplacements } from "../api";
import type { Exercise } from "../types";
import { imageUrl, videoSearchUrl } from "../workouts";

// What the "Can replace it" list holds: the answer for one exercise, or an error.
type Replacements = { exerciseId: number; exercises: Exercise[] } | { exerciseId: number; error: string };

// How to do an exercise, and what else trains the same muscle. Information only: picking a
// suggestion opens its own details here (with a back button); the workout itself doesn't change.
export default function ExerciseSheet({
  open,
  exercise,
  onClose,
}: {
  open: boolean;
  exercise: Exercise | null;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  // The exercises opened from suggestions, on top of the one from the workout; the last one is shown.
  const [opened, setOpened] = useState<Exercise[]>([]);
  const [replacements, setReplacements] = useState<Replacements | null>(null);
  const current = opened.at(-1) ?? exercise;

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Load the suggestions for whichever exercise is shown.
  useEffect(() => {
    if (!open || !current) return;
    let ignore = false;
    fetchReplacements(current.id)
      .then((exercises) => {
        if (!ignore) setReplacements({ exerciseId: current.id, exercises });
      })
      .catch((error: Error) => {
        if (!ignore) setReplacements({ exerciseId: current.id, error: error.message });
      });
    return () => {
      ignore = true;
    };
  }, [open, current]);

  function showSuggestion(suggestion: Exercise) {
    setOpened((list) => [...list, suggestion]);
    dialogRef.current?.scrollTo({ top: 0 });
  }

  // Only the answer for the exercise on screen counts; an older one is still "loading".
  const shown = replacements?.exerciseId === current?.id ? replacements : null;
  const steps = current?.instructions?.split("\n").filter((step) => step.trim() !== "") ?? [];
  const details = [current?.equipment, current?.mechanic, current?.category].filter(Boolean).join(" · ");

  return (
    <dialog
      ref={dialogRef}
      className="sheet exercise-sheet"
      aria-labelledby="exercise-sheet-title"
      onClose={onClose}
      // A click on the dialog element itself (not its content) is a click on the backdrop.
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      {current && (
        <div className="sheet-body">
          <div className="sheet-header">
            {opened.length > 0 && (
              <button
                type="button"
                className="icon-button"
                onClick={() => setOpened((list) => list.slice(0, -1))}
                aria-label="Back"
              >
                ←
              </button>
            )}
            <h2 id="exercise-sheet-title">{current.name}</h2>
            <button type="button" className="icon-button" onClick={onClose} aria-label="Close">
              ✕
            </button>
          </div>

          {current.images.length > 0 && (
            // The start and end photos stacked; CSS fades between them so it plays like a slow GIF.
            <div className={`exercise-photos${current.images.length > 1 ? " animated" : ""}`}>
              {current.images.slice(0, 2).map((path, index) => (
                <img
                  key={path}
                  src={imageUrl(path)}
                  alt={index === 0 ? `${current.name}, start position` : `${current.name}, end position`}
                  loading="lazy"
                />
              ))}
            </div>
          )}

          <p className="exercise-muscles">
            <span className="tag">{current.muscle}</span>
            {current.secondary_muscles.length > 0 && <span>also {current.secondary_muscles.join(", ")}</span>}
          </p>
          {details && <p className="hint exercise-details">{details}</p>}

          {steps.length > 0 && (
            <>
              <h3 className="list-title">How to do it</h3>
              <ol className="exercise-steps">
                {steps.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ol>
            </>
          )}
          <a className="video-link" href={videoSearchUrl(current.name)} target="_blank" rel="noreferrer">
            Watch videos on YouTube ↗
          </a>

          <h3 className="list-title">Can replace it</h3>
          {!shown && <p className="hint">Loading…</p>}
          {shown && "error" in shown && (
            <p className="errors" role="alert">
              {shown.error}
            </p>
          )}
          {shown && "exercises" in shown && shown.exercises.length === 0 && (
            <p className="hint">Nothing else in the library trains this muscle this way.</p>
          )}
          {shown && "exercises" in shown && shown.exercises.length > 0 && (
            <ul className="pick-list">
              {shown.exercises.map((suggestion) => (
                <li key={suggestion.id}>
                  <button type="button" className="pick-row" onClick={() => showSuggestion(suggestion)}>
                    <span className="pick-name">{suggestion.name}</span>
                    <span className="pick-meta">
                      {[suggestion.equipment, suggestion.mechanic].filter(Boolean).join(" · ")}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </dialog>
  );
}
