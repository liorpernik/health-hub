import { useEffect, useRef, useState, type FormEvent } from "react";
import { createLogEntry, suggestMeal } from "../api";
import { formatGrams, formatKcal } from "../format";
import { SLOTS } from "../slots";
import type { Macros, MealRequest, MealSuggestion, Slot, SuggestedItem } from "../types";
import { MacroChips } from "./CardParts";

// Same limits as MealRequest in the backend, so the user never gets a 422 for them.
const MAX_TEXT = 200;
const MAX_FEEDBACK = 5;
// Same as LogEntryIn's amount_g limit (and EntrySheet's).
const MAX_GRAMS = 10000;

const EXAMPLES = ["Dinner, high protein", "A quick snack", "Something with rice"];

// One line of the chat: what you typed, or the assistant's answer.
type Turn = { role: "user"; text: string } | { role: "assistant"; suggestion: MealSuggestion };

// `slot` is Today's selected meal tab: the meal being planned, and where Log it saves it.
// `onLogged` runs after a meal is logged, so Today can reload its numbers.
type Props = {
  open: boolean;
  day: string;
  slot: Slot;
  onSlotChange: (slot: Slot) => void;
  onLogged: () => void;
  onClose: () => void;
};

// The meal assistant as a chat. The server remembers nothing between messages: the first thing
// you type is the request, everything after it is feedback, and each send carries all of it.
export default function AssistantSheet({ open, day, slot, onSlotChange, onLogged, onClose }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const [thread, setThread] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [thinking, setThinking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Show the newest message (and the "Thinking…" line) without the user scrolling.
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [thread, thinking]);

  const userTexts = thread.flatMap((turn) => (turn.role === "user" ? [turn.text] : []));
  const feedbackCount = Math.max(userTexts.length - 1, 0);
  const outOfChanges = feedbackCount >= MAX_FEEDBACK;
  // The meal you can still log: the newest answer with foods. A words-only answer after it
  // ("I can't log for you") doesn't take it away. It's also the `previous` that send() refers to.
  const mealIndex = thread.findLastIndex((turn) => turn.role === "assistant" && turn.suggestion.items.length > 0);

  async function send(message: string) {
    const trimmed = message.trim();
    if (!trimmed || thinking) return;

    // The latest answer with foods is what "not chicken" refers to; a words-only answer has nothing to change.
    const previous = thread.findLast(
      (turn): turn is Extract<Turn, { role: "assistant" }> => turn.role === "assistant" && turn.suggestion.items.length > 0,
    )?.suggestion;
    const [request, ...feedback] = [...userTexts, trimmed];
    const body: MealRequest = { request, day, slot, feedback, ...(previous && { previous }) };

    const before = thread;
    setThread([...thread, { role: "user", text: trimmed }]);
    setText("");
    setError(null);
    setThinking(true);
    try {
      const suggestion = await suggestMeal(body);
      setThread((current) => [...current, { role: "assistant", suggestion }]);
    } catch (error) {
      // Take the message back out and put it in the box, so sending again is one tap
      // and a failed "not chicken" isn't counted as feedback the model never answered.
      setThread(before);
      setText(trimmed);
      setError(error instanceof Error ? error.message : "Something went wrong, try again");
    } finally {
      setThinking(false);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    send(text);
  }

  function startOver() {
    setThread([]);
    setText("");
    setError(null);
  }

  return (
    <dialog
      ref={dialogRef}
      className="sheet assistant-sheet"
      aria-labelledby="assistant-sheet-title"
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="sheet-body">
        <div className="sheet-header">
          <h2 id="assistant-sheet-title">Meal ideas</h2>
          {thread.length > 0 && (
            <button type="button" className="text-button" onClick={startOver} disabled={thinking}>
              Start over
            </button>
          )}
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>

        {/* Which meal: the model sizes it from this (a snack is smaller than dinner). Same as Today's tab. */}
        <div className="segmented four" role="radiogroup" aria-label="Meal">
          {SLOTS.map((option) => (
            <button
              key={option.key}
              type="button"
              role="radio"
              aria-checked={slot === option.key}
              className={slot === option.key ? "selected" : undefined}
              onClick={() => onSlotChange(option.key)}
              disabled={thinking}
            >
              {option.label}
            </button>
          ))}
        </div>

        <div className="thread" aria-live="polite">
          {thread.length === 0 && (
            // Fixed text, not from the model: free, instant, and it only promises what the app can do.
            <div className="assistant-intro">
              <p className="assistant-intro-title">Meal ideas that fit your day</p>
              <p>
                I'll suggest a meal from foods you usually eat, matched to what's left of today's calories and macros.
              </p>
              <p>Don't like it? Tell me what to change. Like it? Adjust the amounts and log it.</p>
              <div className="example-chips">
                {EXAMPLES.map((example) => (
                  <button key={example} type="button" onClick={() => send(example)} disabled={thinking}>
                    {example}
                  </button>
                ))}
              </div>
            </div>
          )}

          {thread.map((turn, index) =>
            turn.role === "user" ? (
              <p key={index} className="bubble user" dir="auto">
                {turn.text}
              </p>
            ) : (
              <SuggestionCard
                key={index}
                suggestion={turn.suggestion}
                // Only the current meal can be edited and logged; older cards are history, shown faded.
                loggable={index === mealIndex && !thinking}
                faded={index !== mealIndex && index !== thread.length - 1}
                day={day}
                slot={slot}
                onLogged={onLogged}
              />
            ),
          )}

          {thinking && <p className="bubble thinking">Thinking…</p>}
          <div ref={endRef} />
        </div>

        {error && (
          <p className="errors" role="alert">
            {error}
          </p>
        )}

        {outOfChanges ? (
          <>
            <p className="hint">You've asked for {MAX_FEEDBACK} changes. Start over to plan a different meal.</p>
            <button type="button" className="primary" onClick={startOver}>
              Start over
            </button>
          </>
        ) : (
          <form className="assistant-input" onSubmit={handleSubmit}>
            <input
              type="text"
              aria-label="Message"
              placeholder={thread.length === 0 ? "What are you in the mood for?" : "Tell me what to change…"}
              maxLength={MAX_TEXT}
              value={text}
              onChange={(event) => setText(event.target.value)}
              disabled={thinking}
            />
            <button type="submit" className="primary" disabled={thinking || !text.trim()}>
              Send
            </button>
          </form>
        )}
      </div>
    </dialog>
  );
}

// The meal's total for the grams on screen: each food's per-100 g values × grams / 100, added up.
// Display only, like kcalFromMacros: what gets saved is the grams, and the backend calculates the log's totals.
function mealTotal(items: SuggestedItem[], grams: number[]): Macros {
  const total: Macros = { kcal: 0, protein: 0, carbs: 0, fat: 0 };
  items.forEach((item, index) => {
    const factor = grams[index] / 100;
    total.kcal += item.per_100g.kcal * factor;
    total.protein += item.per_100g.protein * factor;
    total.carbs += item.per_100g.carbs * factor;
    total.fat += item.per_100g.fat * factor;
  });
  return total;
}

type CardProps = {
  suggestion: MealSuggestion;
  loggable: boolean;
  faded: boolean;
  day: string;
  slot: Slot;
  onLogged: () => void;
};

// The assistant's answer: its text, then the foods and the meal's total when there are any.
// On the current meal's card the grams can be edited (the total follows) and the meal logged.
function SuggestionCard({ suggestion, loggable, faded, day, slot, onLogged }: CardProps) {
  const { text, items } = suggestion;
  // Strings, like every input in the app, so a half-typed "1" or an empty box doesn't jump to 0.
  const [grams, setGrams] = useState(() => items.map((item) => String(item.grams)));
  const [logging, setLogging] = useState(false);
  const [loggedTo, setLoggedTo] = useState<Slot | null>(null);
  const [error, setError] = useState<string | null>(null);

  const amounts = grams.map(Number);
  const valid = amounts.every((amount) => amount > 0 && amount <= MAX_GRAMS);
  // The total always matches the grams shown (edited ones included); a words-only answer has none.
  const macros = items.length > 0 && valid ? mealTotal(items, amounts) : suggestion.macros;
  const editable = loggable && loggedTo === null;

  async function logIt() {
    setLogging(true);
    setError(null);
    let saved = 0;
    try {
      // One log entry per food, in grams, one after another so we know how many made it if one fails.
      for (const [index, item] of items.entries()) {
        await createLogEntry({ day, slot, food_item_id: item.food_id, amount_g: amounts[index] });
        saved += 1;
      }
      setLoggedTo(slot);
    } catch (error) {
      const reason = error instanceof Error ? error.message : "Could not log the meal";
      setError(saved > 0 ? `${reason} (${saved} of ${items.length} foods were logged)` : reason);
    } finally {
      setLogging(false);
      if (saved > 0) onLogged(); // Today shows whatever was saved, even after a failure
    }
  }

  const slotLabel = SLOTS.find((option) => option.key === loggedTo)?.label.toLowerCase();
  // Said on the button, so a "breakfast" request with Dinner selected doesn't log to dinner unnoticed.
  const targetLabel = SLOTS.find((option) => option.key === slot)?.label.toLowerCase();

  return (
    <div className={faded ? "suggestion old" : "suggestion"}>
      {/* dir="auto": a Hebrew reply reads right to left, an English one left to right */}
      <p className="suggestion-text" dir="auto">
        {text}
      </p>
      {items.length > 0 && (
        <ul className="suggestion-items">
          {items.map((item, index) => (
            // Keyed by position, not food_id: the model could list the same food twice.
            <li key={index}>
              {/* dir="auto": most names are Hebrew, so let the browser pick the text direction */}
              <span className="suggestion-name" dir="auto">
                {item.name}
              </span>
              {editable ? (
                <label className="suggestion-grams">
                  <input
                    type="number"
                    inputMode="decimal"
                    step="any"
                    min="0.01"
                    max={MAX_GRAMS}
                    value={grams[index]}
                    onChange={(event) =>
                      setGrams(grams.map((value, i) => (i === index ? event.target.value : value)))
                    }
                    aria-label={`Grams of ${item.name}`}
                    disabled={logging}
                  />
                  g
                </label>
              ) : (
                <span className="suggestion-grams">{formatGrams(Number(grams[index]))} g</span>
              )}
            </li>
          ))}
        </ul>
      )}
      {macros && (
        <>
          <p className="suggestion-kcal">{formatKcal(macros.kcal)} kcal</p>
          <MacroChips macros={macros} />
        </>
      )}

      {error && (
        <p className="errors" role="alert">
          {error}
        </p>
      )}
      {loggedTo !== null && <p className="suggestion-logged">Logged to {slotLabel} ✓</p>}
      {editable && items.length > 0 && (
        <button type="button" className="primary" onClick={logIt} disabled={logging || !valid}>
          {logging ? "Logging…" : `Log to ${targetLabel}`}
        </button>
      )}
    </div>
  );
}
