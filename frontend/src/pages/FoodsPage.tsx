import { useEffect, useState } from "react";
import { fetchFoods } from "../api";
import FoodCard from "../components/FoodCard";
import FoodSheet from "../components/FoodSheet";
import type { Food } from "../types";

// Which sheet is open: none, "add a food", or "edit this food".
type SheetState = { mode: "closed" } | { mode: "add" } | { mode: "edit"; food: Food };

export default function FoodsPage() {
  const [foods, setFoods] = useState<Food[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [sheet, setSheet] = useState<SheetState>({ mode: "closed" });

  useEffect(() => {
    // Ignore a response that arrives after this effect was cleaned up.
    let ignore = false;
    fetchFoods()
      .then((result) => {
        if (!ignore) setFoods(result);
      })
      .catch((error: Error) => {
        if (!ignore) setLoadError(error.message);
      });
    return () => {
      ignore = true;
    };
  }, []);

  async function handleSaved() {
    setSheet({ mode: "closed" });
    try {
      setFoods(await fetchFoods());
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load foods");
    }
  }

  const editingFood = sheet.mode === "edit" ? sheet.food : undefined;

  return (
    <>
      <header className="page-header">
        <p className="eyebrow">Library</p>
        <div className="title-row">
          <h1>Foods</h1>
          {foods.length > 0 && <span className="count">{foods.length}</span>}
        </div>
      </header>

      {loadError && (
        <p className="errors" role="alert">
          {loadError}
        </p>
      )}

      {foods.length === 0 && !loadError ? (
        <div className="empty">
          <p className="empty-title">No foods yet</p>
          <p>Tap + to add your first one.</p>
        </div>
      ) : (
        <ul className="foods">
          {foods.map((food) => (
            <FoodCard
              key={food.id}
              food={food}
              // Shared foods (OpenFoodFacts, USDA) belong to everyone, so only manual ones are editable.
              onEdit={food.source === "manual" ? () => setSheet({ mode: "edit", food }) : undefined}
            />
          ))}
        </ul>
      )}

      <button type="button" className="fab" onClick={() => setSheet({ mode: "add" })} aria-label="Add a food">
        +
      </button>

      <FoodSheet
        // A new key gives a fresh sheet, so the form starts from the right food (or empty).
        key={editingFood ? `edit-${editingFood.id}` : "add"}
        open={sheet.mode !== "closed"}
        food={editingFood}
        onClose={() => setSheet({ mode: "closed" })}
        onSaved={handleSaved}
      />
    </>
  );
}
