import { useEffect, useRef, useState, type FormEvent } from "react";
import { deleteLogEntry, updateLogEntry } from "../api";
import type { LogEntry, LogEntryChanges, Slot } from "../types";
import { SLOTS } from "../slots";

type Unit = "grams" | "servings";

// Same limits as LogEntryIn in the backend.
const MAX_AMOUNT: Record<Unit, number> = { grams: 10000, servings: 100 };

type Props = { open: boolean; entry: LogEntry; onClose: () => void; onChanged: () => void };

// Change how much was eaten, move it to another slot, or delete it.
export default function EntrySheet({ open, entry, onClose, onChanged }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const isRecipe = entry.recipe !== null;
  // A food can switch between grams and servings only if it has a serving size (backend rule).
  const canUseServings = isRecipe || entry.food_item?.serving_g != null;
  const [unit, setUnit] = useState<Unit>(entry.amount_g !== null ? "grams" : "servings");
  const [amount, setAmount] = useState(String(entry.amount_g ?? entry.servings ?? ""));
  const [slot, setSlot] = useState<Slot>(entry.slot);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  function changeUnit(newUnit: Unit) {
    setUnit(newUnit);
    setAmount(newUnit === "grams" ? "100" : "1"); // "1" gram or "100" servings would be wrong
  }

  async function run(action: () => Promise<unknown>) {
    setSaving(true);
    setError(null);
    try {
      await action();
      onChanged();
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not save");
    } finally {
      setSaving(false);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // Sending one unit makes the backend clear the other, so switching units just works.
    const changes: LogEntryChanges = unit === "grams" ? { amount_g: Number(amount) } : { servings: Number(amount) };
    if (slot !== entry.slot) changes.slot = slot;
    run(() => updateLogEntry(entry.id, changes));
  }

  function handleDelete() {
    run(() => deleteLogEntry(entry.id));
  }

  const name = entry.food_item?.name ?? entry.recipe?.name ?? "";

  return (
    <dialog
      ref={dialogRef}
      className="sheet"
      aria-labelledby="entry-sheet-title"
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="sheet-body">
        <div className="sheet-header">
          <h2 id="entry-sheet-title">{name}</h2>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          {/* Recipes are always in portions; foods with a serving size can switch. */}
          {!isRecipe && canUseServings && (
            <div className="segmented" role="radiogroup" aria-label="Measure in">
              {(["servings", "grams"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  role="radio"
                  aria-checked={unit === option}
                  className={unit === option ? "selected" : undefined}
                  onClick={() => changeUnit(option)}
                >
                  {option === "servings" ? "Servings" : "Grams"}
                </button>
              ))}
            </div>
          )}

          <label className="field">
            <span className="field-label">{isRecipe ? "Portions" : unit === "grams" ? "Grams" : "Servings"}</span>
            <input
              type="number"
              inputMode="decimal"
              step="any"
              min="0.01"
              max={MAX_AMOUNT[unit]}
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              required
            />
          </label>

          <fieldset className="slot-choice">
            <legend className="field-label">Meal</legend>
            <div className="segmented four">
              {SLOTS.map((option) => (
                <button
                  key={option.key}
                  type="button"
                  role="radio"
                  aria-checked={slot === option.key}
                  className={slot === option.key ? "selected" : undefined}
                  onClick={() => setSlot(option.key)}
                >
                  {option.label}
                </button>
              ))}
            </div>
          </fieldset>

          {error && (
            <p className="errors" role="alert">
              {error}
            </p>
          )}

          <button type="submit" className="primary" disabled={saving}>
            {saving ? "Saving…" : "Save"}
          </button>
          <button type="button" className="danger-link" onClick={handleDelete} disabled={saving}>
            Remove from this day
          </button>
        </form>
      </div>
    </dialog>
  );
}
