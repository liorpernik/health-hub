import { useState, type FormEvent } from "react";
import { logIn, register } from "../api";

type Mode = "login" | "register";

// Called after a successful login, so App can load the user and show the app.
export default function LoginPage({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [mode, setMode] = useState<Mode>("login");
  const [login, setLogin] = useState(""); // username or email, for logging in
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function switchMode(newMode: Mode) {
    setMode(newMode);
    setError(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "register") {
        await register({ email, username, password });
        await logIn(username, password); // a new account logs straight in
      } else {
        await logIn(login, password);
      }
      onLoggedIn();
    } catch (error) {
      // e.g. "Incorrect email or password", "Username taken"
      setError(error instanceof Error ? error.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  const isRegister = mode === "register";

  return (
    <main className="login">
      <header className="page-header">
        <p className="eyebrow">Health Hub</p>
        <h1>{isRegister ? "Create account" : "Log in"}</h1>
      </header>

      <div className="segmented" role="tablist" aria-label="Log in or create an account">
        <button
          type="button"
          role="tab"
          aria-selected={!isRegister}
          className={!isRegister ? "selected" : undefined}
          onClick={() => switchMode("login")}
        >
          Log in
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={isRegister}
          className={isRegister ? "selected" : undefined}
          onClick={() => switchMode("register")}
        >
          Create account
        </button>
      </div>

      {/* autoComplete values tell the browser and password managers what to fill in. */}
      <form onSubmit={handleSubmit}>
        {isRegister ? (
          <>
            <label className="field">
              <span className="field-label">Email</span>
              <input
                type="email"
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
            </label>
            <label className="field">
              <span className="field-label">
                Username <span className="unit">3–30 letters, digits, . or _</span>
              </span>
              <input
                autoComplete="username"
                autoCapitalize="none"
                // Capitals are allowed here; the backend saves them lowercase.
                pattern="[A-Za-z0-9._]{3,30}"
                title="3–30 letters (a–z), digits, dots or underscores"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                required
              />
            </label>
          </>
        ) : (
          <label className="field">
            <span className="field-label">Username or email</span>
            <input
              autoComplete="username"
              autoCapitalize="none"
              value={login}
              onChange={(event) => setLogin(event.target.value)}
              required
            />
          </label>
        )}

        <label className="field">
          <span className="field-label">
            Password {isRegister && <span className="unit">at least 8 characters</span>}
          </span>
          <input
            type="password"
            autoComplete={isRegister ? "new-password" : "current-password"}
            minLength={isRegister ? 8 : undefined}
            maxLength={128}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>

        {error && (
          <p className="errors" role="alert">
            {error}
          </p>
        )}

        <button type="submit" className="primary" disabled={busy}>
          {busy ? "One moment…" : isRegister ? "Create account" : "Log in"}
        </button>
      </form>
    </main>
  );
}
