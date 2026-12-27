import { useState } from "react";
import { api, setToken } from "../api.js";
import { ALLERGENS, CITIES, DIETS } from "../constants.js";

export default function AuthScreen({ onAuth }) {
  const [mode, setMode] = useState("login");
  const [form, setForm] = useState({
    email: "",
    password: "",
    name: "",
    diet: "veg",
    allergens: [],
    city: "Bengaluru",
    default_budget: 500,
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const set = (key, value) => setForm((f) => ({ ...f, [key]: value }));
  const toggleAllergen = (item) =>
    setForm((f) => ({
      ...f,
      allergens: f.allergens.includes(item)
        ? f.allergens.filter((x) => x !== item)
        : [...f.allergens, item],
    }));

  function switchMode(next) {
    setMode(next);
    setError("");
  }

  async function submit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const payload =
        mode === "login"
          ? { email: form.email, password: form.password }
          : {
              email: form.email,
              password: form.password,
              name: form.name,
              diet: form.diet,
              allergens: form.allergens,
              city: form.city,
              default_budget: Number(form.default_budget) || 500,
            };
      const data = await api(mode === "login" ? "/auth/login" : "/auth/signup", {
        method: "POST",
        body: payload,
        auth: false,
      });
      setToken(data.token);
      onAuth(data.user);
    } catch (err) {
      setError(err.message || "Could not sign in.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="brand auth-brand">
          <span className="brand-mark">TG</span>
          <div>
            <div className="brand-name">
              Twiggy <span>Genie</span>
            </div>
            <div className="brand-sub">AI food ordering with real restaurants</div>
          </div>
        </div>

        <div className="auth-tabs">
          <button
            type="button"
            className={mode === "login" ? "active" : ""}
            onClick={() => switchMode("login")}
          >
            Log in
          </button>
          <button
            type="button"
            className={mode === "signup" ? "active" : ""}
            onClick={() => switchMode("signup")}
          >
            Sign up
          </button>
        </div>

        <form className="form" onSubmit={submit}>
          {mode === "signup" && (
            <label>
              Name
              <input value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="Your name" />
            </label>
          )}

          <label>
            Email
            <input
              type="email"
              required
              value={form.email}
              onChange={(e) => set("email", e.target.value)}
              placeholder="you@example.com"
              autoComplete="email"
            />
          </label>

          <label>
            Password
            <input
              type="password"
              required
              minLength={6}
              value={form.password}
              onChange={(e) => set("password", e.target.value)}
              placeholder="At least 6 characters"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
            />
          </label>

          {mode === "signup" && (
            <>
              <div className="form-row">
                <label>
                  Diet
                  <select value={form.diet} onChange={(e) => set("diet", e.target.value)}>
                    {DIETS.map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  City
                  <select value={form.city} onChange={(e) => set("city", e.target.value)}>
                    {CITIES.map((city) => (
                      <option key={city} value={city}>
                        {city}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label>
                Order budget (Rs)
                <input
                  type="number"
                  min="50"
                  step="50"
                  value={form.default_budget}
                  onChange={(e) => set("default_budget", e.target.value)}
                />
              </label>

              <fieldset className="chips">
                <legend>Allergens to avoid</legend>
                <div className="chip-row">
                  {ALLERGENS.map((item) => (
                    <button
                      type="button"
                      key={item}
                      className={`chip ${form.allergens.includes(item) ? "on" : ""}`}
                      onClick={() => toggleAllergen(item)}
                    >
                      {item.replace("_", " ")}
                    </button>
                  ))}
                </div>
              </fieldset>
            </>
          )}

          {error && <div className="inline-error">{error}</div>}

          <button className="btn primary wide" type="submit" disabled={busy}>
            {busy ? "Please wait..." : mode === "login" ? "Log in" : "Create account"}
          </button>
        </form>
      </div>
    </div>
  );
}
