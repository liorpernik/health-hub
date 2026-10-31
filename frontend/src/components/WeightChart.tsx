import { useState, type KeyboardEvent, type PointerEvent } from "react";
import { dayLabel } from "../days";
import type { Units, WeightEntry } from "../types";
import { showWeight, weightUnit } from "../units";

// Drawing area in SVG units; the SVG scales to the card's width.
const WIDTH = 340;
const HEIGHT = 170;
const PAD = { top: 14, right: 46, bottom: 22, left: 34 }; // right: room for the end label

function dayNumber(day: string): number {
  // Days since 1970, so the x axis spaces weigh-ins by real time, not by count.
  const [year, month, dayOfMonth] = day.split("-").map(Number);
  return Date.UTC(year, month - 1, dayOfMonth) / 86_400_000;
}

// Weight over time: one 2px line, hairline gridlines, the latest value labelled at the end,
// and a crosshair with the exact value under your finger (or arrow keys when focused).
export default function WeightChart({ entries, units, today }: { entries: WeightEntry[]; units: Units; today: string }) {
  // Oldest first, in the chosen units.
  const points = [...entries]
    .sort((a, b) => a.day.localeCompare(b.day))
    .map((entry) => ({ day: entry.day, x: dayNumber(entry.day), y: showWeight(entry.weight_kg, units) }));
  const [active, setActive] = useState<number | null>(null);
  const unit = weightUnit(units);

  if (points.length < 2) {
    return <p className="hint">Log your weight on at least two days to see a chart.</p>;
  }

  // Scales: the y range is padded so the line never touches the edges, and rounded to whole units.
  const xMin = points[0].x;
  const xMax = points[points.length - 1].x;
  const yMin = Math.floor(Math.min(...points.map((p) => p.y)) - 0.5);
  const yMax = Math.ceil(Math.max(...points.map((p) => p.y)) + 0.5);
  const plotWidth = WIDTH - PAD.left - PAD.right;
  const plotHeight = HEIGHT - PAD.top - PAD.bottom;
  const toX = (x: number) => PAD.left + ((x - xMin) / (xMax - xMin)) * plotWidth;
  const toY = (y: number) => PAD.top + (1 - (y - yMin) / (yMax - yMin)) * plotHeight;

  const path = points.map((p, i) => `${i === 0 ? "M" : "L"}${toX(p.x).toFixed(1)},${toY(p.y).toFixed(1)}`).join(" ");
  const gridValues = [yMin, (yMin + yMax) / 2, yMax];
  const last = points[points.length - 1];
  const shown = active !== null ? points[active] : null;

  // The point closest to the pointer along x (the crosshair snaps to real weigh-ins).
  function handlePointer(event: PointerEvent<SVGRectElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const svgX = PAD.left + ((event.clientX - box.left) / box.width) * plotWidth;
    let nearest = 0;
    points.forEach((p, i) => {
      if (Math.abs(toX(p.x) - svgX) < Math.abs(toX(points[nearest].x) - svgX)) nearest = i;
    });
    setActive(nearest);
  }

  function handleKey(event: KeyboardEvent<SVGSVGElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const step = event.key === "ArrowRight" ? 1 : -1;
    setActive((current) => Math.min(points.length - 1, Math.max(0, (current ?? points.length - 1) + step)));
  }

  return (
    <div className="weight-chart">
      {/* The readout: the hovered weigh-in, or the latest one. */}
      <p className="chart-readout" aria-live="polite">
        <strong>
          {(shown ?? last).y} {unit}
        </strong>{" "}
        <span className="unit">{dayLabel((shown ?? last).day, today)}</span>
      </p>

      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`Weight from ${points[0].y} to ${last.y} ${unit}. Use the arrow keys to read each weigh-in.`}
        tabIndex={0}
        onKeyDown={handleKey}
        onBlur={() => setActive(null)}
      >
        {/* Recessive hairline grid with its values on the left. */}
        {gridValues.map((value) => (
          <g key={value}>
            <line className="chart-grid" x1={PAD.left} x2={WIDTH - PAD.right} y1={toY(value)} y2={toY(value)} />
            <text className="chart-axis" x={PAD.left - 6} y={toY(value)} textAnchor="end" dominantBaseline="middle">
              {Math.round(value * 10) / 10}
            </text>
          </g>
        ))}
        <text className="chart-axis" x={PAD.left} y={HEIGHT - 4}>
          {dayLabel(points[0].day, today)}
        </text>
        <text className="chart-axis" x={WIDTH - PAD.right} y={HEIGHT - 4} textAnchor="end">
          {dayLabel(last.day, today)}
        </text>

        <path className="chart-line" d={path} />
        {/* A dot per weigh-in while there are few enough to tell apart. */}
        {points.length <= 31 &&
          points.map((p) => <circle key={p.day} className="chart-dot" cx={toX(p.x)} cy={toY(p.y)} r={3} />)}

        {/* The latest value, labelled at the end of the line. */}
        <text className="chart-end-label" x={toX(last.x) + 8} y={toY(last.y)} dominantBaseline="middle">
          {last.y}
        </text>

        {shown && (
          <g>
            <line className="chart-crosshair" x1={toX(shown.x)} x2={toX(shown.x)} y1={PAD.top} y2={HEIGHT - PAD.bottom} />
            <circle className="chart-focus" cx={toX(shown.x)} cy={toY(shown.y)} r={5} />
          </g>
        )}

        {/* Invisible layer that catches the pointer over the whole plot (a bigger target than the line). */}
        <rect
          x={PAD.left}
          y={PAD.top}
          width={plotWidth}
          height={plotHeight}
          fill="transparent"
          onPointerMove={handlePointer}
          onPointerDown={handlePointer}
          onPointerLeave={() => setActive(null)}
        />
      </svg>
    </div>
  );
}
