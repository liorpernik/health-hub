// Light, dark, or "auto" (follow the phone). Kept per device in localStorage, not in the
// backend: a phone and a laptop may want different themes.
export type Theme = "auto" | "light" | "dark";

const THEME_KEY = "theme";

export function getTheme(): Theme {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    return saved === "light" || saved === "dark" ? saved : "auto";
  } catch {
    return "auto";
  }
}

// index.css reads <html data-theme="...">: light/dark override the phone's setting; none means auto.
export function applyTheme(theme: Theme) {
  if (theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
}

export function saveTheme(theme: Theme) {
  try {
    if (theme === "auto") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Not saved: the theme still applies until the page is reloaded.
  }
  applyTheme(theme);
}
