import { useCallback, useEffect, useRef, useState } from "react";
import { api, clearToken, getToken, streamChat } from "./api.js";
import AuthScreen from "./components/AuthScreen.jsx";
import Chat from "./components/Chat.jsx";
import CartPanel from "./components/CartPanel.jsx";
import OrdersPanel from "./components/OrdersPanel.jsx";
import ProfilePanel from "./components/ProfilePanel.jsx";

const EMPTY_CART = {
  items: [],
  restaurant: null,
  subtotal: 0,
  delivery_fee: 0,
  total: 0,
  eta_minutes: null,
  default_budget: null,
  within_budget: true,
  empty: true,
};

const PANELS = [
  ["cart", "Cart"],
  ["orders", "Orders"],
  ["profile", "Profile"],
];

export default function App() {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(true);
  const [panel, setPanel] = useState("cart");
  const [cart, setCart] = useState(EMPTY_CART);
  const [orders, setOrders] = useState([]);
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const [pendingConfirmation, setPendingConfirmation] = useState(null);
  const [sessionId, setSessionId] = useState(null);
  const [notice, setNotice] = useState("");
  const busyRef = useRef(false);

  const logout = useCallback(() => {
    clearToken();
    setUser(null);
    setCart(EMPTY_CART);
    setOrders([]);
    setMessages([]);
    setPendingConfirmation(null);
    setSessionId(null);
    setNotice("");
  }, []);

  const handleError = useCallback(
    (err) => {
      if (err && err.status === 401) logout();
      else setNotice((err && err.message) || "Something went wrong.");
    },
    [logout]
  );

  const refreshCart = useCallback(async () => {
    try {
      setCart(await api("/cart"));
    } catch (err) {
      handleError(err);
    }
  }, [handleError]);

  const refreshOrders = useCallback(async () => {
    try {
      const data = await api("/orders");
      setOrders(data.orders || []);
    } catch (err) {
      handleError(err);
    }
  }, [handleError]);

  // On page load, reuse a saved token.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!getToken()) {
        setBooting(false);
        return;
      }
      try {
        const me = await api("/auth/me");
        if (!cancelled) {
          setUser(me);
          await Promise.all([refreshCart(), refreshOrders()]);
        }
      } catch {
        clearToken();
      } finally {
        if (!cancelled) setBooting(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshCart, refreshOrders]);

  // While the Orders panel is open, refresh so the status simulator shows progress.
  useEffect(() => {
    if (!user || panel !== "orders") return undefined;
    const id = setInterval(refreshOrders, 10000);
    return () => clearInterval(id);
  }, [user, panel, refreshOrders]);

  function handleAuth(profile) {
    setUser(profile);
    setMessages([]);
    setSessionId(null);
    setPendingConfirmation(null);
    setNotice("");
    setPanel("cart");
    refreshCart();
    refreshOrders();
  }

  function handleProfileSaved(updated) {
    setUser(updated);
    refreshCart();
  }

  // A cart button changed the cart, so an old preview is no longer valid.
  async function handleCartChanged() {
    setPendingConfirmation(null);
    await Promise.all([refreshCart(), refreshOrders()]);
  }

  async function send(text) {
    const message = text.trim();
    if (!message || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setNotice("");
    setPendingConfirmation(null);
    setMessages((prev) => [
      ...prev,
      { role: "user", text: message },
      { role: "assistant", text: "", trace: [] },
    ]);

    const applyEvent = (event) => {
      setMessages((prev) => {
        const next = [...prev];
        const last = { ...next[next.length - 1] };
        const trace = [...(last.trace || [])];
        let finalTrace = trace;

        if (event.type === "tool_call") {
          trace.push({ name: event.name, arguments: event.arguments || {}, pending: true });
        } else if (event.type === "tool_result") {
          for (let i = trace.length - 1; i >= 0; i--) {
            if (trace[i].pending && trace[i].name === event.name) {
              trace[i] = {
                ...trace[i],
                pending: false,
                ok: event.ok,
                result: event.result,
                error: event.error,
                blocked: event.blocked,
              };
              break;
            }
          }
        } else if (event.type === "message") {
          last.text = event.text || "";
        } else if (event.type === "done") {
          last.text = event.reply || last.text;
          finalTrace = event.tool_calls || trace;
        } else if (event.type === "error") {
          last.error = event.message || "Something went wrong.";
        }

        last.trace = finalTrace;
        next[next.length - 1] = last;
        return next;
      });
    };

    try {
      await streamChat({
        message,
        sessionId,
        onEvent: (event) => {
          if (event.type === "done") {
            setSessionId(event.session_id);
            setPendingConfirmation(event.pending_confirmation || null);
          }
          applyEvent(event);
        },
      });
      await Promise.all([refreshCart(), refreshOrders()]);
    } catch (err) {
      handleError(err);
      setMessages((prev) => {
        const next = [...prev];
        const last = { ...next[next.length - 1] };
        if (!last.text) last.error = (err && err.message) || "Something went wrong.";
        next[next.length - 1] = last;
        return next;
      });
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  function confirmOrder() {
    if (!pendingConfirmation) return;
    const text = pendingConfirmation.needs_extra_confirmation
      ? "Yes, I confirm this high-value order. Place it."
      : "Yes, place the order.";
    send(text);
  }

  if (booting) return <div className="boot">Loading Twiggy Genie...</div>;
  if (!user) return <AuthScreen onAuth={handleAuth} />;

  const cartCount = (cart.items || []).reduce((sum, item) => sum + item.quantity, 0);

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">TG</span>
          <div>
            <div className="brand-name">
              Twiggy <span>Genie</span>
            </div>
            <div className="brand-sub">Chat. Check. Confirm. Eat.</div>
          </div>
        </div>
        <div className="topbar-right">
          <span className="who" title={user.email}>
            {user.name || user.email}
          </span>
          <button className="btn ghost" onClick={logout}>
            Log out
          </button>
        </div>
      </header>

      {notice && (
        <div className="notice" role="alert">
          <span>{notice}</span>
          <button onClick={() => setNotice("")} aria-label="Dismiss">
            ×
          </button>
        </div>
      )}

      <main className="layout">
        <section className="chat-col">
          <Chat
            user={user}
            messages={messages}
            busy={busy}
            onSend={send}
            pendingConfirmation={pendingConfirmation}
            onConfirm={confirmOrder}
            onDismissPending={() => setPendingConfirmation(null)}
          />
        </section>

        <aside className="side-col">
          <nav className="tabs">
            {PANELS.map(([key, label]) => (
              <button
                key={key}
                className={`tab ${panel === key ? "active" : ""}`}
                onClick={() => setPanel(key)}
              >
                {label}
                {key === "cart" && cartCount > 0 && <span className="badge">{cartCount}</span>}
                {key === "orders" && orders.length > 0 && <span className="badge gray">{orders.length}</span>}
              </button>
            ))}
          </nav>
          <div className="panel-body">
            {panel === "cart" && <CartPanel cart={cart} onCartChanged={handleCartChanged} />}
            {panel === "orders" && <OrdersPanel orders={orders} onOrdersChanged={refreshOrders} />}
            {panel === "profile" && <ProfilePanel user={user} onSaved={handleProfileSaved} />}
          </div>
        </aside>
      </main>
    </div>
  );
}
