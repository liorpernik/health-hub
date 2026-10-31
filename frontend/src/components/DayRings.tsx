import type { ReactNode } from "react";
import { formatGrams, formatKcal } from "../format";
import type { Macros, Targets } from "../types";

type Tone = "kcal" | "protein" | "carbs" | "fat";

// A circle that fills up to value / target. Without a target, only the faint track shows.
function Ring({
  value,
  target,
  size,
  thickness,
  tone,
  label,
  children,
}: {
  value: number;
  target: number | null;
  size: number;
  thickness: number;
  tone: Tone;
  label: string;
  children?: ReactNode;
}) {
  const radius = (size - thickness) / 2;
  const circumference = 2 * Math.PI * radius;
  const share = target ? Math.min(value / target, 1) : 0;
  const over = target !== null && value > target;

  return (
    <div className={`ring ${tone}`} style={{ width: size, height: size }}>
      <svg viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label}>
        <circle className="ring-track" cx={size / 2} cy={size / 2} r={radius} strokeWidth={thickness} />
        {/* Only when there's something to fill: a zero-length line with round ends still draws a dot. */}
        {target !== null && share > 0 && (
          <circle
            className={over ? "ring-fill over" : "ring-fill"}
            cx={size / 2}
            cy={size / 2}
            r={radius}
            strokeWidth={thickness}
            // A dash as long as the filled part, then a gap for the rest of the circle.
            strokeDasharray={`${share * circumference} ${circumference}`}
            // SVG circles start at 3 o'clock; turn it so it starts at 12.
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          />
        )}
      </svg>
      {children && <div className="ring-center">{children}</div>}
    </div>
  );
}

const MACROS = [
  { key: "protein", target: "protein_target", label: "Protein" },
  { key: "carbs", target: "carbs_target", label: "Carbs" },
  { key: "fat", target: "fat_target", label: "Fat" },
] as const;

// The day against your targets: a big calorie ring and three small macro rings.
export default function DayRings({ total, targets }: { total: Macros; targets: Targets }) {
  const kcalTarget = targets.kcal_target;
  const kcalLabel = kcalTarget !== null ? `${formatKcal(total.kcal)} of ${kcalTarget} kcal` : `${formatKcal(total.kcal)} kcal`;

  return (
    <div className="day-rings">
      <Ring value={total.kcal} target={kcalTarget} size={136} thickness={12} tone="kcal" label={kcalLabel}>
        <span className="ring-value">{formatKcal(total.kcal)}</span>
        <span className="ring-unit">{kcalTarget !== null ? `of ${kcalTarget} kcal` : "kcal"}</span>
      </Ring>

      <ul className="macro-rings">
        {MACROS.map((macro) => {
          const value = total[macro.key];
          const target = targets[macro.target];
          const over = target !== null && value > target;
          return (
            <li key={macro.key}>
              <Ring
                value={value}
                target={target}
                size={36}
                thickness={6}
                tone={macro.key}
                label={`${macro.label} ${formatGrams(value)}${target !== null ? ` of ${target}` : ""} g`}
              />
              <div className="macro-ring-text">
                <span className={`chip-label ${macro.key}`}>{macro.label}</span>
                <span className={over ? "macro-ring-value over" : "macro-ring-value"}>
                  {formatGrams(value)}
                  {target !== null && <span className="unit"> / {target}</span>} g
                </span>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
