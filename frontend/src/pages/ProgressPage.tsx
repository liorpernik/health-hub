import { useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router";
import { fetchSummary, fetchWeights } from "../api";
import MonthCalendar from "../components/MonthCalendar";
import WeightChart from "../components/WeightChart";
import { addDays, dayLabel, toDay } from "../days";
import { formatGrams, formatKcal } from "../format";
import type { DaySummary, LayoutContext, WeightEntry } from "../types";
import { showWeight, weightUnit } from "../units";

type Range = "1m" | "3m" | "all";
const RANGE_DAYS: Record<Range, number | null> = { "1m": 30, "3m": 91, all: null };

export default function ProgressPage() {
  const { user } = useOutletContext<LayoutContext>();
  const [today] = useState(() => toDay(new Date()));
  const [weights, setWeights] = useState<WeightEntry[]>([]);
  const [range, setRange] = useState<Range>("3m");
  // The month on the calendar, and the day tapped in it.
  const [month, setMonth] = useState(() => ({ year: new Date().getFullYear(), month: new Date().getMonth() }));
  const [summaries, setSummaries] = useState<DaySummary[]>([]);
  const [selected, setSelected] = useState<string | null>(today);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let ignore = false;
    fetchWeights()
      .then((result) => {
        if (!ignore) setWeights(result);
      })
      .catch((error: Error) => {
        if (!ignore) setError(error.message);
      });
    return () => {
      ignore = true;
    };
  }, []);

  // Load the shown month's totals whenever the month changes.
  useEffect(() => {
    let ignore = false;
    const start = toDay(new Date(month.year, month.month, 1));
    const end = toDay(new Date(month.year, month.month + 1, 0));
    fetchSummary(start, end)
      .then((result) => {
        if (!ignore) setSummaries(result);
      })
      .catch((error: Error) => {
        if (!ignore) setError(error.message);
      });
    return () => {
      ignore = true;
    };
  }, [month]);

  function moveMonth(step: number) {
    setMonth((current) => {
      const date = new Date(current.year, current.month + step, 1);
      return { year: date.getFullYear(), month: date.getMonth() };
    });
    setSelected(null);
  }

  const rangeDays = RANGE_DAYS[range];
  const chartEntries = rangeDays === null ? weights : weights.filter((entry) => entry.day >= addDays(today, -rangeDays));
  const isCurrentMonth = month.year === new Date().getFullYear() && month.month === new Date().getMonth();
  const monthName = new Date(month.year, month.month, 1).toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const selectedSummary = summaries.find((summary) => summary.day === selected);
  const hasTargets = user.protein_target !== null || user.carbs_target !== null || user.fat_target !== null;
  const unit = weightUnit(user.units);

  return (
    <>
      <header className="page-header">
        <p className="eyebrow">Progress</p>
        <h1>How it's going</h1>
      </header>

      {error && (
        <p className="errors" role="alert">
          {error}
        </p>
      )}

      <section className="settings-card" aria-labelledby="weight-title">
        <div className="card-title-row">
          <h2 id="weight-title">Weight</h2>
          <div className="segmented three compact" role="radiogroup" aria-label="Time range">
            {(["1m", "3m", "all"] as const).map((option) => (
              <button
                key={option}
                type="button"
                role="radio"
                aria-checked={range === option}
                className={range === option ? "selected" : undefined}
                onClick={() => setRange(option)}
              >
                {option === "all" ? "All" : option.toUpperCase()}
              </button>
            ))}
          </div>
        </div>
        <WeightChart entries={chartEntries} units={user.units} today={today} />
        {/* The same numbers as a table, so nothing depends on reading the chart. */}
        {chartEntries.length > 0 && (
          <details className="chart-table">
            <summary>Show as a list</summary>
            <ul className="weights">
              {chartEntries.map((entry) => (
                <li key={entry.id}>
                  <span>{dayLabel(entry.day, today)}</span>
                  <span className="weight-value">
                    {showWeight(entry.weight_kg, user.units)} {unit}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        )}
        <Link to="/settings" className="set-targets">
          Log your weight in Settings
        </Link>
      </section>

      <section className="settings-card" aria-labelledby="calendar-title">
        <div className="card-title-row">
          <button type="button" className="icon-button" onClick={() => moveMonth(-1)} aria-label="Previous month">
            ‹
          </button>
          <h2 id="calendar-title">{monthName}</h2>
          <button
            type="button"
            className="icon-button"
            onClick={() => moveMonth(1)}
            disabled={isCurrentMonth}
            aria-label="Next month"
          >
            ›
          </button>
        </div>

        {!hasTargets && (
          <p className="hint">
            The rings fill toward your daily targets. <Link to="/settings">Set targets</Link>
          </p>
        )}

        <MonthCalendar
          year={month.year}
          month={month.month}
          summaries={summaries}
          targets={user}
          today={today}
          selected={selected}
          onSelect={setSelected}
        />

        <p className="ring-legend">
          <span className="legend-key protein" /> Protein <span className="legend-key carbs" /> Carbs{" "}
          <span className="legend-key fat" /> Fat
        </p>

        {/* The tapped day's numbers, and a way to open it. */}
        {selected && (
          <div className="day-detail">
            <div className="card-title-row">
              <strong>{dayLabel(selected, today)}</strong>
              <Link to={`/?day=${selected}`}>Open day ›</Link>
            </div>
            {selectedSummary ? (
              <p className="day-detail-numbers">
                {formatKcal(selectedSummary.total.kcal)}
                {user.kcal_target !== null && ` / ${user.kcal_target}`} kcal · P {formatGrams(selectedSummary.total.protein)}
                {user.protein_target !== null && `/${user.protein_target}`} · C {formatGrams(selectedSummary.total.carbs)}
                {user.carbs_target !== null && `/${user.carbs_target}`} · F {formatGrams(selectedSummary.total.fat)}
                {user.fat_target !== null && `/${user.fat_target}`} g
              </p>
            ) : (
              <p className="hint">Nothing logged.</p>
            )}
          </div>
        )}
      </section>
    </>
  );
}
