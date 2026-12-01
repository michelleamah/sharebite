// Small display helpers shared by every screen.

import { icon } from "./icons.js";

// ---------------------------------------------------------------- templates
// html`<p>${name}</p>` builds HTML and escapes every ${value}, so text people
// type (titles, messages) can never inject code. Wrap trusted HTML in raw().
const RAW = Symbol("raw");

export function raw(s) {
  return { [RAW]: String(s) };
}

function escape(v) {
  return String(v).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function piece(v) {
  if (v === null || v === undefined || v === false) return "";
  if (Array.isArray(v)) return v.map(piece).join("");
  if (typeof v === "object" && RAW in v) return v[RAW];
  return escape(v);
}

export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((v, i) => { out += piece(v) + strings[i + 1]; });
  return raw(out);
}

export function render(el, template) {
  el.innerHTML = piece(template);
}

// ------------------------------------------------------------------- toasts
export function toast(message, kind = "info") {
  const box = document.getElementById("toasts");
  const t = document.createElement("div");
  t.className = "toast" + (kind === "error" ? " error" : "");
  t.textContent = message;
  box.appendChild(t);
  setTimeout(() => t.remove(), 3800);
}

// ---------------------------------------------------------------- food data
export const CATEGORIES = {
  "Produce": { icon: "carrot", photo: "tomatoes" },
  "Groceries": { icon: "shopping-bag", photo: "canned" },
  "Home-Cooked": { icon: "soup", photo: "soup" },
  "Baked Goods": { icon: "croissant", photo: "bread" },
  "Other": { icon: "package", photo: "jam" },
};

// The drawing for a kind of food: used when a listing has no photo,
// and as the backup if a photo fails to load.
export function drawingFor(listing) {
  return `/img/food/${(CATEGORIES[listing.foodCategory] || CATEGORIES.Other).photo}.svg`;
}

export function photoFor(listing) {
  return listing.photo || drawingFor(listing);
}

// If any food photo fails to load, swap in its drawing (from data-fallback).
document.addEventListener("error", (ev) => {
  const img = ev.target;
  if (img.tagName !== "IMG" || !img.dataset.fallback || img.src.endsWith(img.dataset.fallback)) return;
  img.src = img.dataset.fallback;
}, true);

export function categoryChip(category) {
  const c = CATEGORIES[category] || CATEGORIES.Other;
  return html`<span class="chip">${icon(c.icon)} ${category}</span>`;
}

const STATUS_LABEL = {
  available: "Available", claimed: "Claimed", completed: "Completed", expired: "Expired",
  deleted: "Deleted", pending: "Pending pickup", disputed: "Disputed", cancelled: "Cancelled",
};

export function badge(status) {
  return html`<span class="badge badge-${status}">${STATUS_LABEL[status] || status}</span>`;
}

export function stars(n) {
  // Whole stars only, so 4.5 shows 4 stars (the number beside it gives the exact average).
  const full = Math.min(5, Math.floor((n || 0) + 0.25));
  const label = n ? `${n.toFixed(1)} out of 5 stars` : "No ratings";
  return html`<span class="stars" role="img" aria-label="${label}">${[1, 2, 3, 4, 5].map((k) => icon("star", k <= full ? "on" : "off"))}</span>`;
}

// -------------------------------------------------------------------- times
const DAY = 24 * 60 * 60 * 1000;

function dayName(d) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const that = new Date(d); that.setHours(0, 0, 0, 0);
  const diff = Math.round((that - today) / DAY);
  if (diff === 0) return "Today";
  if (diff === 1) return "Tomorrow";
  if (diff === -1) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
}

function clock(d) {
  return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }).replace(":00", "");
}

// "Today, 5:30 pm"
export function when(iso) {
  const d = new Date(iso);
  return `${dayName(d)}, ${clock(d)}`;
}

// "Today, 5 – 7 pm" or "Today 9 pm – Tomorrow 1 am"
export function pickupWindow(w) {
  const a = new Date(w.start), b = new Date(w.end);
  if (dayName(a) === dayName(b)) return `${dayName(a)}, ${clock(a)} – ${clock(b)}`;
  return `${dayName(a)} ${clock(a)} – ${dayName(b)} ${clock(b)}`;
}

// "in 3 h", "in 2 days", "expired"
export function timeLeft(iso) {
  const ms = new Date(iso) - new Date();
  if (ms <= 0) return "expired";
  const mins = Math.round(ms / 60000);
  if (mins < 60) return `in ${mins} min`;
  const hours = Math.round(mins / 60);
  if (hours < 36) return `in ${hours} h`;
  return `in ${Math.round(hours / 24)} days`;
}

// "5 min ago", "2 days ago"
export function ago(iso) {
  const mins = Math.round((new Date() - new Date(iso)) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "1 day ago" : `${days} days ago`;
}

// ------------------------------------------------------------------- forms
export function formData(form) {
  return Object.fromEntries(new FormData(form).entries());
}

export function showFormError(form, message) {
  const box = form.querySelector(".form-error");
  if (!box) return toast(message, "error");
  box.textContent = message;
  box.hidden = !message;
  if (message) box.scrollIntoView({ block: "center" });
}

// Disables a button while an async action runs, so it can't be pressed twice.
export async function busy(button, label, action) {
  const before = button.innerHTML;
  button.disabled = true;
  button.textContent = label;
  try {
    return await action();
  } finally {
    button.disabled = false;
    button.innerHTML = before;
  }
}
