// Days as "YYYY-MM-DD" strings in the user's own time zone, which is what the log API takes.

// Not date.toISOString(): that's UTC, so between midnight and 2:00 in Israel it would still say yesterday.
export function toDay(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const dayOfMonth = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${dayOfMonth}`;
}

// "2026-10-31" + 1 -> "2026-11-01"; the Date object handles month and year ends.
export function addDays(day: string, count: number): string {
  const [year, month, dayOfMonth] = day.split("-").map(Number);
  return toDay(new Date(year, month - 1, dayOfMonth + count));
}

// "Today", "Yesterday", or e.g. "Thu, 29 Oct".
export function dayLabel(day: string, today: string): string {
  if (day === today) return "Today";
  if (day === addDays(today, -1)) return "Yesterday";
  const [year, month, dayOfMonth] = day.split("-").map(Number);
  return new Date(year, month - 1, dayOfMonth).toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}
