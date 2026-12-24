import { useEffect, useRef, useState, type FormEvent } from "react";
import { chatWorkout, createWorkout, updateWorkout } from "../api";
import type { ChatTurn, RoutineDraft, Workout } from "../types";
import { formatSetsReps, toRoutineInput, toWorkoutInput } from "../workouts";

// Same limits as ChatTurn and WorkoutChatReq in the backend, so the user never gets a 422 for them.
// maxLength counts like JavaScript (an emoji can be 2), which is never more than the server's count.
const MAX_TEXT = 500;
const MAX_TURNS = 30;

const EXAMPLES = ["3 days a week, build muscle", "Full body at home with dumbbells", "Improve my current workouts"];

type Props = {
  open: boolean;
  workouts: Workout[]; // your saved workouts, to label a draft workout "Changes A"
  onSaved: () => void; // after any workout is saved, so the Workout page reloads
  onClose: () => void;
};

// The workout assistant as a chat. The server remembers nothing: each send carries every turn so far
// and the routine on screen. The page mounts a fresh sheet for each opening, so closing forgets the chat.
export default function WorkoutAssistantSheet({ open, workouts, onSaved, onClose }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [draft, setDraft] = useState<RoutineDraft | null>(null);
  // The turn that proposed the draft: its card goes under that reply.
  const [draftAt, setDraftAt] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [thinking, setThinking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  // Show the newest message (and the "Thinking…" line) without the user scrolling.
  // Not on draft changes: a new draft always comes with a new turn, and Save changes the draft
  // (it writes in the new ids), which would scroll "Saved ✓" off screen.
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [turns, thinking]);

  // Sending adds a user turn, and the request may have at most MAX_TURNS.
  const chatFull = turns.length + 1 > MAX_TURNS;
  const unsaved = draft !== null && !saved;
  const busy = thinking || saving;

  async function send(message: string) {
    const trimmed = message.trim();
    if (!trimmed || busy || chatFull || saved) return;

    const before = turns;
    const sent: ChatTurn[] = [...turns, { role: "user", text: trimmed }];
    setTurns(sent);
    setText("");
    setError(null);
    setSaveError(null);
    setThinking(true);
    try {
      const reply = await chatWorkout({ turns: sent, draft: draft && toRoutineInput(draft) });
      setTurns([...sent, { role: "assistant", text: reply.text }]);
      // null means the routine didn't change, so the card stays where it is.
      if (reply.draft) {
        setDraft(reply.draft);
        setDraftAt(sent.length); // the index the reply just got
      }
    } catch (error) {
      // Take the message back out and put it in the box, so sending again is one tap.
      setTurns(before);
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

  // Saves each workout through the normal endpoints, one after another, so we know how many made it if one fails.
  async function saveRoutine() {
    if (!draft || busy) return;
    setSaving(true);
    setSaveError(null);
    let current = draft;
    let count = 0;
    try {
      for (const [index, workout] of draft.workouts.entries()) {
        const input = toWorkoutInput(workout);
        const result =
          workout.workout_id === null ? await createWorkout(input) : await updateWorkout(workout.workout_id, input);
        // A new workout now has an id: from here on the draft changes it instead of creating it again.
        // Without this, the next message's check would find its name taken (409), and saving again would too.
        current = {
          workouts: current.workouts.map((w, i) => (i === index ? { ...w, workout_id: result.id } : w)),
        };
        setDraft(current);
        count += 1;
      }
      setSaved(true);
    } catch (error) {
      const reason = error instanceof Error ? error.message : "Could not save the routine";
      setSaveError(count > 0 ? `${reason} (${count} of ${draft.workouts.length} workouts were saved)` : reason);
    } finally {
      setSaving(false);
      if (count > 0) onSaved(); // the page shows whatever was saved, even after a failure
    }
  }

  function confirmDiscard(): boolean {
    return !unsaved || window.confirm("Discard this routine? It isn't saved.");
  }

  function requestClose() {
    if (busy || !confirmDiscard()) return;
    onClose();
  }

  function startOver() {
    if (busy || !confirmDiscard()) return;
    setTurns([]);
    setDraft(null);
    setDraftAt(null);
    setText("");
    setError(null);
    setSaved(false);
    setSaveError(null);
  }

  // The card for the routine on screen, under the reply that proposed it.
  const draftCard = draft && (
    <div className="suggestion">
      {draft.workouts.map((workout, index) => {
        const savedName = workouts.find((w) => w.id === workout.workout_id)?.name;
        return (
          <section key={index} className="draft-workout" aria-label={workout.name}>
            <p className="draft-workout-title">
              <span className="draft-workout-name">{workout.name}</span>
              {/* Hidden once saved: saving writes the new ids into the draft, so "New" would turn into "Changes". */}
              {!saved && (
                <span className="draft-workout-label">
                  {workout.workout_id === null ? "New" : `Changes ${savedName ?? "a saved workout"}`}
                </span>
              )}
            </p>
            <ul className="suggestion-items">
              {workout.exercises.map((line, lineIndex) => (
                <li key={lineIndex}>
                  <span className="suggestion-name">{line.exercise.name}</span>
                  <span className="suggestion-grams">{formatSetsReps(line)}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}

      {saveError && (
        <p className="errors" role="alert">
          {saveError}
        </p>
      )}
      {saved ? (
        <p className="suggestion-logged">Saved ✓</p>
      ) : (
        <button type="button" className="primary" onClick={saveRoutine} disabled={busy}>
          {saving ? "Saving…" : "Save routine"}
        </button>
      )}
    </div>
  );

  return (
    <dialog
      ref={dialogRef}
      className="sheet assistant-sheet"
      aria-labelledby="workout-assistant-title"
      onKeyDown={(event) => {
        // Escape: ask first, like the ✕. Handled here, not in onCancel: Chrome lets a page cancel
        // the close only once until the next tap, so a second Escape would close the sheet anyway.
        if (event.key !== "Escape") return;
        event.preventDefault(); // stops the browser from starting the close at all
        requestClose();
      }}
      onCancel={(event) => {
        // Other ways to close, such as the Android back gesture: ask first too, when the browser allows it.
        event.preventDefault();
        requestClose();
      }}
      // If the browser closed it anyway, tell the page, so the sheet's state matches the screen.
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) requestClose();
      }}
    >
      <div className="sheet-body">
        <div className="sheet-header">
          <h2 id="workout-assistant-title">Plan your routine</h2>
          {turns.length > 0 && (
            <button type="button" className="text-button" onClick={startOver} disabled={busy}>
              Start over
            </button>
          )}
          <button type="button" className="icon-button" onClick={requestClose} aria-label="Close">
            ✕
          </button>
        </div>

        <div className="thread" aria-live="polite">
          {turns.length === 0 && (
            // Fixed text, not from the model: free, instant, and it only promises what the app can do.
            <div className="assistant-intro">
              <p className="assistant-intro-title">A routine built with you</p>
              <p>
                Tell me your goal, how many days you can train and what equipment you have. I'll ask about the rest.
              </p>
              <p>I can build new workouts or change the ones you have. Nothing changes until you tap Save.</p>
              <div className="example-chips">
                {EXAMPLES.map((example) => (
                  <button key={example} type="button" onClick={() => send(example)} disabled={busy}>
                    {example}
                  </button>
                ))}
              </div>
            </div>
          )}

          {turns.map((turn, index) => (
            <div key={index} className="thread-turn">
              {/* dir="auto": a Hebrew message reads right to left, an English one left to right */}
              <p className={turn.role === "user" ? "bubble user" : "bubble assistant"} dir="auto">
                {turn.text}
              </p>
              {index === draftAt && draftCard}
            </div>
          ))}

          {thinking && <p className="bubble thinking">Thinking…</p>}
          <div ref={endRef} />
        </div>

        {error && (
          <p className="errors" role="alert">
            {error}
          </p>
        )}

        {saved ? (
          <button type="button" className="primary" onClick={onClose}>
            Done
          </button>
        ) : chatFull ? (
          <>
            <p className="hint">This chat is full. Save the routine or start over.</p>
            <button type="button" className="text-button" onClick={startOver} disabled={busy}>
              Start over
            </button>
          </>
        ) : (
          <form className="assistant-input" onSubmit={handleSubmit}>
            <input
              type="text"
              aria-label="Message"
              placeholder={turns.length === 0 ? "What are you training for?" : "Ask, or tell me what to change…"}
              maxLength={MAX_TEXT}
              value={text}
              onChange={(event) => setText(event.target.value)}
              disabled={busy}
            />
            <button type="submit" className="primary" disabled={busy || !text.trim()}>
              Send
            </button>
          </form>
        )}
      </div>
    </dialog>
  );
}
