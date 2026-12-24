import { useEffect, useRef, useState, type FormEvent } from "react";
import { archiveRecipe, createRecipe, updateRecipe } from "../api";
import { formatAmount } from "../format";
import type { Recipe, RecipeComponent, RecipeComponentInput, RecipeInput } from "../types";
import FoodPicker, { type PickedFood } from "./FoodPicker";

// One ingredient line on screen, before it is saved: a picked food, or a recipe in portions.
// It keeps the whole food/recipe (not just its id) so the line can show its name.
type DraftLine = PickedFood | { recipe: Recipe; servings: number };

// Saved line (from the API) → draft line. The backend guarantees which fields are set.
function componentToLine(component: RecipeComponent): DraftLine {
  if (component.food_item) {
    return component.amount_g !== null
      ? { food: component.food_item, amount_g: component.amount_g }
      : { food: component.food_item, servings: component.servings! };
  }
  return { recipe: component.component_recipe!, servings: component.servings! };
}

// Draft line → what the API expects (RecipeComponentIn).
function lineToInput(line: DraftLine): RecipeComponentInput {
  if ("recipe" in line) return { component_recipe_id: line.recipe.id, servings: line.servings };
  if ("amount_g" in line) return { food_item_id: line.food.id, amount_g: line.amount_g };
  return { food_item_id: line.food.id, servings: line.servings };
}

function lineName(line: DraftLine): string {
  return "recipe" in line ? line.recipe.name : line.food.name;
}

// "150 g", "3 × 50 g" or "2 portions".
function lineAmount(line: DraftLine): string {
  if ("recipe" in line) return formatAmount(null, line.servings, null);
  if ("amount_g" in line) return formatAmount(line.amount_g, null, null);
  return formatAmount(null, line.servings, line.food.serving_g);
}

// With `recipe`: edit it (PATCH). Without: create a new one (POST).
// `recipes` is the user's list, used for "+ Add recipe".
type Props = {
  open: boolean;
  recipe?: Recipe;
  recipes: Recipe[];
  onClose: () => void;
  onSaved: () => void;
};

export default function RecipeSheet({ open, recipe, recipes, onClose, onSaved }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(recipe?.name ?? "");
  const [description, setDescription] = useState(recipe?.description ?? "");
  const [servingsCount, setServingsCount] = useState(String(recipe?.servings_count ?? 1));
  const [lines, setLines] = useState<DraftLine[]>(recipe ? recipe.components.map(componentToLine) : []);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [foodPickerOpen, setFoodPickerOpen] = useState(false);
  // The "+ Add recipe" row: which recipe is chosen, and how many portions.
  const [addingRecipe, setAddingRecipe] = useState(false);
  const [chosenRecipeId, setChosenRecipeId] = useState("");
  const [chosenPortions, setChosenPortions] = useState("1");

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      nameInputRef.current?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Nesting is one level only (backend Rules A and B), so offer only what the API would accept:
  // - a recipe used inside another recipe can't get recipes of its own;
  // - only recipes made of foods can be added, and never this recipe itself.
  const usedInsideAnother =
    recipe !== undefined &&
    recipes.some((other) => other.components.some((component) => component.component_recipe_id === recipe.id));
  const addableRecipes = usedInsideAnother
    ? []
    : recipes.filter(
        (other) =>
          other.id !== recipe?.id && other.components.every((component) => component.component_recipe_id === null),
      );

  function addLine(line: DraftLine) {
    setLines((current) => [...current, line]);
    setError(null); // an "Add at least 2 ingredients" from before would be out of date
  }

  function addRecipeLine() {
    const chosen = addableRecipes.find((other) => other.id === Number(chosenRecipeId));
    const portions = Number(chosenPortions);
    if (!chosen || !(portions > 0)) return;
    addLine({ recipe: chosen, servings: portions });
    setAddingRecipe(false);
    setChosenRecipeId("");
    setChosenPortions("1");
  }

  function removeLine(index: number) {
    setLines((current) => current.filter((_, i) => i !== index));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (lines.length < 2) {
      setError("Add at least 2 ingredients"); // same rule as the backend
      return;
    }

    const body: RecipeInput = {
      name,
      description: description.trim() || null,
      servings_count: Number(servingsCount),
      components: lines.map(lineToInput),
    };
    setSaving(true);
    setError(null);
    try {
      // Editing sends everything: the components list is replaced as a whole anyway.
      if (recipe) await updateRecipe(recipe.id, body);
      else await createRecipe(body);
      onSaved();
    } catch (error) {
      // e.g. "'Lunch plate' already contains recipes; nesting is one level only"
      setError(error instanceof Error ? error.message : "Could not save");
    } finally {
      setSaving(false);
    }
  }

  async function handleArchive() {
    if (!recipe || !window.confirm(`Delete "${recipe.name}"?`)) return;
    setSaving(true);
    setError(null);
    try {
      await archiveRecipe(recipe.id);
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
        className="sheet recipe-sheet"
        aria-labelledby="recipe-sheet-title"
        onClose={onClose}
        onClick={(event) => {
          if (event.target === event.currentTarget) onClose();
        }}
      >
        <div className="sheet-body">
          <div className="sheet-header">
            <h2 id="recipe-sheet-title">{recipe ? "Edit recipe" : "New recipe"}</h2>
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
              placeholder="Recipe name, e.g. Shakshuka"
              required
            />
            <textarea
              aria-label="Description"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="Description or steps (optional)"
              rows={2}
            />
            <label className="field portions-field">
              <span className="field-label">
                Makes <span className="unit">portions</span>
              </span>
              <input
                type="number"
                inputMode="decimal"
                step="any"
                min="0.01"
                max="100"
                value={servingsCount}
                onChange={(event) => setServingsCount(event.target.value)}
                required
              />
            </label>

            <section className="ingredients" aria-labelledby="ingredients-title">
              <h3 id="ingredients-title">Ingredients</h3>
              {lines.length === 0 ? (
                <p className="hint">No ingredients yet. A recipe needs at least 2.</p>
              ) : (
                <ul className="lines">
                  {lines.map((line, index) => (
                    <li key={index} className="line">
                      <span className="line-name">{lineName(line)}</span>
                      <span className="line-amount">{lineAmount(line)}</span>
                      <button
                        type="button"
                        className="icon-button"
                        onClick={() => removeLine(index)}
                        aria-label={`Remove ${lineName(line)}`}
                      >
                        ✕
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              {addingRecipe ? (
                <div className="add-recipe">
                  <select
                    aria-label="Recipe"
                    value={chosenRecipeId}
                    onChange={(event) => setChosenRecipeId(event.target.value)}
                  >
                    <option value="">Choose a recipe…</option>
                    {addableRecipes.map((other) => (
                      <option key={other.id} value={other.id}>
                        {other.name}
                      </option>
                    ))}
                  </select>
                  <input
                    type="number"
                    inputMode="decimal"
                    step="any"
                    min="0.01"
                    max="100"
                    aria-label="Portions"
                    value={chosenPortions}
                    onChange={(event) => setChosenPortions(event.target.value)}
                  />
                  <button type="button" className="primary" onClick={addRecipeLine} disabled={!chosenRecipeId}>
                    Add
                  </button>
                </div>
              ) : (
                <div className="line-actions">
                  <button type="button" className="link-button" onClick={() => setFoodPickerOpen(true)}>
                    + Add food
                  </button>
                  {addableRecipes.length > 0 && (
                    <button type="button" className="link-button" onClick={() => setAddingRecipe(true)}>
                      + Add recipe
                    </button>
                  )}
                </div>
              )}
            </section>

            {error && (
              <p className="errors" role="alert">
                {error}
              </p>
            )}

            <button type="submit" className="primary" disabled={saving}>
              {saving ? "Saving…" : recipe ? "Save changes" : "Save recipe"}
            </button>
            {recipe && (
              <button type="button" className="danger-link" onClick={handleArchive} disabled={saving}>
                Delete recipe
              </button>
            )}
          </form>
        </div>
      </dialog>

      {/* Outside the sheet's <dialog>, so its clicks don't count as clicks on this sheet's backdrop. */}
      <FoodPicker
        open={foodPickerOpen}
        onClose={() => setFoodPickerOpen(false)}
        onPick={addLine}
      />
    </>
  );
}
