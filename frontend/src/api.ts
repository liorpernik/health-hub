import type { Food } from "./types";

export async function fetchFoods(): Promise<Food[]> {
  const response = await fetch("/api/foods");
  if (!response.ok) {
    throw new Error(`Could not load foods (${response.status})`);
  }
  return response.json();
}
