import { useState } from "react";
import { api } from "../api.js";
import { ALLERGENS, CITIES, DIETS } from "../constants.js";

export default function ProfilePanel({ user, onSaved }) {
  const [form, setForm] = useState({
    name: user.name || "",
    diet: user.diet,
    allergens: user.allergens || [],
    city: user.city,
    address: user.address || "",
    default_budget: user.default_budget ?? 500,
  });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const set = (key, value) => setForm((f) => ({ ...f, [key]: value }));
  const toggleAllergen = (item) =>
    setForm((f) => ({
      ...f,
      allergens: f.allergens.includes(item)
        ? f.allergens.filter((x) => x !== item)
        : [...f.allergens, item],
    }));

  async function save(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const updated = await api("/auth/me", {
        method: "PUT",
        body: {
          name: form.name,
          diet: form.diet,
          allergens: form.allergens,
          city: form.city,
          address: form.address,
          default_budget: form.default_budget === "" ? null : Number(form.default_budget),
        },
      });
      onSaved(updated);
      setMessage("Profile saved.");
    } catch (err) {
      setError(err.message || "Could not save the profile.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form profile-form" onSubmit={save}>
      <div className="panel-head">
        <h3>Your profile</h3>
        <div className="muted">{user.email}</div>
      </div>

      <label>
        Name
        <input value={form.name} onChange={(e) => set("name", e.target.value)} />
      </label>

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

      <label>
        Delivery address
        <input value={form.address} onChange={(e) => set("address", e.target.value)} />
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

      {error && <div className="inline-error">{error}</div>}
      {message && <div className="inline-ok">{message}</div>}

      <button className="btn primary" type="submit" disabled={busy}>
        {busy ? "Saving..." : "Save profile"}
      </button>
      <p className="hint">
        Genie uses these rules on every cart change, preview and order. Old previews are checked
        again when you place the order.
      </p>
    </form>
  );
}
