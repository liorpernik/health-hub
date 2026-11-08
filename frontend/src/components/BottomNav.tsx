import { NavLink } from "react-router";

// Simple line icons, drawn inline so there is no icon library to install.
const ICONS = {
  today: "M8 2v3M16 2v3M3.5 9h17M5 4.5h14a1.5 1.5 0 0 1 1.5 1.5v13a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 19V6A1.5 1.5 0 0 1 5 4.5Z",
  progress: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  recipes: "M4 11h16a8 8 0 0 1-16 0ZM8 7c0-1.5 1-2 1-3.5M12 7c0-1.5 1-2 1-3.5M16 7c0-1.5 1-2 1-3.5",
  workout: "M6.5 7v10M17.5 7v10M3.5 9.5v5M20.5 9.5v5M6.5 12h11",
};

const TABS = [
  { to: "/", label: "Today", icon: ICONS.today },
  { to: "/progress", label: "Progress", icon: ICONS.progress },
  { to: "/recipes", label: "Recipes", icon: ICONS.recipes },
  { to: "/workout", label: "Workout", icon: ICONS.workout },
];

export default function BottomNav() {
  return (
    <nav className="bottom-nav" aria-label="Main">
      {TABS.map((tab) => (
        // `end` makes "/" active only on the home page, not on every page.
        <NavLink key={tab.to} to={tab.to} end className="tab">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d={tab.icon} />
          </svg>
          {tab.label}
        </NavLink>
      ))}
    </nav>
  );
}
