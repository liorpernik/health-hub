import { useState } from "react";
import { Link, useOutletContext } from "react-router";
import type { LayoutContext } from "../types";

export default function TodayPage() {
  const { user, logOut } = useOutletContext<LayoutContext>();
  // Read the clock once, when the page opens, not on every render.
  const [today] = useState(() =>
    new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }),
  );

  return (
    <>
      <header className="page-header">
        <div className="account-row">
          <p className="eyebrow">{today}</p>
          <button type="button" className="link-button account-button" onClick={logOut}>
            Log out
          </button>
        </div>
        <h1>Hi, {user.username}</h1>
      </header>

      <div className="empty">
        <p className="empty-title">Logging is coming next</p>
        <p>
          Meanwhile, build your <Link to="/recipes">recipes</Link>.
        </p>
      </div>
    </>
  );
}
