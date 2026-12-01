// The claim page, shared by the Giver and the Receiver on a claim:
// pickup details, progress, messages, confirm / cancel, rating and reports.

import { api } from "../api.js";
import { ago, badge, busy, drawingFor, html, photoFor, pickupWindow, render, stars, toast, when } from "../ui.js";
import { icon } from "../icons.js";
import { ratingItem, replyFor, starPicker, summary, summaryInline, wireReplies } from "./ratings.js";

const REPORT_TYPES = [
  ["No-Show", "No-show: they didn't turn up"],
  ["Dispute", "Dispute: something wasn't as described"],
  ["Other", "Something else"],
];

function first(name) {
  return name.replace(" (demo)", "").split(" ")[0];
}

async function safe(promise, fallback = null) {
  try { return await promise; } catch { return fallback; }
}

export async function claimPage(el, { id }, session) {
  const cl = await api("GET", `/claims/${id}`);
  const isGiver = session.role === "Giver";
  const other = isGiver
    ? { role: "Receiver", id: cl.receiverId, name: cl.receiverName }
    : { role: "Giver", id: cl.giverId, name: cl.giverName };
  const open = cl.status === "pending" || cl.status === "disputed";
  const iConfirmed = isGiver ? cl.giverConfirmed : cl.receiverConfirmed;
  const theyConfirmed = isGiver ? cl.receiverConfirmed : cl.giverConfirmed;

  // Everything else the page shows, loaded together. Some may be unavailable
  // (for example the listing after a cancelled claim), so each has a fallback.
  const [listing, messages, otherSummary, received, reports] = await Promise.all([
    safe(api("GET", `/listings/${cl.listingId}`)),
    api("GET", `/messages?claimId=${id}&pageSize=100`),
    summary(other.role, other.id),
    api("GET", `/ratings?claimId=${id}`),
    safe(api("GET", `/listings/${cl.listingId}/reports`), { data: [] }),
  ]);
  let location = null;
  if (isGiver && listing) location = await safe(api("GET", `/pickuplocations/${listing.pickupLocationId}`));
  const ratingOfMe = received.data[0] || null;
  const replyToMe = ratingOfMe ? await replyFor(ratingOfMe.id) : null;

  // ---------------------------------------------------------- pickup details
  let pickup = "";
  if (!isGiver && listing && listing.contactInfo) {
    const a = listing.contactInfo.address;
    pickup = html`<div class="fact"><span class="ico">${icon("house")}</span><div><span class="lbl">Pickup address</span>
        <span class="val">${a.street}, ${a.city}, ${a.state} ${a.zip}</span>
        <a class="small" target="_blank" rel="noopener" href="https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${a.street}, ${a.city}, ${a.state} ${a.zip}`)}">Open in Maps ${icon("external-link")}</a></div></div>
      <div class="fact"><span class="ico">${icon("phone")}</span><div><span class="lbl">${first(other.name)}'s phone</span>
        <a class="val" href="tel:${listing.contactInfo.giverPhone}">${listing.contactInfo.giverPhone}</a></div></div>`;
  } else if (isGiver && location) {
    pickup = html`<div class="fact"><span class="ico">${icon("map-pin")}</span><div><span class="lbl">Pickup at</span>
      <span class="val">${location.label} · ${location.address.street}</span></div></div>`;
  }
  const windowFact = html`<div class="fact"><span class="ico">${icon("clock")}</span><div><span class="lbl">Pickup window</span>
    <span class="val">${pickupWindow(cl.listing.pickupWindow)}</span></div></div>`;

  // -------------------------------------------------------------- progress
  const step = (done, label, num, bad = false) =>
    html`<li class="${done ? "done" : ""} ${bad ? "bad" : ""}"><span class="dot">${done ? icon("check") : num}</span>${label}</li>`;
  const progress = cl.status === "cancelled"
    ? html`<p class="inline-error" style="margin:0">This claim was cancelled, so the food went back up for others.</p>`
    : html`<ol class="progress" aria-label="Progress">
        ${step(true, "Claimed", "1")}
        ${step(iConfirmed, "You confirmed", "2")}
        ${step(theyConfirmed, `${first(other.name)} confirmed`, "3")}
        ${step(cl.status === "completed", "Completed", "4")}
      </ol>
      ${cl.status === "disputed" ? html`<p class="small" style="color:var(--tomato-deep);margin:8px 0 0">${icon("triangle-alert")} A report was filed on this claim. You can still confirm the pickup.</p>` : ""}`;

  const actions = open ? html`<div class="stack">
      ${iConfirmed
        ? html`<p class="small muted" style="margin:0">${icon("circle-check")} You've confirmed. Waiting for ${first(other.name)} to confirm too.</p>`
        : html`<button class="btn btn-primary btn-block" id="confirm-btn">${icon("circle-check")} ${isGiver ? `${first(other.name)} picked it up` : "I picked it up"}</button>`}
      ${!isGiver && cl.status === "pending" ? html`<button class="btn btn-danger btn-block" id="cancel-btn">Cancel my claim</button>` : ""}
    </div>` : "";

  // -------------------------------------------------------------- messages
  const bubbles = (list) => list.length
    ? list.map((m) => {
      const mine = m.senderRole === session.role && m.senderId === session.userId;
      return html`<div class="bubble ${mine ? "mine" : "theirs"}"><p>${m.content}</p>
        <span class="when">${mine ? "You" : first(other.name)} · ${when(m.sentAt)}
          ${mine ? html`<button class="del" data-del-msg="${m.id}" aria-label="Delete this message">delete</button>` : ""}</span></div>`;
    })
    : html`<p class="muted small center" style="margin:16px 0">No messages yet. Say hi and agree on a pickup time.</p>`;

  const messageCard = html`<div class="card">
    <h2>${icon("message-circle")} Messages with ${first(other.name)}</h2>
    <div class="thread" id="thread" aria-live="polite">${bubbles(messages.data)}</div>
    ${cl.status === "cancelled"
      ? html`<p class="small muted" style="margin:8px 0 0">Messages are closed because the claim was cancelled.</p>`
      : html`<form class="composer" id="composer">
          <label class="visually-hidden" for="msg">Message</label>
          <input id="msg" name="content" maxlength="1000" autocomplete="off" placeholder="Write a message…">
          <button class="btn btn-primary" type="submit">Send</button></form>`}
  </div>`;

  // ---------------------------------------------------------------- ratings
  let ratingCard = "";
  if (cl.status === "completed") {
    ratingCard = html`<div class="card stack">
      <h2>${icon("star")} Ratings</h2>
      ${cl.myRating
        ? html`<div><span class="lbl small muted">You rated ${first(other.name)}</span><br>${stars(cl.myRating.stars)}
            ${cl.myRating.comment ? html`<p class="quote">“${cl.myRating.comment}”</p>` : ""}</div>`
        : html`<form id="rate-form">
            <p style="margin:0 0 6px"><b>How was it with ${first(other.name)}?</b> Ratings are final and help neighbours trust each other.</p>
            ${starPicker()}
            <label class="field"><span>Comment (optional)</span>
              <textarea name="comment" maxlength="300" placeholder="Friendly, on time, food as described…"></textarea></label>
            <button class="btn btn-primary" type="submit">Submit rating</button></form>`}
      ${ratingOfMe ? html`<div><span class="lbl small muted">${first(other.name)} rated you</span>
          ${ratingItem(ratingOfMe, replyToMe, true, first(other.name))}</div>`
        : html`<p class="small muted" style="margin:0">${first(other.name)} hasn't rated you yet.</p>`}
    </div>`;
  }

  // ---------------------------------------------------------------- reports
  const reportList = reports.data.length ? html`<div class="stack" style="margin-bottom:12px">
      ${reports.data.map((r) => html`<div class="row small"><span class="badge badge-disputed">${r.type}</span>
        <span>${r.filedBy.role === session.role ? "You" : first(other.name)} reported ${ago(r.filedDate)}:</span>
        <span class="muted">“${r.description}”</span> <span class="badge">${r.status}</span></div>`)}</div>` : "";
  const reportCard = cl.status === "cancelled" ? "" : html`<div class="card">
    ${reportList}
    <details class="report"><summary>${icon("flag")} Report a problem</summary>
      <form id="report-form">
        <p class="small muted">Support staff review every report. Filing one marks a pending claim as disputed.</p>
        <label class="field"><span>What happened?</span><select name="type">
          ${REPORT_TYPES.map(([v, label]) => html`<option value="${v}">${label}</option>`)}</select></label>
        <label class="field"><span>Details</span>
          <textarea name="description" required maxlength="500" placeholder="Tell us briefly what went wrong."></textarea></label>
        <button class="btn btn-danger" type="submit">Send report</button>
      </form></details></div>`;

  // ------------------------------------------------------------------ page
  render(el, html`
    <a class="back" href="${isGiver ? "#/dashboard" : "#/claims"}">${icon("arrow-left")} ${isGiver ? "Dashboard" : "My claims"}</a>
    <div class="card claim-head" style="margin-bottom:16px">
      <img src="${photoFor(cl.listing)}" data-fallback="${drawingFor(cl.listing)}" alt="">
      <div style="min-width:0">
        <h1>${cl.listing.title}</h1>
        <div class="row" style="gap:8px">${badge(cl.status)}
          <span class="small">with <b>${other.name}</b> ${summaryInline(otherSummary)}</span></div>
      </div>
    </div>
    <div class="claim-grid">
      <div class="stack">
        <div class="card stack">${progress}${actions}</div>
        ${ratingCard}
        <div class="card facts">${pickup}${windowFact}
          ${listing && !isGiver ? html`<div class="fact"><span class="ico">${icon("utensils")}</span><div>
            <a href="#/listing/${cl.listingId}">View the listing</a></div></div>` : ""}
          ${isGiver ? html`<div class="fact"><span class="ico">${icon("utensils")}</span><div>
            <a href="#/mine/${cl.listingId}">View your listing</a></div></div>` : ""}</div>
      </div>
      <div class="stack">${messageCard}${reportCard}</div>
    </div>`);

  const reload = () => claimPage(el, { id }, session);

  // -------------------------------------------------------------- wiring
  const thread = el.querySelector("#thread");
  thread.scrollTop = thread.scrollHeight;

  const wireDeletes = () => thread.querySelectorAll("[data-del-msg]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Delete this message? It will be hidden from the conversation.")) return;
    try {
      await api("DELETE", `/messages/${b.dataset.delMsg}`);
      refreshThread();
    } catch (e) { toast(e.message, "error"); }
  }));
  wireDeletes();

  async function refreshThread() {
    const list = (await api("GET", `/messages?claimId=${id}&pageSize=100`)).data;
    const atBottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 40;
    render(thread, bubbles(list));
    wireDeletes();
    if (atBottom) thread.scrollTop = thread.scrollHeight;
  }

  // Check for new messages every 10 seconds while this page is open.
  const timer = setInterval(() => {
    if (!el.isConnected) return clearInterval(timer);
    refreshThread().catch(() => clearInterval(timer));
  }, 10000);

  const composer = el.querySelector("#composer");
  if (composer) composer.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const content = composer.content.value.trim();
    if (!content) return;
    await busy(composer.querySelector("button"), "Sending…", async () => {
      try {
        await api("POST", "/messages", { claimId: Number(id), content });
        composer.content.value = "";
        await refreshThread();
        thread.scrollTop = thread.scrollHeight;
      } catch (e) { toast(e.message, "error"); }
    });
    composer.content.focus();
  });

  const confirmBtn = el.querySelector("#confirm-btn");
  if (confirmBtn) confirmBtn.addEventListener("click", () => busy(confirmBtn, "Confirming…", async () => {
    try {
      const out = await api("PATCH", `/claims/${id}`, { [isGiver ? "giverConfirmed" : "receiverConfirmed"]: true });
      toast(out.status === "completed" ? "Pickup complete! Now rate each other." : "Confirmed. Thanks!");
      reload();
    } catch (e) { toast(e.message, "error"); }
  }));

  const cancelBtn = el.querySelector("#cancel-btn");
  if (cancelBtn) cancelBtn.addEventListener("click", async () => {
    if (!confirm("Cancel your claim? The food goes back up for other neighbours.")) return;
    try {
      await api("PATCH", `/claims/${id}`, { status: "cancelled" });
      toast("Claim cancelled. Thanks for letting others have it.");
      reload();
    } catch (e) { toast(e.message, "error"); }
  });

  const rateForm = el.querySelector("#rate-form");
  if (rateForm) rateForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const chosen = rateForm.querySelector("[name=stars]:checked");
    if (!chosen) return toast("Pick 1 to 5 stars first.", "error");
    const body = { claimId: Number(id), stars: Number(chosen.value) };
    if (rateForm.comment.value.trim()) body.comment = rateForm.comment.value.trim();
    await busy(rateForm.querySelector("[type=submit]"), "Sending…", async () => {
      try {
        await api("POST", "/ratings", body);
        toast(`Thanks! ${first(other.name)} will see your rating.`);
        reload();
      } catch (e) { toast(e.message, "error"); }
    });
  });

  const reportForm = el.querySelector("#report-form");
  if (reportForm) reportForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const description = reportForm.description.value.trim();
    if (!description) return toast("Please add a few words about what happened.", "error");
    await busy(reportForm.querySelector("[type=submit]"), "Sending…", async () => {
      try {
        await api("POST", `/listings/${cl.listingId}/reports`, { type: reportForm.type.value, description });
        toast("Report sent. Support staff will review it.");
        reload();
      } catch (e) { toast(e.message, "error"); }
    });
  });

  wireReplies(el, reload);
}
