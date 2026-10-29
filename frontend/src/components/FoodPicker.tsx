import { useEffect, useRef, useState, type FormEvent } from "react";
import { fetchFoods, searchFoods } from "../api";
import { formatGrams, formatKcal } from "../format";
import type { Food } from "../types";
import { EditButton } from "./CardParts";
import FoodSheet from "./FoodSheet";

// What the picker hands back: a food and how much of it, in grams or in servings.
export type PickedFood = { food: Food } & ({ amount_g: number } | { servings: number });

type Unit = "grams" | "servings";

// Same limits as RecipeComponentIn in the backend.
const MAX_AMOUNT: Record<Unit, number> = { grams: 10000, servings: 100 };
const START_AMOUNT: Record<Unit, string> = { grams: "100", servings: "1" };

// The results of one search, kept with the text they were searched for,
// so we can tell "still searching" apart from "nothing found".
type SearchResults = { query: string; foods: Food[] };

// The add/edit food sheet on top of the picker.
type FoodSheetState = { mode: "closed" } | { mode: "add" } | { mode: "edit"; food: Food };

// Replaces one food in a list by id (after an edit), keeping its place.
function replaceFood(foods: Food[], saved: Food): Food[] {
  return foods.map((food) => (food.id === saved.id ? saved : food));
}

type Props = { open: boolean; onClose: () => void; onPick: (picked: PickedFood) => void };

export default function FoodPicker({ open, onClose, onPick }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResults | null>(null);
  // Your own foods, shown while the search box is empty.
  const [myFoods, setMyFoods] = useState<Food[]>([]);
  const [searchError, setSearchError] = useState<string | null>(null);
  // The food being measured. null means we're on the search step.
  const [selected, setSelected] = useState<Food | null>(null);
  const [unit, setUnit] = useState<Unit>("grams");
  const [amount, setAmount] = useState("");
  const [foodSheet, setFoodSheet] = useState<FoodSheetState>({ mode: "closed" });

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      searchInputRef.current?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Load your foods each time the picker opens.
  useEffect(() => {
    if (!open) return;
    let ignore = false;
    fetchFoods()
      .then((foods) => {
        if (!ignore) setMyFoods(foods);
      })
      .catch((error: Error) => {
        if (!ignore) setSearchError(error.message);
      });
    return () => {
      ignore = true;
    };
  }, [open]);

  // Search 300 ms after the last keystroke instead of on every key.
  const trimmedQuery = query.trim();
  useEffect(() => {
    if (trimmedQuery === "") return; // the backend rejects an empty search
    let ignore = false;
    const timer = setTimeout(() => {
      searchFoods(trimmedQuery)
        .then((foods) => {
          if (ignore) return;
          setResults({ query: trimmedQuery, foods });
          setSearchError(null);
        })
        .catch((error: Error) => {
          if (!ignore) setSearchError(error.message);
        });
    }, 300);
    // Typing again cancels the waiting search, and ignores one already sent.
    return () => {
      ignore = true;
      clearTimeout(timer);
    };
  }, [trimmedQuery]);

  function selectFood(food: Food) {
    // Count in servings when the food has one ("3 eggs"), otherwise in grams.
    const startUnit: Unit = food.serving_g !== null ? "servings" : "grams";
    setSelected(food);
    setUnit(startUnit);
    setAmount(START_AMOUNT[startUnit]);
  }

  function changeUnit(newUnit: Unit) {
    setUnit(newUnit);
    setAmount(START_AMOUNT[newUnit]); // "100" servings or "1" gram would be wrong
  }

  function close() {
    setQuery("");
    setResults(null);
    setSearchError(null);
    setSelected(null);
    onClose();
  }

  function handleAdd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    const value = Number(amount);
    onPick(unit === "grams" ? { food: selected, amount_g: value } : { food: selected, servings: value });
    close();
  }

  function handleFoodSaved(saved: Food) {
    const wasAdding = foodSheet.mode === "add";
    setFoodSheet({ mode: "closed" });
    if (wasAdding) {
      setMyFoods((current) => [...current, saved].sort((a, b) => a.name.localeCompare(b.name)));
      selectFood(saved); // go straight to "How much?" for the new food
    } else {
      // Show the edited values wherever the food is listed.
      setMyFoods((current) => replaceFood(current, saved));
      setResults((current) => current && { ...current, foods: replaceFood(current.foods, saved) });
    }
  }

  function handleFoodDeleted() {
    if (foodSheet.mode !== "edit") return;
    const deletedId = foodSheet.food.id;
    setFoodSheet({ mode: "closed" });
    setMyFoods((current) => current.filter((food) => food.id !== deletedId));
    setResults((current) => current && { ...current, foods: current.foods.filter((food) => food.id !== deletedId) });
  }

  const isSearching = trimmedQuery !== "" && results?.query !== trimmedQuery && !searchError;
  // Empty search box: your foods. Otherwise: the search results (yours and shared).
  const foods = trimmedQuery === "" ? myFoods : (results?.foods ?? []);
  const editingFood = foodSheet.mode === "edit" ? foodSheet.food : undefined;

  return (
    <>
      <dialog
        ref={dialogRef}
        className="sheet picker"
        aria-labelledby="picker-title"
        onClose={close}
        onClick={(event) => {
          if (event.target === event.currentTarget) close();
        }}
      >
        <div className="sheet-body">
          <div className="sheet-header">
            {selected ? (
              <button type="button" className="icon-button" onClick={() => setSelected(null)} aria-label="Back to search">
                ‹
              </button>
            ) : null}
            <h2 id="picker-title">{selected ? "How much?" : "Add a food"}</h2>
            <button type="button" className="icon-button" onClick={close} aria-label="Close">
              ✕
            </button>
          </div>

          {selected ? (
            <form onSubmit={handleAdd}>
              <div className="picked-food">
                <p className="food-name">{selected.name}</p>
                <p className="basis">
                  {formatKcal(selected.kcal_100g)} kcal per 100 g
                  {selected.per_serving && selected.serving_g !== null
                    ? ` · ${formatKcal(selected.per_serving.kcal)} kcal per serving (${formatGrams(selected.serving_g)} g)`
                    : ""}
                </p>
              </div>

              {/* Servings are only possible when the food has a serving size (backend rule). */}
              {selected.serving_g !== null && (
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

              <div className="sheet-footer">
                <label className="field serving">
                  <span className="field-label">{unit === "grams" ? "Grams" : "Servings"}</span>
                  <input
                    type="number"
                    inputMode="decimal"
                    step="any"
                    min="0.01"
                    max={MAX_AMOUNT[unit]}
                    value={amount}
                    onChange={(event) => setAmount(event.target.value)}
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
              <input
                ref={searchInputRef}
                type="search"
                aria-label="Search foods"
                placeholder="Search foods, e.g. egg"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />

              {searchError && (
                <p className="errors" role="alert">
                  {searchError}
                </p>
              )}

              {trimmedQuery === "" && myFoods.length > 0 && <h3 className="list-title">Your foods</h3>}

              {isSearching && <p className="hint">Searching…</p>}

              {!isSearching && trimmedQuery !== "" && foods.length === 0 && !searchError && (
                <p className="hint">No foods match “{trimmedQuery}”.</p>
              )}

              {foods.length > 0 && (
                <ul className="pick-list">
                  {foods.map((food) => (
                    <li key={food.id}>
                      <button type="button" className="pick-row" onClick={() => selectFood(food)}>
                        <span className="pick-name">
                          {food.name}
                          {food.brand && <span className="pick-brand"> · {food.brand}</span>}
                        </span>
                        <span className="pick-meta">
                          {formatKcal(food.kcal_100g)} kcal / 100 g
                          {/* Shared foods come from a database, not from you. */}
                          {food.source !== "manual" && <span className="tag">{food.source}</span>}
                        </span>
                      </button>
                      {/* Only your own foods can be edited; shared ones belong to everyone. */}
                      {food.source === "manual" && (
                        <EditButton name={food.name} onClick={() => setFoodSheet({ mode: "edit", food })} />
                      )}
                    </li>
                  ))}
                </ul>
              )}

              <button type="button" className="link-button" onClick={() => setFoodSheet({ mode: "add" })}>
                + New food
              </button>
            </>
          )}
        </div>
      </dialog>

      {/* Outside the picker's <dialog>, so its clicks don't count as clicks on the picker's backdrop. */}
      <FoodSheet
        // A new key gives a fresh sheet, so the form starts from the right food (or empty).
        key={editingFood ? `edit-${editingFood.id}` : "add"}
        open={foodSheet.mode !== "closed"}
        food={editingFood}
        onClose={() => setFoodSheet({ mode: "closed" })}
        onSaved={handleFoodSaved}
        onDeleted={handleFoodDeleted}
      />
    </>
  );
}
