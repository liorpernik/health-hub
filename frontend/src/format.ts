// Display only: whole kcal, one decimal for grams.
export function formatKcal(value: number): string {
  return Math.round(value).toString();
}

// Math.round, not toFixed: 0.35.toFixed(1) is "0.3" because 0.35 is stored as 0.3499…
export function formatGrams(value: number): string {
  return (Math.round(value * 10) / 10).toString();
}

// The kcal a set of macro targets adds up to: protein and carbs 4 kcal per gram, fat 9.
// The backend calculates the saved value the same way; this is only for showing it while typing.
export function kcalFromMacros(protein: number, carbs: number, fat: number): number {
  return protein * 4 + carbs * 4 + fat * 9;
}

// How much of something, for a recipe line or a log entry: "150 g", "3 × 50 g" (a food's
// servings) or "1.5 portions" (a recipe). `servingG` is the food's serving size; none for a recipe.
export function formatAmount(amountG: number | null, servings: number | null, servingG: number | null): string {
  if (amountG !== null) return `${formatGrams(amountG)} g`;
  const count = servings ?? 0;
  if (servingG !== null) return `${formatGrams(count)} × ${formatGrams(servingG)} g`;
  return `${formatGrams(count)} ${count === 1 ? "portion" : "portions"}`;
}
