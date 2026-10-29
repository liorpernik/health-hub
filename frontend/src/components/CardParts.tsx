import { formatGrams } from "../format";
import type { Macros } from "../types";

// Small building blocks for cards (RecipeCard) and lists (FoodPicker).

const AVATAR_TONES = ["green", "orange", "blue", "pink", "yellow"];

// The first letter in a colored square; the same name always gets the same color.
export function Avatar({ name }: { name: string }) {
  let sum = 0;
  for (const char of name) sum += char.codePointAt(0) ?? 0;
  return (
    <span className={`avatar ${AVATAR_TONES[sum % AVATAR_TONES.length]}`} aria-hidden="true">
      {name.charAt(0)}
    </span>
  );
}

export function MacroChips({ macros }: { macros: Macros }) {
  return (
    <div className="chips">
      <span className="chip protein">
        <span className="chip-label">Protein</span> {formatGrams(macros.protein)} g
      </span>
      <span className="chip carbs">
        <span className="chip-label">Carbs</span> {formatGrams(macros.carbs)} g
      </span>
      <span className="chip fat">
        <span className="chip-label">Fat</span> {formatGrams(macros.fat)} g
      </span>
    </div>
  );
}

export function EditButton({ name, onClick }: { name: string; onClick: () => void }) {
  return (
    <button type="button" className="edit-button" onClick={onClick} aria-label={`Edit ${name}`}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4ZM13.5 6.5l4 4" />
      </svg>
      Edit
    </button>
  );
}
