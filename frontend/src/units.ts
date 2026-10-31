import type { Units } from "./types";

// The backend always stores kg and cm; these only convert for showing and typing.
const LB_PER_KG = 2.20462;
const CM_PER_IN = 2.54;

export function weightUnit(units: Units): string {
  return units === "metric" ? "kg" : "lb";
}

export function heightUnit(units: Units): string {
  return units === "metric" ? "cm" : "in";
}

// kg → what the user sees, rounded to 0.1.
export function showWeight(kg: number, units: Units): number {
  return Math.round((units === "metric" ? kg : kg * LB_PER_KG) * 10) / 10;
}

// What the user typed → kg (the backend rounds to 0.1 kg).
export function toKg(value: number, units: Units): number {
  return units === "metric" ? value : value / LB_PER_KG;
}

export function showHeight(cm: number, units: Units): number {
  return Math.round((units === "metric" ? cm : cm / CM_PER_IN) * 10) / 10;
}

export function toCm(value: number, units: Units): number {
  return units === "metric" ? value : value * CM_PER_IN;
}
