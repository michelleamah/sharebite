// Your profile, and placeholders for screens still being built.

import { api } from "../api.js";
import { logout } from "../app.js";
import { html, render } from "../ui.js";

export async function profile(el, _params, session) {
  const me = await api("GET", `/${session.role === "Giver" ? "givers" : "receivers"}/${session.userId}`);
  render(el, html`
    <div class="page-head"><h1>${me.name}</h1>
      <p>${session.role === "Giver" ? "🏡 Giver" : "🧺 Receiver"} · member since
        ${new Date(me.createdDate).toLocaleDateString(undefined, { month: "long", year: "numeric" })}</p></div>
    <div class="card stack" style="max-width:560px">
      <div><span class="muted small">Email</span><br>${me.email}</div>
      <div><span class="muted small">Phone</span><br>${me.phone}
        <br><span class="small muted">Only shown to the other person on a claim.</span></div>
      <div><button class="btn btn-secondary" id="profile-logout">Log out</button></div>
    </div>`);
  el.querySelector("#profile-logout").addEventListener("click", logout);
}

export function comingSoon(title, stage) {
  return (el) => render(el, html`
    <div class="page-head"><h1>${title}</h1></div>
    <div class="empty coming-soon"><span class="ico">🌱</span>
      <h3>Coming in ${stage}</h3><p>This screen is being built next.</p></div>`);
}
