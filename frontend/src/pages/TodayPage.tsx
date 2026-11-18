import { useEffect, useState } from "react";
import { Link, useOutletContext, useSearchParams } from "react-router";
import { createLogEntry, fetchDay } from "../api";
import AssistantSheet from "../components/AssistantSheet";
import { MacroChips } from "../components/CardParts";
import DayRings from "../components/DayRings";
import EntrySheet from "../components/EntrySheet";
import FoodPicker, { type PickedFood } from "../components/FoodPicker";
import RecipePicker from "../components/RecipePicker";
import { addDays, dayLabel, toDay } from "../days";
import { formatAmount, formatKcal } from "../format";
import { SLOTS, slotForNow } from "../slots";
import type { DayLog, LayoutContext, LogEntry, Recipe, Slot } from "../types";

// Which sheet is open on top of the page.
type SheetState =
  | { mode: "closed" }
  | { mode: "food" }
  | { mode: "recipe" }
  | { mode: "entry"; entry: LogEntry }
  | { mode: "assistant" };

export default function TodayPage() {
  const { user } = useOutletContext<LayoutContext>();
  // Read the clock once, when the page opens, not on every render.
  const [today] = useState(() => toDay(new Date()));
  // ?day=2026-10-29 (from the Progress calendar) opens that day; anything else, or the future, opens today.
  const [searchParams] = useSearchParams();
  const [day, setDay] = useState(() => {
    const asked = searchParams.get("day") ?? "";
    return /^\d{4}-\d{2}-\d{2}$/.test(asked) && asked <= today ? asked : today;
  });
  // The meal tab on screen; it starts on the one that fits the time of day.
  const [slot, setSlot] = useState<Slot>(() => slotForNow(new Date()));
  const [dayLog, setDayLog] = useState<DayLog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sheet, setSheet] = useState<SheetState>({ mode: "closed" });

  // Load the day whenever it changes (arrows).
  useEffect(() => {
    let ignore = false;
    fetchDay(day)
      .then((result) => {
        if (ignore) return;
        setDayLog(result);
        setError(null);
      })
      .catch((error: Error) => {
        if (!ignore) setError(error.message);
      });
    return () => {
      ignore = true;
    };
  }, [day]);

  // After any change, ask the backend again: it calculates all the numbers.
  async function reload() {
    try {
      setDayLog(await fetchDay(day));
      setError(null);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not load the day");
    }
  }

  async function addFood(picked: PickedFood) {
    const amount = "amount_g" in picked ? { amount_g: picked.amount_g } : { servings: picked.servings };
    try {
      await createLogEntry({ day, slot, food_item_id: picked.food.id, ...amount });
      await reload();
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not add the food");
    }
  }

  async function addRecipe(picked: { recipe: Recipe; servings: number }) {
    try {
      await createLogEntry({ day, slot, recipe_id: picked.recipe.id, servings: picked.servings });
      await reload();
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not add the recipe");
    }
  }

  function closeSheet() {
    setSheet({ mode: "closed" });
  }

  // Only show numbers for the day on screen (the old day's stay hidden while the new one loads).
  const shown = dayLog?.day === day ? dayLog : null;
  const slotEntries = shown?.entries.filter((entry) => entry.slot === slot) ?? [];
  const slotLabel = SLOTS.find((option) => option.key === slot)?.label ?? "";

  return (
    <>
      <header className="page-header">
        <div className="day-row">
          <button type="button" className="icon-button" onClick={() => setDay(addDays(day, -1))} aria-label="Previous day">
            ‹
          </button>
          <h1>{dayLabel(day, today)}</h1>
          <button
            type="button"
            className="icon-button"
            onClick={() => setDay(addDays(day, 1))}
            disabled={day === today} // nothing to log in the future
            aria-label="Next day"
          >
            ›
          </button>
          <Link to="/settings" className="icon-button gear" aria-label="Settings">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z" />
              <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z" />
            </svg>
          </Link>
        </div>
      </header>

      {error && (
        <p className="errors" role="alert">
          {error}
        </p>
      )}

      {/* The whole day, as calculated by the backend, against your targets. */}
      <section className="day-total" aria-label="Day total">
        {shown ? <DayRings total={shown.total} targets={user} /> : <p className="hint">Loading…</p>}
      </section>

      {/* The four meals; only the selected one's entries are shown below. */}
      <div className="segmented four slot-tabs" role="tablist" aria-label="Meals">
        {SLOTS.map((option) => (
          <button
            key={option.key}
            type="button"
            role="tab"
            aria-selected={slot === option.key}
            className={slot === option.key ? "selected" : undefined}
            onClick={() => setSlot(option.key)}
          >
            <span>{option.label}</span>
            <span className="tab-kcal">{shown ? formatKcal(shown.slot_totals[option.key].kcal) : "–"}</span>
          </button>
        ))}
      </div>

      <section className="meal-card" aria-label={slotLabel}>
        {shown && slotEntries.length > 0 && <MacroChips macros={shown.slot_totals[slot]} />}

        {shown && slotEntries.length === 0 && <p className="hint">Nothing logged for {slotLabel.toLowerCase()} yet.</p>}

        {slotEntries.length > 0 && (
          <ul className="entries">
            {slotEntries.map((entry) => (
              <li key={entry.id}>
                <button type="button" className="entry-row" onClick={() => setSheet({ mode: "entry", entry })}>
                  <span className="entry-name">{entry.food_item?.name ?? entry.recipe?.name}</span>
                  <span className="entry-amount">
                    {formatAmount(entry.amount_g, entry.servings, entry.food_item?.serving_g ?? null)}
                  </span>
                  <span className="entry-kcal">{entry.macros ? formatKcal(entry.macros.kcal) : "–"}</span>
                </button>
              </li>
            ))}
          </ul>
        )}

        <div className="meal-actions">
          <button type="button" className="add-button" onClick={() => setSheet({ mode: "food" })}>
            + Food
          </button>
          <button type="button" className="add-button" onClick={() => setSheet({ mode: "recipe" })}>
            + Recipe
          </button>
        </div>
      </section>

      {/* The assistant plans around what's left of today, so it's only offered on today. */}
      {day === today && (
        <button
          type="button"
          className="fab assistant-fab"
          onClick={() => setSheet({ mode: "assistant" })}
          aria-label="Meal ideas"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M4 5h16v11H9l-5 4V5Z" />
            <path d="M8 9.5h8M8 12.5h5" />
          </svg>
        </button>
      )}

      {/* Always mounted (only hidden when closed), so the chat survives closing and reopening. */}
      <AssistantSheet
        open={sheet.mode === "assistant"}
        day={today}
        slot={slot}
        onSlotChange={setSlot} // the sheet and the meal tab always agree
        onLogged={reload}
        onClose={closeSheet}
      />
      <FoodPicker open={sheet.mode === "food"} onClose={closeSheet} onPick={addFood} />
      <RecipePicker open={sheet.mode === "recipe"} onClose={closeSheet} onPick={addRecipe} />
      {sheet.mode === "entry" && (
        <EntrySheet
          key={sheet.entry.id} // a fresh form for each entry
          open
          entry={sheet.entry}
          onClose={closeSheet}
          onChanged={() => {
            closeSheet();
            reload();
          }}
        />
      )}
    </>
  );
}
