import { formatGrams, formatKcal } from "../format";
import type { Recipe } from "../types";
import { Avatar, EditButton, MacroChips } from "./CardParts";

export default function RecipeCard({ recipe, onEdit }: { recipe: Recipe; onEdit: () => void }) {
  // Calculated by the backend: all lines added up, divided by servings_count.
  const portion = recipe.per_serving;
  const portions = formatGrams(recipe.servings_count);
  const ingredientNames = recipe.components
    .map((component) => component.food_item?.name ?? component.component_recipe?.name)
    .join(" · ");

  return (
    <li className="food">
      <div className="food-top">
        <Avatar name={recipe.name} />
        <div className="food-title">
          <p className="food-name">{recipe.name}</p>
          {recipe.description && <p className="food-brand recipe-description">{recipe.description}</p>}
        </div>
        {portion && (
          <div className="kcal-badge">
            <span className="kcal-value">{formatKcal(portion.kcal)}</span>
            <span className="kcal-unit">kcal</span>
          </div>
        )}
      </div>
      <div className="basis-row">
        <p className="basis">
          per portion · makes {portions} {recipe.servings_count === 1 ? "portion" : "portions"}
        </p>
        <EditButton name={recipe.name} onClick={onEdit} />
      </div>
      {portion && <MacroChips macros={portion} />}
      <p className="per-100g">{ingredientNames}</p>
    </li>
  );
}
