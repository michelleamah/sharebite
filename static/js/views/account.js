// Your profile: details, rating summary and the ratings you received (with replies).
// Also placeholders for screens still being built.

import { api } from "../api.js";
import { logout } from "../app.js";
import { html, render } from "../ui.js";
import { icon } from "../icons.js";
import { ratingItem, replyFor, summary, summaryCard, wireReplies } from "./ratings.js";

export async function profile(el, params, session) {
  const [me, mySummary, received] = await Promise.all([
    api("GET", `/${session.role === "Giver" ? "givers" : "receivers"}/${session.userId}`),
    summary(session.role, session.userId),
    api("GET", "/ratings?pageSize=50"),
  ]);
  const replies = await Promise.all(received.data.map((r) => replyFor(r.id)));

  render(el, html`
    <div class="page-head"><h1>${me.name}</h1>
      <p>${session.role === "Giver" ? html`${icon("house")} Giver` : html`${icon("shopping-basket")} Receiver`} · member since
        ${new Date(me.createdDate).toLocaleDateString(undefined, { month: "long", year: "numeric" })}</p></div>
    <div class="claim-grid">
      <div class="stack">
        <div class="card"><h2>Your rating</h2>${summaryCard(mySummary)}
          <p class="small muted" style="margin:12px 0 0">Neighbours see this summary when they share food with you.</p></div>
        <div class="card stack">
          <h2>Your details</h2>
          <div><span class="muted small">Email</span><br>${me.email}</div>
          <div><span class="muted small">Phone</span><br>${me.phone}
            <br><span class="small muted">Only shown to the other person on a claim.</span></div>
          <div><button class="btn btn-secondary" id="profile-logout">Log out</button></div>
        </div>
      </div>
      <div class="card">
        <h2>Ratings you received</h2>
        ${received.data.length
          ? html`<div>${received.data.map((r, i) => ratingItem(r, replies[i], true))}</div>
            <p class="small muted" style="margin:8px 0 0">You can post one reply to each rating.</p>`
          : html`<p class="muted">No ratings yet. They appear here after a completed pickup.</p>`}
      </div>
    </div>`);
  el.querySelector("#profile-logout").addEventListener("click", logout);
  wireReplies(el, () => profile(el, params, session));
}

export function comingSoon(title, stage) {
  return (el) => render(el, html`
    <div class="page-head"><h1>${title}</h1></div>
    <div class="empty coming-soon"><span class="ico">${icon("sprout")}</span>
      <h3>Coming in ${stage}</h3><p>This screen is being built next.</p></div>`);
}
