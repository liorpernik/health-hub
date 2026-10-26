import { formatGrams, formatKcal } from "../format";
import type { Food, Macros } from "../types";

const AVATAR_TONES = ["green", "orange", "blue", "pink", "yellow"];

// The same name always gets the same avatar color.
function avatarTone(name: string): string {
  let sum = 0;
  for (const char of name) sum += char.codePointAt(0) ?? 0;
  return AVATAR_TONES[sum % AVATAR_TONES.length];
}

function MacroChips({ macros }: { macros: Macros }) {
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

// `onEdit` is only given when the food may be edited (your own manual foods).
export default function FoodCard({ food, onEdit }: { food: Food; onEdit?: () => void }) {
  const per100g: Macros = {
    kcal: food.kcal_100g,
    protein: food.protein_100g,
    carbs: food.carbs_100g,
    fat: food.fat_100g,
  };
  // Lead with the serving when there is one; 100 g is always shown below.
  const main = food.per_serving ?? per100g;
  const mainLabel =
    food.per_serving && food.serving_g !== null ? `per serving · ${formatGrams(food.serving_g)} g` : "per 100 g";

  return (
    <li className="food">
      <div className="food-top">
        <span className={`avatar ${avatarTone(food.name)}`} aria-hidden="true">
          {food.name.charAt(0)}
        </span>
        <div className="food-title">
          <p className="food-name">{food.name}</p>
          {food.brand && <p className="food-brand">{food.brand}</p>}
        </div>
        <div className="kcal-badge">
          <span className="kcal-value">{formatKcal(main.kcal)}</span>
          <span className="kcal-unit">kcal</span>
        </div>
      </div>
      <div className="basis-row">
        <p className="basis">{mainLabel}</p>
        {onEdit && (
          <button type="button" className="edit-button" onClick={onEdit} aria-label={`Edit ${food.name}`}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4ZM13.5 6.5l4 4" />
            </svg>
            Edit
          </button>
        )}
      </div>
      <MacroChips macros={main} />
      {food.per_serving && (
        <p className="per-100g">
          100 g: {formatKcal(per100g.kcal)} kcal · P {formatGrams(per100g.protein)} · C{" "}
          {formatGrams(per100g.carbs)} · F {formatGrams(per100g.fat)}
        </p>
      )}
    </li>
  );
}
