import { useEffect, useRef, useState, type FormEvent } from "react";
import { fetchRecipes } from "../api";
import { formatKcal } from "../format";
import type { Recipe } from "../types";
import { EditButton } from "./CardParts";
import RecipeSheet from "./RecipeSheet";

type Props = { open: boolean; onClose: () => void; onPick: (picked: { recipe: Recipe; servings: number }) => void };

// Which recipe sheet is open: none, "new recipe", or "edit this recipe".
type RecipeSheetState = { mode: "closed" } | { mode: "add" } | { mode: "edit"; recipe: Recipe };

// Choose one of your recipes, then how many portions. Recipes are also created and edited here.
export default function RecipePicker({ open, onClose, onPick }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [recipes, setRecipes] = useState<Recipe[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  // The recipe being measured. null means we're on the list.
  const [selected, setSelected] = useState<Recipe | null>(null);
  const [portions, setPortions] = useState("1");
  const [recipeSheet, setRecipeSheet] = useState<RecipeSheetState>({ mode: "closed" });
  // Counts how many times the recipe sheet was opened. Used as its key, so each opening starts a fresh form.
  const [sheetOpenings, setSheetOpenings] = useState(0);

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Load your recipes each time the picker opens.
  useEffect(() => {
    if (!open) return;
    let ignore = false;
    fetchRecipes()
      .then((result) => {
        if (!ignore) setRecipes(result);
      })
      .catch((error: Error) => {
        if (!ignore) setLoadError(error.message);
      });
    return () => {
      ignore = true;
    };
  }, [open]);

  function close() {
    setSelected(null);
    setPortions("1");
    onClose();
  }

  function openRecipeSheet(state: RecipeSheetState) {
    setSheetOpenings((count) => count + 1);
    setRecipeSheet(state);
  }

  // After a save or a delete. Reload: the backend recalculated the macros, and a deleted recipe is gone.
  async function handleRecipeSaved() {
    setRecipeSheet({ mode: "closed" });
    try {
      setRecipes(await fetchRecipes());
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load recipes");
    }
  }

  function handleAdd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    onPick({ recipe: selected, servings: Number(portions) });
    close();
  }

  return (
    <>
      <dialog
        ref={dialogRef}
        className="sheet picker"
        aria-labelledby="recipe-picker-title"
        onClose={close}
        onClick={(event) => {
          if (event.target === event.currentTarget) close();
        }}
      >
        <div className="sheet-body">
          <div className="sheet-header">
            {selected && (
              <button
                type="button"
                className="icon-button"
                onClick={() => setSelected(null)}
                aria-label="Back to recipes"
              >
                ‹
              </button>
            )}
            <h2 id="recipe-picker-title">{selected ? "How many portions?" : "Add a recipe"}</h2>
            <button type="button" className="icon-button" onClick={close} aria-label="Close">
              ✕
            </button>
          </div>

          {selected ? (
            <form onSubmit={handleAdd}>
              <div className="picked-food">
                <p className="food-name">{selected.name}</p>
                {selected.per_serving && (
                  <p className="basis">{formatKcal(selected.per_serving.kcal)} kcal per portion</p>
                )}
              </div>
              <div className="sheet-footer">
                <label className="field serving">
                  <span className="field-label">Portions</span>
                  <input
                    type="number"
                    inputMode="decimal"
                    step="any"
                    min="0.01"
                    max="100"
                    value={portions}
                    onChange={(event) => setPortions(event.target.value)}
                    required
                    autoFocus
                  />
                </label>
                <button type="submit" className="primary">
                  Add
                </button>
              </div>
            </form>
          ) : (
            <>
              {loadError && (
                <p className="errors" role="alert">
                  {loadError}
                </p>
              )}
              {recipes?.length === 0 && (
                <p className="hint">No recipes yet. Combine foods into one with + New recipe.</p>
              )}
              {recipes && recipes.length > 0 && (
                <ul className="pick-list">
                  {recipes.map((recipe) => (
                    <li key={recipe.id}>
                      <button type="button" className="pick-row" onClick={() => setSelected(recipe)}>
                        <span className="pick-name">{recipe.name}</span>
                        {recipe.per_serving && (
                          <span className="pick-meta">{formatKcal(recipe.per_serving.kcal)} kcal / portion</span>
                        )}
                      </button>
                      <EditButton name={recipe.name} onClick={() => openRecipeSheet({ mode: "edit", recipe })} />
                    </li>
                  ))}
                </ul>
              )}
              <button type="button" className="link-button" onClick={() => openRecipeSheet({ mode: "add" })}>
                + New recipe
              </button>
            </>
          )}
        </div>
      </dialog>

      {/* Outside the picker's <dialog>, so its clicks don't count as clicks on the picker's backdrop. */}
      <RecipeSheet
        key={sheetOpenings}
        open={recipeSheet.mode !== "closed"}
        recipe={recipeSheet.mode === "edit" ? recipeSheet.recipe : undefined}
        recipes={recipes ?? []}
        onClose={() => setRecipeSheet({ mode: "closed" })}
        onSaved={handleRecipeSaved}
      />
    </>
  );
}
