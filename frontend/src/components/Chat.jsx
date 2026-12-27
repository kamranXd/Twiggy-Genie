import { useEffect, useRef, useState } from "react";
import { formatTime } from "../format.js";

const TOOL_LABELS = {
  search_restaurants: "Search restaurants",
  get_menu: "Read menu",
  add_to_cart: "Update cart",
  view_cart: "View cart",
  preview_order: "Preview order",
  place_order: "Place order",
  track_order: "Track order",
  cancel_order: "Cancel order",
};

const SUGGESTIONS = [
  "Find a veg dinner under Rs 400",
  "Show my cart",
  "Track my last order",
];

function summarize(step) {
  if (step.pending) return "running...";
  if (step.blocked) return "Blocked by the confirmation gate";
  if (!step.ok) return step.error || "Failed";
  const r = step.result || {};
  switch (step.name) {
    case "search_restaurants":
      return `${r.count ?? 0} restaurant(s) found`;
    case "get_menu":
      return `${r.name || r.id}: ${(r.dishes || []).length} dish(es)`;
    case "view_cart":
    case "add_to_cart":
      return r.empty
        ? "Cart is empty"
        : `${(r.items || []).length} line(s), total Rs ${r.total}`;
    case "preview_order":
      return `Total Rs ${r.total}${
        r.needs_extra_confirmation ? " - extra confirmation needed" : ""
      } - confirmation id ready`;
    case "place_order":
      return `Order #${r.id} placed - total Rs ${r.total}`;
    case "track_order":
      return `Order #${r.id}: ${r.status}${
        r.remaining_minutes != null ? ` - about ${r.remaining_minutes} min left` : ""
      }`;
    case "cancel_order":
      return `Order #${r.id}: ${r.status}`;
    default:
      return "ok";
  }
}

function ToolTrace({ steps }) {
  const [open, setOpen] = useState(true);
  if (!steps || steps.length === 0) return null;

  return (
    <div className="trace">
      <button type="button" className="trace-toggle" onClick={() => setOpen((v) => !v)}>
        {open ? "Hide" : "Show"} tool trace ({steps.length})
      </button>
      {open && (
        <ol className="trace-list">
          {steps.map((step, i) => {
            const state = step.pending
              ? "pending"
              : step.blocked
              ? "blocked"
              : step.ok
              ? "ok"
              : "fail";
            const icon = step.pending ? "..." : step.blocked ? "!" : step.ok ? "OK" : "X";
            return (
              <li key={i} className={`trace-step ${state}`}>
                <div className="trace-head">
                  <span className="trace-icon">{icon}</span>
                  <strong>{TOOL_LABELS[step.name] || step.name}</strong>
                  <code className="trace-name">{step.name}</code>
                </div>
                <div className="trace-summary">{summarize(step)}</div>
                <details className="trace-detail">
                  <summary>Input and output</summary>
                  <pre>
                    {JSON.stringify(
                      {
                        input: step.arguments || {},
                        output: step.result ?? step.error ?? null,
                      },
                      null,
                      2
                    )}
                  </pre>
                </details>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

export default function Chat({
  user,
  messages,
  busy,
  onSend,
  pendingConfirmation,
  onConfirm,
  onDismissPending,
}) {
  const [input, setInput] = useState("");
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy, pendingConfirmation]);

  function submit(e) {
    e.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    onSend(text);
  }

  const lastIndex = messages.length - 1;
  const budgetText = user.default_budget != null ? `Rs ${user.default_budget}` : "no limit";

  return (
    <div className="chat">
      <div className="messages">
        {messages.length === 0 && (
          <div className="empty-chat">
            <h2>What would you like to eat?</h2>
            <p>
              Genie searches real Twiggy restaurants, respects your profile, and always asks
              before it places an order.
            </p>
            <div className="profile-summary">
              <span>Diet: {user.diet}</span>
              <span>Allergens: {(user.allergens || []).join(", ") || "none"}</span>
              <span>City: {user.city}</span>
              <span>Budget: {budgetText}</span>
            </div>
            <div className="suggestions">
              {SUGGESTIONS.map((text) => (
                <button key={text} className="suggestion" disabled={busy} onClick={() => onSend(text)}>
                  {text}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, i) => {
          const isLast = i === lastIndex;
          const showConfirm =
            m.role === "assistant" && isLast && !busy && !m.error && pendingConfirmation;

          return (
            <div key={i} className={`bubble-row ${m.role}`}>
              <div className={`bubble ${m.role}`}>
                {m.role === "assistant" && <ToolTrace steps={m.trace} />}

                {m.text && <div className="bubble-text">{m.text}</div>}

                {m.role === "assistant" && !m.text && !m.error && busy && isLast && (
                  <div className="typing">Genie is thinking...</div>
                )}

                {m.error && <div className="bubble-error">{m.error}</div>}

                {showConfirm && (
                  <div className="confirm-card">
                    <div className="confirm-title">Confirm your order</div>
                    <div className="confirm-row">
                      <span>Total to pay</span>
                      <strong>Rs {pendingConfirmation.total}</strong>
                    </div>
                    <div className="confirm-meta">
                      Confirmation ID: <code>{pendingConfirmation.confirmation_id}</code>
                    </div>
                    {pendingConfirmation.needs_extra_confirmation && (
                      <div className="confirm-warn">
                        High-value or over-budget order. It needs one more clear yes from you.
                      </div>
                    )}
                    <div className="confirm-meta">
                      Valid until {formatTime(pendingConfirmation.expires_at)}
                    </div>
                    <div className="confirm-actions">
                      <button className="btn primary" onClick={onConfirm}>
                        {pendingConfirmation.needs_extra_confirmation
                          ? "Confirm extra amount and place order"
                          : "Confirm and place order"}
                      </button>
                      <button className="btn ghost" onClick={onDismissPending}>
                        Not now
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          );
        })}
        <div ref={bottomRef} />
      </div>

      <form className="composer" onSubmit={submit}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask for a dish, a cart change, or an order status..."
          disabled={busy}
          maxLength={2000}
          aria-label="Message to Genie"
        />
        <button className="btn primary" type="submit" disabled={busy || !input.trim()}>
          {busy ? "Wait..." : "Send"}
        </button>
      </form>
    </div>
  );
}
