import { NavLink } from "react-router";

// Simple line icons, drawn inline so there is no icon library to install.
const ICONS = {
  today: "M8 2v3M16 2v3M3.5 9h17M5 4.5h14a1.5 1.5 0 0 1 1.5 1.5v13a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 19V6A1.5 1.5 0 0 1 5 4.5Z",
  meals: "M4 11h16a8 8 0 0 1-16 0ZM8 7c0-1.5 1-2 1-3.5M12 7c0-1.5 1-2 1-3.5M16 7c0-1.5 1-2 1-3.5",
  foods: "M12 7c-3-3-8-1.5-8 4 0 4.5 3.5 9 6 9 1 0 1.3-.5 2-.5s1 .5 2 .5c2.5 0 6-4.5 6-9 0-5.5-5-7-8-4ZM12 7c0-2 1-3.5 3-4",
};

const TABS = [
  { to: "/", label: "Today", icon: ICONS.today },
  { to: "/meals", label: "Meals", icon: ICONS.meals },
  { to: "/foods", label: "Foods", icon: ICONS.foods },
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
