import { useEffect, useRef, useState, type FormEvent } from "react";
import { apiFetch, deleteFood } from "../api";
import type { FieldError, Food, FoodDraft } from "../types";

// The text inside each input. Inputs always hold text, even number inputs,
// so these become numbers only when sent to the API.
type FormValues = {
  name: string;
  brand: string;
  kcal_100g: string;
  protein_100g: string;
  carbs_100g: string;
  fat_100g: string;
  serving_g: string;
};

const EMPTY_FORM_VALUES: FormValues = {
  name: "",
  brand: "",
  kcal_100g: "",
  protein_100g: "",
  carbs_100g: "",
  fat_100g: "",
  serving_g: "",
};

// What the API receives: the name as text, the rest as numbers (or null).
type FoodJson = Record<keyof FormValues, string | number | null>;

const MACRO_FIELDS = [
  { key: "kcal_100g", label: "kcal", tone: "kcal" },
  { key: "protein_100g", label: "Protein", tone: "protein" },
  { key: "carbs_100g", label: "Carbs", tone: "carbs" },
  { key: "fat_100g", label: "Fat", tone: "fat" },
] as const;

// Friendly names for the field part of a 422 message.
const FIELD_LABELS: Record<string, string> = {
  name: "Name",
  brand: "Brand",
  kcal_100g: "Calories",
  protein_100g: "Protein",
  carbs_100g: "Carbs",
  fat_100g: "Fat",
  serving_g: "Serving size",
};

// An empty input becomes null, not 0: the backend rejects it for required
// macros, and it means "no serving size" for serving_g.
function inputToNumber(text: string): number | null {
  return text === "" ? null : Number(text);
}

// Edit mode starts from the food's current values, turned into input text.
function foodToFormValues(food: Food): FormValues {
  return {
    name: food.name,
    brand: food.brand ?? "",
    kcal_100g: String(food.kcal_100g),
    protein_100g: String(food.protein_100g),
    carbs_100g: String(food.carbs_100g),
    fat_100g: String(food.fat_100g),
    serving_g: food.serving_g === null ? "" : String(food.serving_g),
  };
}

// A missing number (null, or not in the draft at all) is an empty input.
function numberToInput(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

// Adding from a draft: a barcode scan's has no macros (they stay empty), a label photo's has them.
function draftToFormValues(draft: FoodDraft): FormValues {
  return {
    name: draft.name,
    brand: draft.brand ?? "",
    kcal_100g: numberToInput(draft.kcal_100g),
    protein_100g: numberToInput(draft.protein_100g),
    carbs_100g: numberToInput(draft.carbs_100g),
    fat_100g: numberToInput(draft.fat_100g),
    serving_g: numberToInput(draft.serving_g),
  };
}

// All fields, ready to send: used when adding a new food.
// An empty brand is sent as "" and stored as NULL by the backend.
function formValuesToJson(values: FormValues): FoodJson {
  return {
    name: values.name,
    brand: values.brand,
    kcal_100g: inputToNumber(values.kcal_100g),
    protein_100g: inputToNumber(values.protein_100g),
    carbs_100g: inputToNumber(values.carbs_100g),
    fat_100g: inputToNumber(values.fat_100g),
    serving_g: inputToNumber(values.serving_g),
  };
}

// Only the fields the user changed, ready to send: used when editing.
// Example: only protein was edited → { protein_100g: 12.5 }.
function changedValuesToJson(current: FormValues, original: FormValues): Partial<FoodJson> {
  const allFields = formValuesToJson(current);
  const changed: Partial<FoodJson> = {};
  for (const field of Object.keys(current) as (keyof FormValues)[]) {
    if (current[field] !== original[field]) {
      changed[field] = allFields[field];
    }
  }
  return changed;
}

// With `food`: edit that food (PATCH). Without: add a new one (POST).
// `barcode` (adding only): a scanned barcode OpenFoodFacts couldn't give us; saved with the new food,
// so the next scan finds it. `draft` (adding only): what OpenFoodFacts did know, or what a label photo
// says, to start the form with.
// `onSaved` gets the food as the API returned it, so a caller can use it right away.
// `onDeleted` is only needed where deleting makes sense (edit mode).
type Props = {
  open: boolean;
  food?: Food;
  barcode?: string;
  draft?: FoodDraft;
  onClose: () => void;
  onSaved: (food: Food) => void;
  onDeleted?: () => void;
};

export default function FoodSheet({ open, food, barcode, draft, onClose, onSaved, onDeleted }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const isEditing = food !== undefined;
  // What the form started with: the food's values when editing, empty (or the draft) when adding.
  const originalValues = food ? foodToFormValues(food) : EMPTY_FORM_VALUES;
  const [formValues, setFormValues] = useState<FormValues>(() =>
    !food && draft ? draftToFormValues(draft) : originalValues,
  );
  const [errors, setErrors] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      nameInputRef.current?.focus(); // showModal would focus the first button (✕) otherwise
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);

  function updateField(field: keyof FormValues, text: string) {
    setFormValues((current) => ({ ...current, [field]: text }));
  }

  function close() {
    setErrors([]);
    onClose();
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const requestBody = isEditing
      ? changedValuesToJson(formValues, originalValues)
      : { ...formValuesToJson(formValues), barcode: barcode ?? null };
    if (isEditing && Object.keys(requestBody).length === 0) {
      close(); // nothing changed, so there is nothing to save
      return;
    }

    setSaving(true);
    setErrors([]);
    try {
      // apiFetch, not fetch: it adds the login token.
      const response = await apiFetch(isEditing ? `/api/foods/${food.id}` : "/api/foods", {
        method: isEditing ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      });
      if (response.status === 422) {
        const errorBody: { detail: FieldError[] } = await response.json();
        setErrors(
          errorBody.detail.map((error) => {
            const field = String(error.loc.at(-1));
            return `${FIELD_LABELS[field] ?? field}: ${error.msg}`;
          }),
        );
        return;
      }
      if (response.status === 404) {
        setErrors(["This food can't be edited (not found, or not yours)"]);
        return;
      }
      if (!response.ok) {
        setErrors([`Could not save (${response.status})`]);
        return;
      }
      const savedFood: Food = await response.json();
      if (!isEditing) setFormValues(EMPTY_FORM_VALUES);
      onSaved(savedFood);
    } catch {
      setErrors(["Could not reach the server"]);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!food || !onDeleted) return;
    if (!window.confirm(`Delete "${food.name}"?`)) return;

    setSaving(true);
    setErrors([]);
    try {
      await deleteFood(food.id);
      onDeleted();
    } catch (error) {
      // e.g. 409: "This food is used in a recipe or a logged day"
      setErrors([error instanceof Error ? error.message : "Could not delete"]);
    } finally {
      setSaving(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      className="sheet"
      aria-labelledby="sheet-title"
      onClose={close}
      // A click on the dialog element itself (not its content) is a click on the backdrop.
      onClick={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div className="sheet-body">
        <div className="sheet-header">
          <h2 id="sheet-title">{isEditing ? "Edit food" : "Add a food"}</h2>
          <button type="button" className="icon-button" onClick={close} aria-label="Close">
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <input
            ref={nameInputRef}
            className="name-input"
            aria-label="Name"
            value={formValues.name}
            onChange={(event) => updateField("name", event.target.value)}
            placeholder="Food name, e.g. Egg, size M"
            required
          />
          <input
            aria-label="Brand"
            value={formValues.brand}
            onChange={(event) => updateField("brand", event.target.value)}
            placeholder="Brand (optional)"
          />
          {!isEditing && barcode && (
            <p className="hint">
              {draft
                ? "OpenFoodFacts has this product without nutrition facts: copy them from the package."
                : `Barcode ${barcode}: copy the values from the package.`}
            </p>
          )}
          {!isEditing && !barcode && draft && (
            <p className="hint">Read from the label photo: check the numbers against the package before saving.</p>
          )}

          <fieldset className="macros">
            <legend>Per 100 g</legend>
            {MACRO_FIELDS.map((macro) => (
              <label className="field" key={macro.key}>
                <span className="field-label">
                  <span className={`dot ${macro.tone}`} />
                  {macro.label}
                </span>
                <input
                  type="number"
                  inputMode="decimal"
                  step="any"
                  min="0"
                  value={formValues[macro.key]}
                  onChange={(event) => updateField(macro.key, event.target.value)}
                  placeholder="0"
                  required
                />
              </label>
            ))}
          </fieldset>

          <div className="sheet-footer">
            <label className="field serving">
              <span className="field-label">
                Serving <span className="unit">g · optional</span>
              </span>
              <input
                type="number"
                inputMode="decimal"
                step="any"
                min="0"
                value={formValues.serving_g}
                onChange={(event) => updateField("serving_g", event.target.value)}
                placeholder="e.g. 50"
              />
            </label>
            <button type="submit" className="primary" disabled={saving}>
              {saving ? "Saving…" : isEditing ? "Save changes" : "Add food"}
            </button>
          </div>

          {errors.length > 0 && (
            <ul className="errors" role="alert">
              {errors.map((error) => (
                <li key={error}>{error}</li>
              ))}
            </ul>
          )}

          {isEditing && onDeleted && (
            <button type="button" className="danger-link" onClick={handleDelete} disabled={saving}>
              Delete food
            </button>
          )}
        </form>
      </div>
    </dialog>
  );
}
