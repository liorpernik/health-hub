import { useState } from "react";
import { Link } from "react-router";

export default function TodayPage() {
  // Read the clock once, when the page opens, not on every render.
  const [today] = useState(() =>
    new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }),
  );

  return (
    <>
      <header className="page-header">
        <p className="eyebrow">{today}</p>
        <h1>Today</h1>
      </header>

      <div className="empty">
        <p className="empty-title">Logging is coming next</p>
        <p>
          Meanwhile, build your <Link to="/foods">food library</Link>.
        </p>
      </div>
    </>
  );
}
