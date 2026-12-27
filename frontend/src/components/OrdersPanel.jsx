import { useState } from "react";
import { api } from "../api.js";
import { formatTime } from "../format.js";

const STATUS_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const STATUS_LABEL = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

export default function OrdersPanel({ orders, onOrdersChanged }) {
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [tracked, setTracked] = useState({});

  async function track(orderId) {
    setBusyId(orderId);
    setError("");
    try {
      const data = await api(`/orders/${orderId}`);
      setTracked((prev) => ({ ...prev, [orderId]: data.remaining_minutes }));
      await onOrdersChanged();
    } catch (err) {
      setError(err.message || "Could not load the order.");
    } finally {
      setBusyId(null);
    }
  }

  async function cancel(orderId) {
    setBusyId(orderId);
    setError("");
    try {
      await api(`/orders/${orderId}/cancel`, { method: "POST" });
    } catch (err) {
      setError(err.message || "Could not cancel the order.");
    } finally {
      await onOrdersChanged();
      setBusyId(null);
    }
  }

  if (orders.length === 0) {
    return (
      <div className="panel-empty">
        <p>No orders yet.</p>
        <p className="muted">Ask Genie to find a dish and confirm the preview to place an order.</p>
      </div>
    );
  }

  return (
    <div className="orders">
      <div className="orders-head">
        <h3>Your orders</h3>
        <button className="btn ghost small" onClick={onOrdersChanged} disabled={busyId !== null}>
          Refresh
        </button>
      </div>

      {error && <div className="inline-error">{error}</div>}

      {orders.map((order) => {
        const cancelled = order.status === "CANCELLED";
        const stepIndex = STATUS_STEPS.indexOf(order.status);
        const remaining = tracked[order.id];
        const live = !cancelled && order.status !== "DELIVERED";

        return (
          <article key={order.id} className="order-card">
            <div className="order-top">
              <div>
                <div className="order-title">Order #{order.id}</div>
                <div className="muted">
                  {order.restaurant_name} - placed at {formatTime(order.placed_at)}
                </div>
              </div>
              <span className={`status-pill ${order.status.toLowerCase()}`}>
                {STATUS_LABEL[order.status] || order.status}
              </span>
            </div>

            {!cancelled && (
              <ol className="steps">
                {STATUS_STEPS.map((step, i) => (
                  <li
                    key={step}
                    className={i < stepIndex ? "done" : i === stepIndex ? "current" : ""}
                  >
                    <span className="step-dot" />
                    <span className="step-label">{STATUS_LABEL[step]}</span>
                  </li>
                ))}
              </ol>
            )}

            <ul className="order-items">
              {order.items.map((item, i) => (
                <li key={i}>
                  <span>
                    {item.quantity} x {item.name}
                  </span>
                  <span>Rs {item.line_total}</span>
                </li>
              ))}
            </ul>

            <div className="order-totals">
              <div>
                <span>Delivery fee</span>
                <span>Rs {order.delivery_fee}</span>
              </div>
              <div className="cart-total">
                <span>Total</span>
                <span>Rs {order.total}</span>
              </div>
            </div>

            <div className="order-meta muted">
              <span>
                ETA: {order.eta_minutes} min
                {live && remaining != null ? ` - about ${remaining} min left` : ""}
              </span>
              <span>Deliver to: {order.address}</span>
            </div>

            <div className="timeline">
              {order.events.map((event, i) => (
                <span key={i} className="timeline-item">
                  {STATUS_LABEL[event.status] || event.status} {formatTime(event.at)}
                </span>
              ))}
            </div>

            <div className="order-actions">
              {live && (
                <button
                  className="btn ghost small"
                  onClick={() => track(order.id)}
                  disabled={busyId === order.id}
                >
                  {busyId === order.id ? "Loading..." : "Track"}
                </button>
              )}
              {order.can_cancel && (
                <button
                  className="btn danger small"
                  onClick={() => cancel(order.id)}
                  disabled={busyId === order.id}
                >
                  Cancel order
                </button>
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}
