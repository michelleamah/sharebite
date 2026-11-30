// Talks to the ShareBite API and remembers who is signed in.
//
// The session (token, role, user ID, name) is kept in the browser's localStorage,
// so a page refresh keeps you signed in until the 1-hour session ends.

const KEY = "sharebite.session";

export function getSession() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY));
    if (s && new Date(s.expirationTime) > new Date()) return s;
  } catch { /* nothing stored, or it was damaged */ }
  localStorage.removeItem(KEY);
  return null;
}

export function saveSession(s) {
  localStorage.setItem(KEY, JSON.stringify(s));
}

export function clearSession() {
  localStorage.removeItem(KEY);
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// api("GET", "/listings?page=2") or api("POST", "/messages", {claimId: 3, content: "Hi"})
export async function api(method, path, body) {
  const session = getSession();
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (session) headers["Authorization"] = "Bearer " + session.token;

  let res;
  try {
    res = await fetch("/api" + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach ShareBite. Check your connection and try again.");
  }

  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    if (res.status === 401 && session) {
      // The session ran out (sessions last 1 hour) or was logged out elsewhere.
      clearSession();
      window.dispatchEvent(new CustomEvent("session-expired"));
    }
    throw new ApiError(res.status, (data && data.errorMessage) || "Something went wrong. Please try again.");
  }
  return data;
}

// Log in (or start a demo) and load the person's name for the header.
export async function startSession(sessionResponse) {
  const { sessionToken, role, userId, expirationTime, demo } = sessionResponse;
  saveSession({ token: sessionToken, role, userId, expirationTime, demo: !!demo });
  const me = await api("GET", `/${role === "Giver" ? "givers" : "receivers"}/${userId}`);
  const s = { ...getSession(), name: me.name };
  saveSession(s);
  return s;
}
