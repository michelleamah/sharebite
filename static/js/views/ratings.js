// Ratings pieces shared by the claim page and the profile:
// a rating summary (average and count per star), one rating with its reply,
// and the reply form (the rated person can post one reply, then edit or delete it).

import { api } from "../api.js";
import { ago, busy, html, raw, render, stars, toast } from "../ui.js";
import { icon } from "../icons.js";

export async function summary(role, id) {
  return api("GET", `/rating-summaries?ratedPartyId=${id}&ratedPartyRole=${role}`);
}

export function summaryInline(s) {
  return s.totalRatings
    ? html`${stars(s.averageStars)} <b>${s.averageStars.toFixed(1)}</b> <span class="muted small">(${s.totalRatings} ${s.totalRatings === 1 ? "rating" : "ratings"})</span>`
    : html`<span class="muted small">No ratings yet</span>`;
}

export function summaryCard(s) {
  const max = Math.max(1, ...Object.values(s.countByStars));
  return html`<div class="summary">
    <div class="big"><b>${s.averageStars ? s.averageStars.toFixed(1) : "–"}</b>${stars(s.averageStars)}
      <div class="small muted">${s.totalRatings} ${s.totalRatings === 1 ? "rating" : "ratings"}</div></div>
    <div class="bars">${[5, 4, 3, 2, 1].map((n) => html`<div class="bar">
      <span>${n} ${icon("star", "on")}</span><span class="track"><span class="fill" style="width:${Math.round(100 * s.countByStars[n] / max)}%"></span></span>
      <span>${s.countByStars[n]}</span></div>`)}</div>
  </div>`;
}

export async function replyFor(ratingId) {
  return (await api("GET", `/ratings/${ratingId}/responses`)).data[0] || null;
}

// One rating. If `canReply` (the signed-in person was rated), shows the reply form
// or their reply with Edit / Delete. Wire it up with wireReplies().
export function ratingItem(r, reply, canReply, label) {
  return html`<div class="rating-item" data-rating="${r.id}">
    <div class="spread"><div>${stars(r.stars)} <b>${label || r.rater.name}</b></div>
      <span class="small muted">${ago(r.date)}</span></div>
    ${r.comment ? html`<p class="quote">“${r.comment}”</p>` : ""}
    ${reply ? html`<div class="reply" data-reply="${reply.id}"><b>${canReply ? "Your reply" : `${r.ratedParty.name} replied`}:</b>
        <span class="reply-text">${reply.responseText}</span>
        ${canReply ? html`<div class="actions" style="margin-top:6px">
          <button class="btn btn-ghost btn-sm" data-edit-reply>Edit</button>
          <button class="btn btn-ghost btn-sm" data-delete-reply>Delete</button></div>` : ""}</div>`
      : canReply ? html`<form class="composer" data-reply-form>
          <label class="visually-hidden" for="reply-${r.id}">Reply to this rating</label>
          <input id="reply-${r.id}" name="text" maxlength="300" placeholder="Write a short reply (once per rating)…">
          <button class="btn btn-secondary btn-sm" type="submit">Reply</button></form>` : ""}
  </div>`;
}

export function wireReplies(root, onChange) {
  root.querySelectorAll("[data-reply-form]").forEach((form) => form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = form.text.value.trim();
    if (!text) return toast("Write something first.", "error");
    const id = form.closest("[data-rating]").dataset.rating;
    await busy(form.querySelector("button"), "Posting…", async () => {
      try {
        await api("POST", `/ratings/${id}/responses`, { responseText: text });
        toast("Reply posted");
        onChange();
      } catch (e) { toast(e.message, "error"); }
    });
  }));
  root.querySelectorAll("[data-edit-reply]").forEach((b) => b.addEventListener("click", () => {
    const box = b.closest("[data-reply]");
    const current = box.querySelector(".reply-text").textContent;
    render(box, html`<form class="composer" data-edit-form>
      <label class="visually-hidden" for="edit-${box.dataset.reply}">Edit your reply</label>
      <input id="edit-${box.dataset.reply}" name="text" maxlength="300" value="${current}">
      <button class="btn btn-secondary btn-sm" type="submit">Save</button></form>`);
    const form = box.querySelector("form");
    form.text.focus();
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api("PATCH", `/responses/${box.dataset.reply}`, { responseText: form.text.value.trim() });
        toast("Reply updated");
        onChange();
      } catch (e) { toast(e.message, "error"); }
    });
  }));
  root.querySelectorAll("[data-delete-reply]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Delete your reply?")) return;
    try {
      await api("DELETE", `/responses/${b.closest("[data-reply]").dataset.reply}`);
      toast("Reply deleted");
      onChange();
    } catch (e) { toast(e.message, "error"); }
  }));
}

export function starPicker(name = "stars") {
  return html`<fieldset class="star-pick"><legend class="visually-hidden">Stars</legend>
    ${[5, 4, 3, 2, 1].map((n) => html`<input type="radio" name="${name}" id="${name}-${n}" value="${n}">
      <label for="${name}-${n}" title="${n} star${n > 1 ? "s" : ""}">${icon("star")}<span class="visually-hidden">${n} star${n > 1 ? raw("s") : ""}</span></label>`)}
  </fieldset>`;
}
