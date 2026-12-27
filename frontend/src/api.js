// Small fetch helpers for the Twiggy backend.
// The login token is stored in localStorage and sent as a bearer token.
const TOKEN_KEY = "twiggy_token";

// Backend base URL. Empty in dev (Vite proxy handles /api). Set VITE_API_BASE at build time for a deployed frontend.
const API_BASE = (import.meta.env.VITE_API_BASE || "").replace(/\/$/, "");

export function getToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  constructor(message, code, status) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

function errorFrom(status, data) {
  const detail = data && data.detail;
  const message =
    typeof detail === "string" ? detail : (detail && detail.message) || `Request failed (${status}).`;
  const code = detail && detail.code ? detail.code : `HTTP_${status}`;
  return new ApiError(message, code, status);
}

export async function api(path, { method = "GET", body, auth = true } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (auth) {
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  }
  let response;
  try {
    response = await fetch(`${API_BASE}/api${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("Cannot reach the server. Is the backend running on port 8000?", "NETWORK", 0);
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    // empty body
  }
  if (!response.ok) throw errorFrom(response.status, data);
  return data;
}

// POST /api/chat/stream and call onEvent for each Server-Sent Event.
// Events: tool_call, tool_result, message, done, error.
export async function streamChat({ message, sessionId, onEvent }) {
  const headers = { "Content-Type": "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(`${API_BASE}/api/chat/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify({ message, session_id: sessionId || null }),
    });
  } catch {
    throw new ApiError("Cannot reach the server. Is the backend running on port 8000?", "NETWORK", 0);
  }
  if (!response.ok) {
    let data = null;
    try {
      data = await response.json();
    } catch {
      // not JSON
    }
    throw errorFrom(response.status, data);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const handleBlock = (block) => {
    for (const line of block.split("\n")) {
      if (!line.startsWith("data:")) continue;
      const payload = line.slice(5).trim();
      if (!payload) continue;
      try {
        onEvent(JSON.parse(payload));
      } catch {
        // ignore malformed event
      }
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let index;
    while ((index = buffer.indexOf("\n\n")) !== -1) {
      handleBlock(buffer.slice(0, index));
      buffer = buffer.slice(index + 2);
    }
  }
  if (buffer.trim()) handleBlock(buffer);
}
