// The app shell: picks the screen from the address (#/browse, #/listing/12, ...),
// draws the navigation for the signed-in role, and handles demo, log out and
// expired sessions. Each screen lives in js/views/.

import { api, clearSession, getSession, startSession } from "./api.js";
import { html, render, toast } from "./ui.js";
import { icon } from "./icons.js";
import * as landing from "./views/landing.js";
import * as auth from "./views/auth.js";
import * as account from "./views/account.js";
import * as receiver from "./views/receiver.js";
import * as giver from "./views/giver.js";
import * as claim from "./views/claim.js";

// ------------------------------------------------------------------ routes
// path: the part after "#/". ":id" matches a number. role: who may open it
// (omit for any signed-in user); public: no login needed.
const routes = [
  { path: "", view: landing.show, public: true },
  { path: "login", view: auth.login, public: true },
  { path: "signup", view: auth.signup, public: true },
  { path: "profile", view: account.profile },

  // Receiver screens
  { path: "browse", role: "Receiver", view: receiver.browse },
  { path: "listing/:id", role: "Receiver", view: receiver.detail },
  { path: "favourites", role: "Receiver", view: receiver.favourites },
  { path: "claims", role: "Receiver", view: receiver.claims },

  // Shared claim page: messages, confirm, cancel, rate, report
  { path: "claim/:id", view: claim.claimPage },

  // Giver screens
  { path: "dashboard", role: "Giver", view: giver.dashboard },
  { path: "post", role: "Giver", view: giver.post },
  { path: "post/at/:loc", role: "Giver", view: giver.post },
  { path: "mine/:id", role: "Giver", view: giver.mine },
  { path: "edit/:id", role: "Giver", view: giver.edit },
  { path: "copy/:id", role: "Giver", view: giver.copy },
  { path: "locations", role: "Giver", view: giver.locations },
];

const NAV = {
  Receiver: [
    { href: "#/browse", icon: "shopping-basket", label: "Browse" },
    { href: "#/favourites", icon: "heart", label: "Favourites" },
    { href: "#/claims", icon: "handshake", label: "My claims" },
    { href: "#/profile", icon: "user", label: "Profile" },
  ],
  Giver: [
    { href: "#/dashboard", icon: "house", label: "Dashboard" },
    { href: "#/post", icon: "plus", label: "Post food" },
    { href: "#/locations", icon: "map-pin", label: "Locations" },
    { href: "#/profile", icon: "user", label: "Profile" },
  ],
};

export function homeFor(role) {
  return role === "Giver" ? "#/dashboard" : "#/browse";
}

export function go(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

function match(path) {
  const parts = path.split("/").filter(Boolean);
  for (const r of routes) {
    const want = r.path.split("/").filter(Boolean);
    if (want.length !== parts.length) continue;
    const params = {};
    const ok = want.every((w, i) => {
      if (w.startsWith(":")) {
        if (!/^\d+$/.test(parts[i])) return false;
        params[w.slice(1)] = Number(parts[i]);
        return true;
      }
      return w === parts[i];
    });
    if (ok) return { route: r, params };
  }
  return null;
}

// ------------------------------------------------------------------ chrome
function drawChrome(session) {
  document.body.classList.toggle("signed-in", !!session);
  document.body.classList.toggle("signed-out", !session);
  const current = "#/" + location.hash.replace(/^#\/?/, "").split("/")[0];

  const links = session ? NAV[session.role] : [];
  const link = (n, cls = "") => html`<a href="${n.href}" class="${cls} ${n.href === current ? "active" : ""}"
      ${n.href === current ? html`aria-current="page"` : ""}><span class="ico" aria-hidden="true">${icon(n.icon)}</span> ${n.label}</a>`;
  render(document.getElementById("top-nav"), links.map((n) => link(n)));
  const tabbar = document.getElementById("tabbar");
  render(tabbar, links.map((n) => link(n)));
  tabbar.hidden = !session;

  render(document.getElementById("header-actions"), session
    ? html`<button class="btn btn-ghost btn-sm" id="logout-btn">Log out</button>`
    : html`<a href="#/login">Log in</a><a class="btn btn-primary btn-sm" href="#/signup">Sign up</a>`);
  const lo = document.getElementById("logout-btn");
  if (lo) lo.addEventListener("click", logout);

  const banner = document.getElementById("demo-banner");
  banner.hidden = !(session && session.demo);
  if (session && session.demo) {
    const other = session.role === "Giver" ? "Receiver" : "Giver";
    render(banner, html`<div class="wrap">
      <span>${icon("hand")} You're exploring as <b>${session.name.replace(" (demo)", "")}</b>, a demo ${session.role}.</span>
      <button type="button" id="switch-demo">Try as ${other} instead</button>
      <button type="button" id="exit-demo">Exit demo</button></div>`);
    banner.querySelector("#switch-demo").addEventListener("click", () => tryDemo(other));
    banner.querySelector("#exit-demo").addEventListener("click", logout);
  }
}

// ------------------------------------------------------------------ router
async function route() {
  const session = getSession();
  const path = location.hash.replace(/^#\/?/, "");
  const found = match(path);
  const main = document.getElementById("app");

  if (!found) return go(session ? homeFor(session.role) : "#/");
  const { route: r, params } = found;
  if (!r.public && !session) return go("#/login");
  if (session && r.public) return go(homeFor(session.role));   // already signed in
  if (r.role && session.role !== r.role) return go(homeFor(session.role));

  drawChrome(session);
  render(main, html`<div class="wrap"><p class="loading">Loading…</p></div>`);
  window.scrollTo(0, 0);
  const el = document.createElement("div");
  el.className = "wrap";
  try {
    await r.view(el, params, session);
    main.replaceChildren(el);
  } catch (e) {
    if (e.status === 401) return;          // handled by the session-expired event
    render(main, html`<div class="wrap"><div class="empty"><span class="ico">${icon("frown")}</span>
      <h3>Something went wrong</h3><p>${e.message}</p>
      <a class="btn btn-secondary" href="${session ? homeFor(session.role) : "#/"}">Go home</a></div></div>`);
  }
}

// ------------------------------------------------------- session actions
export async function tryDemo(role) {
  try {
    const s = await startSession(await api("POST", "/demo-sessions", { role }));
    toast(`Welcome, ${s.name.replace(" (demo)", "")}! This is a demo account, so explore freely.`);
    go(homeFor(role));
  } catch (e) {
    toast(e.message, "error");
  }
}

export async function logout() {
  try { await api("DELETE", "/sessions/current"); } catch { /* already gone */ }
  clearSession();
  toast("You're logged out. See you soon!");
  go("#/");
}

window.addEventListener("session-expired", () => {
  toast("Your session ended, so please log in again.", "error");
  go("#/login");
});
window.addEventListener("hashchange", route);
route();
