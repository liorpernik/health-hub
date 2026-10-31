import type { DaySummary, MacroTargets } from "../types";

const RINGS = [
  { key: "protein", target: "protein_target", tone: "protein" },
  { key: "carbs", target: "carbs_target", tone: "carbs" },
  { key: "fat", target: "fat_target", tone: "fat" },
] as const;

// Three rings inside each other (protein outside, fat inside), each filled to eaten / target.
export function DayRingsMini({ summary, targets, size }: { summary?: DaySummary; targets: MacroTargets; size: number }) {
  const thickness = size / 9;
  return (
    <svg className="mini-rings" viewBox={`0 0 ${size} ${size}`} width={size} height={size} aria-hidden="true">
      {RINGS.map((ring, index) => {
        const radius = size / 2 - thickness / 2 - index * (thickness + 1.5);
        const circumference = 2 * Math.PI * radius;
        const target = targets[ring.target];
        const value = summary?.total[ring.key] ?? 0;
        const share = target ? Math.min(value / target, 1) : 0;
        return (
          <g key={ring.key} className={`ring ${ring.tone}`}>
            <circle className="ring-track" cx={size / 2} cy={size / 2} r={radius} strokeWidth={thickness} />
            {share > 0 && (
              <circle
                className="ring-fill"
                cx={size / 2}
                cy={size / 2}
                r={radius}
                strokeWidth={thickness}
                strokeDasharray={`${share * circumference} ${circumference}`}
                transform={`rotate(-90 ${size / 2} ${size / 2})`}
              />
            )}
          </g>
        );
      })}
    </svg>
  );
}

type Props = {
  year: number;
  month: number; // 0-11
  summaries: DaySummary[];
  targets: MacroTargets;
  today: string;
  selected: string | null;
  onSelect: (day: string) => void;
};

// A month grid like Apple Fitness: a small set of rings per day, the week starting on Sunday.
export default function MonthCalendar({ year, month, summaries, targets, today, selected, onSelect }: Props) {
  const byDay = new Map(summaries.map((summary) => [summary.day, summary]));
  const firstWeekday = new Date(year, month, 1).getDay(); // 0 = Sunday
  const daysInMonth = new Date(year, month + 1, 0).getDate(); // day 0 of next month = last day of this one
  const weekdayNames = Array.from({ length: 7 }, (_, i) =>
    new Date(2026, 1, i + 1).toLocaleDateString(undefined, { weekday: "narrow" }), // 1 Feb 2026 is a Sunday
  );

  const cells: (string | null)[] = [
    ...Array<null>(firstWeekday).fill(null), // blanks before the 1st
    ...Array.from({ length: daysInMonth }, (_, i) => {
      const dayOfMonth = String(i + 1).padStart(2, "0");
      return `${year}-${String(month + 1).padStart(2, "0")}-${dayOfMonth}`;
    }),
  ];

  return (
    <div className="calendar">
      <div className="calendar-grid calendar-weekdays" aria-hidden="true">
        {weekdayNames.map((name, i) => (
          <span key={i}>{name}</span>
        ))}
      </div>
      <div className="calendar-grid" role="grid" aria-label="Days">
        {cells.map((day, index) => {
          if (day === null) return <span key={`blank-${index}`} />;
          const isFuture = day > today; // "YYYY-MM-DD" strings sort like dates
          const summary = byDay.get(day);
          const classes = ["calendar-day", day === today && "today", day === selected && "selected"].filter(Boolean);
          return (
            <button
              key={day}
              type="button"
              className={classes.join(" ")}
              onClick={() => onSelect(day)}
              disabled={isFuture}
              aria-pressed={day === selected}
              aria-label={`${day}${summary ? `, ${Math.round(summary.total.kcal)} kcal` : ", nothing logged"}`}
            >
              <DayRingsMini summary={summary} targets={targets} size={34} />
              <span className="calendar-number">{Number(day.slice(8))}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
