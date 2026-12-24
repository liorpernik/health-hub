import { formatGrams } from "../format";
import type { Macros } from "../types";

// Small building blocks shared by the pickers, Today and the meal assistant.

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
