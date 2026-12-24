import { useEffect, useState } from "react";
import { BrowserRouter, Outlet, Route, Routes } from "react-router";
import { clearToken, fetchMe, getToken, setLoggedOutHandler } from "./api";
import BottomNav from "./components/BottomNav";
import LoginPage from "./pages/LoginPage";
import ProgressPage from "./pages/ProgressPage";
import SettingsPage from "./pages/SettingsPage";
import TodayPage from "./pages/TodayPage";
import WorkoutPage from "./pages/WorkoutPage";
import type { LayoutContext, User } from "./types";
import "./App.css";

// "checking": there is a saved token, and /me hasn't answered yet.
type AuthState = { status: "checking" } | { status: "loggedOut" } | { status: "loggedIn"; user: User };

// Shared frame for every page: the page content, then the tab bar.
function Layout({ context }: { context: LayoutContext }) {
  return (
    <>
      <main>
        <Outlet context={context} />
      </main>
      <BottomNav />
    </>
  );
}

export default function App() {
  // No saved token: straight to the login screen. A token: check it first.
  const [auth, setAuth] = useState<AuthState>(() => (getToken() ? { status: "checking" } : { status: "loggedOut" }));

  // A 401 on any request made with a token (expired, deleted user) lands here.
  useEffect(() => {
    setLoggedOutHandler(() => setAuth({ status: "loggedOut" }));
  }, []);

  // Ask the backend whose token this is, whenever we're "checking".
  useEffect(() => {
    if (auth.status !== "checking") return;
    let ignore = false;
    fetchMe()
      .then((user) => {
        if (!ignore) setAuth({ status: "loggedIn", user });
      })
      .catch(() => {
        // A 401 already cleared the token; any other error (e.g. server down) means log in again.
        if (!ignore) setAuth({ status: "loggedOut" });
      });
    return () => {
      ignore = true;
    };
  }, [auth.status]);

  if (auth.status === "checking") {
    return (
      <main className="login">
        <p className="hint">Loading…</p>
      </main>
    );
  }

  if (auth.status === "loggedOut") {
    // Logging in saves the token; "checking" then loads the user and shows the app.
    return <LoginPage onLoggedIn={() => setAuth({ status: "checking" })} />;
  }

  const context: LayoutContext = {
    user: auth.user,
    logOut: () => {
      clearToken();
      // Back to "/": the router mounts again after the next login and opens the page in the address bar.
      window.history.replaceState(null, "", "/");
      setAuth({ status: "loggedOut" });
    },
    setUser: (user) => setAuth({ status: "loggedIn", user }),
  };

  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout context={context} />}>
          <Route index element={<TodayPage />} />
          <Route path="progress" element={<ProgressPage />} />
          <Route path="workout" element={<WorkoutPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
