import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  ApiError,
  fetchFoods,
  fetchLastAmount,
  lookUpBarcode,
  scanLabel,
  searchFoods,
  searchOpenFoodFacts,
} from "../api";
import { formatGrams, formatKcal } from "../format";
import { shrinkPhoto } from "../photo";
import type { Food, FoodDraft, OpenFoodFactsProduct } from "../types";
import BarcodeScanner from "./BarcodeScanner";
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

// The add/edit food sheet on top of the picker. Adding after a scan carries the barcode,
// and the draft when OpenFoodFacts knew the product but not its nutrition facts.
// After a label photo it carries that photo's draft, and `labelScan` numbers it so each photo gets a fresh form.
type FoodSheetState =
  | { mode: "closed" }
  | { mode: "add"; barcode?: string; draft?: FoodDraft; labelScan?: number }
  | { mode: "edit"; food: Food };

// Where a barcode lookup is. "missing": OpenFoodFacts can't give us the food, so you can add it yourself.
type BarcodeStatus =
  | { state: "idle" }
  | { state: "looking"; barcode: string }
  | { state: "missing"; barcode: string; message: string }
  | { state: "failed"; message: string };

// The OpenFoodFacts search, kept with the text it was for: shown only while the box still has that text.
type OffSearch =
  | { state: "idle" }
  | { state: "searching"; query: string }
  | { state: "done"; query: string; products: OpenFoodFactsProduct[] }
  | { state: "failed"; query: string; message: string };

// Where reading a label photo is. Its answer opens the "Add a food" form, so there's no "done" state.
type LabelStatus = { state: "idle" } | { state: "reading" } | { state: "failed"; message: string };

// A simple barcode drawn inline, like the tab icons.
const BARCODE_ICON = "M4 6v12M7 6v12M10 6v12M14 6v12M16 6v12M20 6v12";
// A label: a page with lines of text.
const LABEL_ICON = "M6 3h12v18H6zM9 8h6M9 12h6M9 16h4";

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
  const [scanning, setScanning] = useState(false);
  const [barcodeStatus, setBarcodeStatus] = useState<BarcodeStatus>({ state: "idle" });
  const [offSearch, setOffSearch] = useState<OffSearch>({ state: "idle" });
  const [labelStatus, setLabelStatus] = useState<LabelStatus>({ state: "idle" });
  // The hidden file input the label button opens: on a phone it offers the camera or the photo library.
  const labelInputRef = useRef<HTMLInputElement>(null);
  // Counts suggestions, so a late "last amount" never overwrites what you typed or another food's amount.
  const suggestionCount = useRef(0);
  // Counts lookups, so an answer that arrives after closing the picker (or a newer scan) is ignored.
  const lookupCount = useRef(0);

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

    // Then, if you logged this food before, switch to that amount. The defaults show meanwhile,
    // and no history (null) or a failed request just keeps them.
    const suggestion = ++suggestionCount.current;
    fetchLastAmount(food.id)
      .then((last) => {
        if (suggestion !== suggestionCount.current || !last) return;
        // Servings only if the food still has a serving size; otherwise grams, if that's how it was logged.
        if (last.servings !== null && food.serving_g !== null) {
          setUnit("servings");
          setAmount(String(last.servings));
        } else if (last.amount_g !== null) {
          setUnit("grams");
          setAmount(String(last.amount_g));
        }
      })
      .catch(() => {}); // only a suggestion: logging works without it
  }

  // You chose the amount yourself, so a suggestion still on its way must not replace it.
  function ignoreSuggestion() {
    suggestionCount.current++;
  }

  function changeUnit(newUnit: Unit) {
    ignoreSuggestion();
    setUnit(newUnit);
    setAmount(START_AMOUNT[newUnit]); // "100" servings or "1" gram would be wrong
  }

  function close() {
    setQuery("");
    setResults(null);
    setSearchError(null);
    setSelected(null);
    setBarcodeStatus({ state: "idle" });
    setOffSearch({ state: "idle" });
    setLabelStatus({ state: "idle" });
    lookupCount.current++;
    ignoreSuggestion();
    onClose();
  }

  function handleBarcode(barcode: string) {
    setScanning(false);
    setLabelStatus({ state: "idle" });
    setBarcodeStatus({ state: "looking", barcode });
    const lookup = ++lookupCount.current;
    lookUpBarcode(barcode)
      .then((food) => {
        if (lookup !== lookupCount.current) return;
        setBarcodeStatus({ state: "idle" });
        selectFood(food); // straight to "How much?"
      })
      .catch((error: Error) => {
        if (lookup !== lookupCount.current) return;
        if (error instanceof ApiError && error.status === 404) {
          setBarcodeStatus({ state: "missing", barcode, message: `OpenFoodFacts doesn't know barcode ${barcode}.` });
        } else if (error instanceof ApiError && error.status === 422) {
          // OpenFoodFacts has the product but not its macros: open the form with what it knows.
          const draft = (error.detail as { draft?: FoodDraft } | undefined)?.draft;
          setBarcodeStatus({ state: "idle" });
          setFoodSheet({ mode: "add", barcode, draft });
        } else {
          setBarcodeStatus({ state: "failed", message: error.message });
        }
      });
  }

  // A label photo was taken or chosen: shrink it, have the backend read it, then open the form filled in.
  // Nothing is saved until you check the numbers and tap "Add food".
  async function handleLabelPhoto(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // so choosing the same photo again still counts as a change
    if (!file) return; // the camera or library was closed without a photo

    setBarcodeStatus({ state: "idle" });
    setLabelStatus({ state: "reading" });
    // Shares the lookup counter with barcodes: closing the picker or a newer scan ignores this answer.
    const lookup = ++lookupCount.current;
    try {
      const draft = await scanLabel(await shrinkPhoto(file));
      if (lookup !== lookupCount.current) return;
      setLabelStatus({ state: "idle" });
      setFoodSheet({ mode: "add", draft, labelScan: lookup });
    } catch (error) {
      if (lookup !== lookupCount.current) return;
      // e.g. 422: "The label is unreadable or isn't a nutrition label"
      setLabelStatus({ state: "failed", message: error instanceof Error ? error.message : "Could not read the label" });
    }
  }

  // Only on a tap: OpenFoodFacts allows few searches a minute.
  function handleOffSearch() {
    const searchedQuery = trimmedQuery;
    setOffSearch({ state: "searching", query: searchedQuery });
    searchOpenFoodFacts(searchedQuery)
      .then((products) => setOffSearch({ state: "done", query: searchedQuery, products }))
      .catch((error: Error) => setOffSearch({ state: "failed", query: searchedQuery, message: error.message }));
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
    setBarcodeStatus({ state: "idle" });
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
  const addingBarcode = foodSheet.mode === "add" ? foodSheet.barcode : undefined;
  const addingDraft = foodSheet.mode === "add" ? foodSheet.draft : undefined;
  const addingLabelScan = foodSheet.mode === "add" ? foodSheet.labelScan : undefined;
  // The OpenFoodFacts search for what's in the box now; an older one is hidden, and the button comes back.
  const currentOffSearch = offSearch.state !== "idle" && offSearch.query === trimmedQuery ? offSearch : null;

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
                    onChange={(event) => {
                      ignoreSuggestion();
                      setAmount(event.target.value);
                    }}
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
              <div className="search-row">
                <input
                  ref={searchInputRef}
                  type="search"
                  aria-label="Search foods"
                  placeholder="Search foods, e.g. egg"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                />
                <button type="button" className="scan-button" onClick={() => setScanning(true)} aria-label="Scan a barcode">
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d={BARCODE_ICON} />
                  </svg>
                </button>
                <button
                  type="button"
                  className="scan-button"
                  onClick={() => labelInputRef.current?.click()}
                  disabled={labelStatus.state === "reading"}
                  aria-label="Photograph a nutrition label"
                >
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d={LABEL_ICON} />
                  </svg>
                </button>
                <input ref={labelInputRef} type="file" accept="image/*" hidden onChange={handleLabelPhoto} />
              </div>

              {labelStatus.state === "reading" && <p className="hint">Reading the label…</p>}
              {labelStatus.state === "failed" && (
                <p className="errors" role="alert">
                  {labelStatus.message}
                </p>
              )}

              {searchError && (
                <p className="errors" role="alert">
                  {searchError}
                </p>
              )}

              {barcodeStatus.state === "looking" && <p className="hint">Looking up {barcodeStatus.barcode}…</p>}
              {barcodeStatus.state === "failed" && (
                <p className="errors" role="alert">
                  {barcodeStatus.message}
                </p>
              )}
              {barcodeStatus.state === "missing" && (
                <div className="barcode-missing" role="status">
                  <p className="hint">{barcodeStatus.message}</p>
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => setFoodSheet({ mode: "add", barcode: barcodeStatus.barcode })}
                  >
                    + Add it yourself
                  </button>
                </div>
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

              {/* Your database first; OpenFoodFacts only when you ask, for products it doesn't have yet. */}
              {trimmedQuery !== "" && !isSearching && (!currentOffSearch || currentOffSearch.state === "failed") && (
                <button type="button" className="link-button" onClick={handleOffSearch}>
                  Search OpenFoodFacts for “{trimmedQuery}”
                </button>
              )}
              {currentOffSearch?.state === "searching" && <p className="hint">Searching OpenFoodFacts…</p>}
              {currentOffSearch?.state === "failed" && (
                <p className="errors" role="alert">
                  {currentOffSearch.message}
                </p>
              )}
              {currentOffSearch?.state === "done" && (
                <>
                  <h3 className="list-title">From OpenFoodFacts</h3>
                  {currentOffSearch.products.length === 0 ? (
                    <p className="hint">OpenFoodFacts has no products sold in Israel matching “{trimmedQuery}”.</p>
                  ) : (
                    <ul className="pick-list">
                      {currentOffSearch.products.map((product) => (
                        <li key={product.barcode}>
                          {/* Picking looks the barcode up like a scan: it's saved, then "How much?". */}
                          <button type="button" className="pick-row" onClick={() => handleBarcode(product.barcode)}>
                            <span className="pick-name">
                              {product.name}
                              {product.brand && <span className="pick-brand"> · {product.brand}</span>}
                            </span>
                            <span className="pick-meta">
                              <span className="tag">openfoodfacts</span>
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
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
        key={editingFood ? `edit-${editingFood.id}` : `add-${addingBarcode ?? ""}-${addingLabelScan ?? ""}`}
        open={foodSheet.mode !== "closed"}
        food={editingFood}
        barcode={addingBarcode}
        draft={addingDraft}
        onClose={() => setFoodSheet({ mode: "closed" })}
        onSaved={handleFoodSaved}
        onDeleted={handleFoodDeleted}
      />

      {/* Mounted only while scanning: unmounting is what turns the camera off. */}
      {scanning && <BarcodeScanner onClose={() => setScanning(false)} onDetected={handleBarcode} />}
    </>
  );
}
