// Display only: whole kcal, one decimal for grams.
export function formatKcal(value: number): string {
  return Math.round(value).toString();
}

// Math.round, not toFixed: 0.35.toFixed(1) is "0.3" because 0.35 is stored as 0.3499…
export function formatGrams(value: number): string {
  return (Math.round(value * 10) / 10).toString();
}
