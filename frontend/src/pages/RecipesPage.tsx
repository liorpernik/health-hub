import { useEffect, useState } from "react";
import { fetchRecipes } from "../api";
import RecipeCard from "../components/RecipeCard";
import RecipeSheet from "../components/RecipeSheet";
import type { Recipe } from "../types";

// Which sheet is open: none, "new recipe", or "edit this recipe".
type SheetState = { mode: "closed" } | { mode: "add" } | { mode: "edit"; recipe: Recipe };

export default function RecipesPage() {
  const [recipes, setRecipes] = useState<Recipe[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [sheet, setSheet] = useState<SheetState>({ mode: "closed" });
  // Counts how many times a sheet was opened. Used as its key, so each opening starts a fresh form.
  const [sheetOpenings, setSheetOpenings] = useState(0);

  useEffect(() => {
    // Ignore a response that arrives after this effect was cleaned up.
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
  }, []);

  function openSheet(state: SheetState) {
    setSheetOpenings((count) => count + 1);
    setSheet(state);
  }

  async function handleSaved() {
    setSheet({ mode: "closed" });
    try {
      setRecipes(await fetchRecipes()); // reload: the backend recalculated the macros
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load recipes");
    }
  }

  return (
    <>
      <header className="page-header">
        <p className="eyebrow">Library</p>
        <div className="title-row">
          <h1>Recipes</h1>
          {recipes.length > 0 && <span className="count">{recipes.length}</span>}
        </div>
      </header>

      {loadError && (
        <p className="errors" role="alert">
          {loadError}
        </p>
      )}

      {recipes.length === 0 && !loadError ? (
        <div className="empty">
          <p className="empty-title">No recipes yet</p>
          <p>Tap + to combine foods into a recipe.</p>
        </div>
      ) : (
        <ul className="foods">
          {recipes.map((recipe) => (
            <RecipeCard key={recipe.id} recipe={recipe} onEdit={() => openSheet({ mode: "edit", recipe })} />
          ))}
        </ul>
      )}

      <button type="button" className="fab" onClick={() => openSheet({ mode: "add" })} aria-label="New recipe">
        +
      </button>

      <RecipeSheet
        key={sheetOpenings}
        open={sheet.mode !== "closed"}
        recipe={sheet.mode === "edit" ? sheet.recipe : undefined}
        recipes={recipes}
        onClose={() => setSheet({ mode: "closed" })}
        onSaved={handleSaved}
      />
    </>
  );
}
