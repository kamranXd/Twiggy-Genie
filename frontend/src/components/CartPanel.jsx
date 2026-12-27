import { useState } from "react";
import { api } from "../api.js";

export default function CartPanel({ cart, onCartChanged }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function change(dishId, quantity, replaceQuantity) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api("/cart/items", {
        method: "POST",
        body: { dish_id: dishId, quantity, replace_quantity: replaceQuantity },
      });
      await onCartChanged();
    } catch (err) {
      setError(err.message || "Could not update the cart.");
    } finally {
      setBusy(false);
    }
  }

  if (!cart || cart.empty) {
    return (
      <div className="panel-empty">
        <p>Your cart is empty.</p>
        <p className="muted">Ask Genie in the chat to find a dish for you.</p>
      </div>
    );
  }

  return (
    <div className="cart">
      <div className="panel-head">
        <h3>{cart.restaurant?.name}</h3>
        <div className="muted">
          {cart.restaurant?.cuisine} - {cart.restaurant?.city}
        </div>
      </div>

      {error && <div className="inline-error">{error}</div>}

      <ul className="cart-items">
        {cart.items.map((item) => (
          <li key={item.dish_id} className="cart-item">
            <div className="cart-item-main">
              <span className={`veg-dot ${item.veg_type}`} title={item.veg_type} />
              <div>
                <div className="cart-item-name">{item.name}</div>
                <div className="muted">Rs {item.unit_price} each</div>
              </div>
            </div>
            <div className="qty">
              <button
                onClick={() => change(item.dish_id, item.quantity - 1, item.quantity - 1 > 0)}
                disabled={busy}
                aria-label={`Decrease ${item.name}`}
              >
                -
              </button>
              <span>{item.quantity}</span>
              <button
                onClick={() => change(item.dish_id, 1, false)}
                disabled={busy}
                aria-label={`Increase ${item.name}`}
              >
                +
              </button>
            </div>
            <div className="line-total">Rs {item.line_total}</div>
            <button
              className="link-danger"
              onClick={() => change(item.dish_id, 0, false)}
              disabled={busy}
            >
              Remove
            </button>
          </li>
        ))}
      </ul>

      <div className="cart-summary">
        <div>
          <span>Subtotal</span>
          <span>Rs {cart.subtotal}</span>
        </div>
        <div>
          <span>Delivery fee</span>
          <span>Rs {cart.delivery_fee}</span>
        </div>
        <div className="cart-total">
          <span>Total</span>
          <span>Rs {cart.total}</span>
        </div>
        {cart.eta_minutes != null && (
          <div className="muted">Estimated delivery in about {cart.eta_minutes} min</div>
        )}
        {cart.within_budget === false && (
          <div className="confirm-warn">Total is above your budget of Rs {cart.default_budget}.</div>
        )}
      </div>

      <p className="hint">
        To place the order, tell Genie in the chat: "Preview my order". Genie shows the total and
        asks for your yes first. You can also edit the cart by chat: "make it two", "remove X".
      </p>
    </div>
  );
}
