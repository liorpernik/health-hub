import { useEffect, useRef, useState, type FormEvent, type InputHTMLAttributes, type ReactNode } from "react";
import { Link, useOutletContext } from "react-router";
import { changePassword, deleteWeight, fetchWeights, saveWeight, updateProfile } from "../api";
import { EditButton } from "../components/CardParts";
import { dayLabel, toDay } from "../days";
import { kcalFromMacros } from "../format";
import { getTheme, saveTheme, type Theme } from "../theme";
import type { LayoutContext, Units, User, WeightEntry } from "../types";
import { heightUnit, showHeight, showWeight, toCm, toKg, weightUnit } from "../units";

type SetUser = (user: User) => void;

// An empty input means "not set" (null); anything else is a number.
function inputToNumber(text: string): number | null {
  return text === "" ? null : Number(text);
}

// Runs a save and remembers how it went, for a message under the field.
function useSave() {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Resolves to true when it worked, so the caller can leave edit mode.
  async function run(action: () => Promise<unknown>): Promise<boolean> {
    setSaving(true);
    setError(null);
    try {
      await action();
      return true;
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not save");
      return false;
    } finally {
      setSaving(false);
    }
  }

  return { saving, error, run };
}

function ErrorLine({ error }: { error: string | null }) {
  return error ? (
    <p className="errors" role="alert">
      {error}
    </p>
  ) : null;
}

function Card({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="settings-card" aria-label={title}>
      <div className="card-title-row">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

// Small Cancel / Save pair, used instead of a full-width button while editing.
function EditActions({ saving, onCancel }: { saving: boolean; onCancel: () => void }) {
  return (
    <div className="edit-actions">
      <button type="button" className="text-button" onClick={onCancel} disabled={saving}>
        Cancel
      </button>
      <button type="submit" className="small-primary" disabled={saving}>
        {saving ? "Saving…" : "Save"}
      </button>
    </div>
  );
}

// One setting shown as text with a pencil; the pencil turns it into an input with Cancel / Save.
function EditRow({
  label,
  display,
  startValue,
  inputProps,
  onSave,
}: {
  label: string;
  display: ReactNode;
  startValue: string;
  inputProps: InputHTMLAttributes<HTMLInputElement>;
  onSave: (value: string) => Promise<unknown>;
}) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(startValue);
  const { saving, error, run } = useSave();

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (await run(() => onSave(value))) setEditing(false);
  }

  if (!editing) {
    return (
      <div className="setting-row">
        <span className="field-label">{label}</span>
        <span className="setting-value">{display}</span>
        <EditButton
          name={label}
          onClick={() => {
            setValue(startValue); // start from the saved value, not an old unsaved edit
            setEditing(true);
          }}
        />
      </div>
    );
  }

  return (
    <form className="setting-edit" onSubmit={handleSubmit}>
      <label className="field">
        <span className="field-label">{label}</span>
        <input {...inputProps} value={value} onChange={(event) => setValue(event.target.value)} autoFocus />
      </label>
      <EditActions saving={saving} onCancel={() => setEditing(false)} />
      <ErrorLine error={error} />
    </form>
  );
}

// Two or three choices in a row (units, theme); they save as soon as you tap.
function Choice<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="field">
      <span className="field-label">{label}</span>
      <div className={`segmented${options.length === 3 ? " three" : ""}`} role="radiogroup" aria-label={label}>
        {options.map((option) => (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={value === option.value}
            className={value === option.value ? "selected" : undefined}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------- Targets ----------

const MACRO_TARGETS = [
  { key: "protein_target", label: "Protein", tone: "protein" },
  { key: "carbs_target", label: "Carbs", tone: "carbs" },
  { key: "fat_target", label: "Fat", tone: "fat" },
] as const;

type TargetKey = (typeof MACRO_TARGETS)[number]["key"];

function TargetsCard({ user, setUser }: { user: User; setUser: SetUser }) {
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState<Record<TargetKey, string>>({ protein_target: "", carbs_target: "", fat_target: "" });
  const { saving, error, run } = useSave();

  function startEditing() {
    setValues({
      protein_target: String(user.protein_target),
      carbs_target: String(user.carbs_target),
      fat_target: String(user.fat_target),
    });
    setEditing(true);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const saved = await run(async () =>
      setUser(
        await updateProfile({
          // The inputs are required, so none of them is empty here.
          protein_target: Number(values.protein_target),
          carbs_target: Number(values.carbs_target),
          fat_target: Number(values.fat_target),
        }),
      ),
    );
    if (saved) setEditing(false);
  }

  // While typing: the kcal these numbers add up to (the saved one comes from the backend).
  const typed = MACRO_TARGETS.map((target) => inputToNumber(values[target.key]));
  const liveKcal = typed.every((value) => value !== null) ? kcalFromMacros(typed[0]!, typed[1]!, typed[2]!) : null;
  const kcal = editing ? liveKcal : user.kcal_target;

  return (
    <Card title="Daily targets" action={!editing && <EditButton name="daily targets" onClick={startEditing} />}>
      {editing ? (
        <form onSubmit={handleSubmit}>
          <fieldset className="macros three">
            <legend>Grams per day</legend>
            {MACRO_TARGETS.map((target) => (
              <label className="field" key={target.key}>
                <span className="field-label">
                  <span className={`dot ${target.tone}`} />
                  {target.label}
                </span>
                <input
                  type="number"
                  inputMode="numeric"
                  step="1"
                  min="0"
                  max="1000"
                  required
                  value={values[target.key]}
                  onChange={(event) => setValues((current) => ({ ...current, [target.key]: event.target.value }))}
                  placeholder="–"
                />
              </label>
            ))}
          </fieldset>
          <KcalLine kcal={kcal} />
          <EditActions saving={saving} onCancel={() => setEditing(false)} />
          <ErrorLine error={error} />
        </form>
      ) : (
        <>
          <ul className="target-values">
            {MACRO_TARGETS.map((target) => (
              <li key={target.key}>
                <span className="field-label">
                  <span className={`dot ${target.tone}`} />
                  {target.label}
                </span>
                <strong>{user[target.key]} g</strong>
              </li>
            ))}
          </ul>
          <KcalLine kcal={kcal} />
        </>
      )}
    </Card>
  );
}

function KcalLine({ kcal }: { kcal: number | null }) {
  return (
    <div className="calculated">
      <p>
        <span className="dot kcal" /> Calories: <strong>{kcal !== null ? `${kcal} kcal` : "set all three to calculate"}</strong>
      </p>
      <p className="unit">Calculated: protein × 4 + carbs × 4 + fat × 9</p>
    </div>
  );
}

// ---------- Body: height and weight ----------

function BodyCard({ user, setUser }: { user: User; setUser: SetUser }) {
  const units = user.units;
  const [weight, setWeight] = useState("");
  const [weights, setWeights] = useState<WeightEntry[]>([]);
  const weightSave = useSave();
  const [today] = useState(() => toDay(new Date()));

  // Load the history once.
  useEffect(() => {
    let ignore = false;
    fetchWeights()
      .then((result) => {
        if (!ignore) setWeights(result);
      })
      .catch(() => {
        // The history is extra; the card still works without it.
      });
    return () => {
      ignore = true;
    };
  }, []);

  function logWeight(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    weightSave.run(async () => {
      await saveWeight(today, toKg(Number(weight), units));
      setWeights(await fetchWeights());
      setWeight("");
    });
  }

  // `label` names the weigh-in in the question, e.g. "Delete the weigh-in from Today?".
  function removeWeight(id: number, label: string) {
    // Ask first, like deleting a food, recipe or workout: one tap shouldn't lose a weigh-in.
    if (!window.confirm(`Delete the weigh-in from ${label}?`)) return;
    weightSave.run(async () => {
      await deleteWeight(id);
      setWeights((current) => current.filter((entry) => entry.id !== id));
    });
  }

  const latest = weights[0];
  // The change since the previous weigh-in, e.g. "−0.4 kg".
  const change = weights.length > 1 ? showWeight(weights[0].weight_kg, units) - showWeight(weights[1].weight_kg, units) : null;

  return (
    <Card title="Body">
      <EditRow
        label="Height"
        display={user.height_cm !== null ? `${showHeight(user.height_cm, units)} ${heightUnit(units)}` : "–"}
        startValue={user.height_cm !== null ? String(showHeight(user.height_cm, units)) : ""}
        inputProps={{ type: "number", inputMode: "decimal", step: "any", min: "1", max: units === "metric" ? 300 : 118 }}
        onSave={async (value) => {
          const number = inputToNumber(value);
          setUser(await updateProfile({ height_cm: number === null ? null : toCm(number, units) }));
        }}
      />

      <div className="weight-summary">
        <span className="field-label">Weight</span>
        {latest ? (
          <p>
            <strong className="weight-latest">
              {showWeight(latest.weight_kg, units)} {weightUnit(units)}
            </strong>{" "}
            <span className="unit">
              {dayLabel(latest.day, today)}
              {change !== null &&
                change !== 0 &&
                ` · ${change > 0 ? "+" : "−"}${Math.abs(Math.round(change * 10) / 10)} ${weightUnit(units)}`}
            </span>
          </p>
        ) : (
          <p className="unit">No weigh-ins yet.</p>
        )}
      </div>

      {/* Logging a weigh-in is an action, not a setting, so it keeps its own button. */}
      <form onSubmit={logWeight} className="inline-form">
        <label className="field">
          <span className="field-label">
            Today's weight <span className="unit">{weightUnit(units)}</span>
          </span>
          <input
            type="number"
            inputMode="decimal"
            step="any"
            min="1"
            max={units === "metric" ? 500 : 1100}
            value={weight}
            onChange={(event) => setWeight(event.target.value)}
            required
          />
        </label>
        <button type="submit" className="small-primary" disabled={weightSave.saving}>
          Log
        </button>
      </form>
      <ErrorLine error={weightSave.error} />

      {weights.length > 0 && (
        <ul className="weights">
          {weights.slice(0, 7).map((entry) => (
            <li key={entry.id}>
              <span>{dayLabel(entry.day, today)}</span>
              <span className="weight-value">
                {showWeight(entry.weight_kg, units)} {weightUnit(units)}
              </span>
              <button
                type="button"
                className="icon-button"
                onClick={() => removeWeight(entry.id, dayLabel(entry.day, today))}
                aria-label={`Remove weight of ${entry.day}`}
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      )}
      <Link to="/progress" className="set-targets">
        See the chart in Progress
      </Link>
    </Card>
  );
}

// ---------- Preferences: units and theme ----------

function PreferencesCard({ user, setUser }: { user: User; setUser: SetUser }) {
  const [theme, setTheme] = useState<Theme>(getTheme);
  const { error, run } = useSave();

  return (
    <Card title="Preferences">
      <Choice<Units>
        label="Units"
        options={[
          { value: "metric", label: "kg · cm" },
          { value: "imperial", label: "lb · in" },
        ]}
        value={user.units}
        onChange={(units) => run(async () => setUser(await updateProfile({ units })))}
      />
      <ErrorLine error={error} />
      <Choice<Theme>
        label="Theme (this device)"
        options={[
          { value: "auto", label: "Auto" },
          { value: "light", label: "Light" },
          { value: "dark", label: "Dark" },
        ]}
        value={theme}
        onChange={(newTheme) => {
          setTheme(newTheme);
          saveTheme(newTheme); // this device only
        }}
      />
    </Card>
  );
}

// ---------- Account ----------

function PasswordSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [done, setDone] = useState(false);
  const { saving, error, run } = useSave();

  // Keep the browser's <dialog> in sync with the `open` prop.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (await run(() => changePassword(currentPassword, newPassword))) setDone(true);
  }

  return (
    <dialog
      ref={dialogRef}
      className="sheet"
      aria-labelledby="password-title"
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="sheet-body">
        <div className="sheet-header">
          <h2 id="password-title">Change password</h2>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        {done ? (
          <p className="saved" role="status">
            Password changed.
          </p>
        ) : (
          <form onSubmit={handleSubmit}>
            <label className="field">
              <span className="field-label">Current password</span>
              <input
                type="password"
                autoComplete="current-password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                required
                autoFocus
              />
            </label>
            <label className="field">
              <span className="field-label">
                New password <span className="unit">at least 8 characters</span>
              </span>
              <input
                type="password"
                autoComplete="new-password"
                minLength={8}
                maxLength={128}
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                required
              />
            </label>
            <ErrorLine error={error} />
            <button type="submit" className="primary" disabled={saving}>
              {saving ? "Changing…" : "Change password"}
            </button>
          </form>
        )}
      </div>
    </dialog>
  );
}

function AccountCard({ user, setUser }: { user: User; setUser: SetUser }) {
  const [passwordOpen, setPasswordOpen] = useState(false);
  // A new key each time the sheet opens, so it starts empty.
  const [passwordOpenings, setPasswordOpenings] = useState(0);

  return (
    <Card title="Account">
      <div className="setting-row">
        <span className="field-label">Username</span>
        <span className="setting-value">{user.username}</span>
      </div>
      <EditRow
        label="Email"
        display={user.email}
        startValue={user.email}
        inputProps={{ type: "email", autoComplete: "email", required: true }}
        onSave={async (value) => {
          if (value !== user.email) setUser(await updateProfile({ email: value }));
        }}
      />
      <button
        type="button"
        className="setting-row setting-link"
        onClick={() => {
          setPasswordOpenings((count) => count + 1);
          setPasswordOpen(true);
        }}
      >
        <span className="field-label">Password</span>
        <span className="setting-value">Change ›</span>
      </button>
      <PasswordSheet key={passwordOpenings} open={passwordOpen} onClose={() => setPasswordOpen(false)} />
    </Card>
  );
}

export default function SettingsPage() {
  const { user, logOut, setUser } = useOutletContext<LayoutContext>();

  return (
    <>
      <header className="page-header">
        <Link to="/" className="back-link">
          ‹ Today
        </Link>
        <h1>Settings</h1>
      </header>

      <TargetsCard user={user} setUser={setUser} />
      <BodyCard user={user} setUser={setUser} />
      <PreferencesCard user={user} setUser={setUser} />
      <AccountCard user={user} setUser={setUser} />

      <button type="button" className="danger-link log-out" onClick={logOut}>
        Log out
      </button>
    </>
  );
}
