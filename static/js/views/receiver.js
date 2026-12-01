// Receiver screens: Browse, Listing detail (and claiming), Favourites, My claims.

import { api } from "../api.js";
import {
  ago, badge, busy, categoryChip, CATEGORIES, drawingFor, html, photoFor, pickupWindow, raw, render,
  stars, timeLeft, toast,
} from "../ui.js";
import { icon } from "../icons.js";

const PAGE_SIZE = 9;

// ------------------------------------------------------------- your location
// Distances are worked out from a point the Receiver picks: a neighbourhood
// centre, or their device's location. It stays in this browser only.
const LOC_KEY = "sharebite.location";
let areasCache = null;

async function areas() {
  if (!areasCache) areasCache = (await api("GET", "/areas")).data;
  return areasCache;
}

function myLocation(all) {
  try {
    const saved = JSON.parse(localStorage.getItem(LOC_KEY));
    if (saved && typeof saved.latitude === "number") return saved;
  } catch { /* fall through */ }
  return all.find((a) => a.name === "Oakland") || all[0];
}

function setLocation(loc) {
  localStorage.setItem(LOC_KEY, JSON.stringify(loc));
}

function useDeviceLocation() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) return reject(new Error("Your browser can't share your location."));
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ name: "My location", latitude: p.coords.latitude, longitude: p.coords.longitude }),
      () => reject(new Error("Location permission was not given, so we'll keep using a neighbourhood.")),
      { timeout: 8000 });
  });
}

function locationPicker(all, current) {
  return html`<label class="where"><span>${icon("map-pin")} Near</span>
    <select id="where" aria-label="Your location, for distances">
      ${all.map((a) => html`<option value="${a.name}" ${a.name === current.name ? raw("selected") : ""}>${a.name}</option>`)}
      <option value="__device" ${current.name === "My location" ? raw("selected") : ""}>My current location</option>
    </select></label>`;
}

function wireLocationPicker(el, all, onChange) {
  el.querySelector("#where").addEventListener("change", async (ev) => {
    const v = ev.target.value;
    if (v !== "__device") {
      setLocation(all.find((a) => a.name === v));
      return onChange();
    }
    try {
      const loc = await useDeviceLocation();
      setLocation(loc);
      const pgh = all.find((a) => a.name === "Downtown");
      if (Math.abs(loc.latitude - pgh.latitude) > 0.4 || Math.abs(loc.longitude - pgh.longitude) > 0.5) {
        toast("You're a long way from Pittsburgh, where the demo listings are, so distances will be large.");
      }
    } catch (e) {
      toast(e.message, "error");
      ev.target.value = myLocation(all).name;
    }
    onChange();
  });
}

async function fillDistances(root, loc) {
  const spots = [...root.querySelectorAll("[data-distance]")];
  await Promise.all(spots.map(async (s) => {
    try {
      const d = await api("GET", `/listings/${s.dataset.distance}/distance?latitude=${loc.latitude}&longitude=${loc.longitude}`);
      s.textContent = d.distanceKm === 0 ? "under 0.5 km away" : `${d.distanceKm} km away`;
    } catch { s.textContent = ""; }
  }));
}

// ---------------------------------------------------------------- favourites
async function favouriteMap(session) {
  const favs = (await api("GET", `/receivers/${session.userId}/favourites?pageSize=100`)).data;
  return new Map(favs.map((f) => [f.listingId, f.id]));
}

function favButton(listingId, favs) {
  const on = favs.has(listingId);
  return html`<button type="button" class="fav-btn" data-fav="${listingId}" aria-pressed="${on}"
    aria-label="${on ? "Remove from favourites" : "Save to favourites"}">${icon("heart")}</button>`;
}

function wireFavButtons(root, favs, session, onRemoved) {
  root.querySelectorAll("[data-fav]").forEach((b) => b.addEventListener("click", async (ev) => {
    ev.preventDefault();
    const id = Number(b.dataset.fav);
    b.disabled = true;
    try {
      if (favs.has(id)) {
        await api("DELETE", `/favourites/${favs.get(id)}`);
        favs.delete(id);
        toast("Removed from favourites");
        if (onRemoved) return onRemoved(id);
      } else {
        const f = await api("POST", `/receivers/${session.userId}/favourites`, { listingId: id });
        favs.set(id, f.id);
        toast("Saved to favourites");
      }
      const on = favs.has(id);
      b.setAttribute("aria-pressed", on);
      b.setAttribute("aria-label", on ? "Remove from favourites" : "Save to favourites");
    } catch (e) {
      toast(e.message, "error");
    } finally {
      b.disabled = false;
    }
  }));
}

// ---------------------------------------------------------------- card
function expiresLabel(iso) {
  const left = timeLeft(iso);
  const soon = new Date(iso) - new Date() < 6 * 3600 * 1000;
  return html`<span class="expires ${soon ? "soon" : ""}">${icon("hourglass")} Expires ${left}</span>`;
}

function listingCard(l, favs) {
  return html`<article class="listing-card">
    ${favButton(l.id, favs)}
    <img class="photo" src="${photoFor(l)}" data-fallback="${drawingFor(l)}" alt="" loading="lazy">
    <div class="body">
      <h3><a class="stretch" href="#/listing/${l.id}">${l.title}</a></h3>
      <div class="row">${categoryChip(l.foodCategory)} <span class="small muted">Qty ${l.quantity}</span></div>
      <div class="meta"><span>${icon("map-pin")} <b>${l.approximateArea}</b></span><span data-distance="${l.id}"></span></div>
      <div class="meta"><span>${icon("clock")} ${pickupWindow(l.pickupWindow)}</span></div>
      ${expiresLabel(l.expirationDate)}
    </div></article>`;
}

// ------------------------------------------------------------------ browse
// Filters are remembered while the app is open, so coming back from a listing
// keeps your place.
const browseState = { search: "", foodCategory: "", approximateArea: "", pickup: "", sortBy: "expirationDate", page: 1 };

function activeFilters() {
  return ["foodCategory", "approximateArea", "pickup"].filter((k) => browseState[k]).length +
    (browseState.sortBy !== "expirationDate" ? 1 : 0);
}

function pickupTimeFor(choice) {
  const d = new Date();
  if (choice === "now") return d;
  if (choice === "tonight") { d.setHours(18, 0, 0, 0); return d < new Date() ? new Date() : d; }
  if (choice === "tomorrow-am") { d.setDate(d.getDate() + 1); d.setHours(10, 0, 0, 0); return d; }
  if (choice === "tomorrow-pm") { d.setDate(d.getDate() + 1); d.setHours(18, 0, 0, 0); return d; }
  return null;
}

function isoNoMs(d) {
  return d.toISOString().replace(/\.\d{3}Z$/, "Z");
}

export async function browse(el, _params, session) {
  const [all, favs] = await Promise.all([areas(), favouriteMap(session)]);
  const st = browseState;
  const opt = (value, label, current) =>
    html`<option value="${value}" ${value === current ? raw("selected") : ""}>${label}</option>`;

  render(el, html`
    <div class="page-head"><h1>Free food near you</h1></div>
    <div class="toolbar">
      <form class="search" id="search-form" role="search">
        <span class="search-ico" aria-hidden="true">${icon("search")}</span>
        <label class="visually-hidden" for="search">Search listings</label>
        <input id="search" type="search" placeholder="Search bread, tomatoes, soup…" value="${st.search}">
      </form>
      <div class="toolbar-row">
        ${locationPicker(all, myLocation(all))}
        <button type="button" class="btn btn-secondary filter-toggle" id="filter-toggle"
          aria-expanded="false" aria-controls="filters">${icon("sliders-horizontal")} Filters ${activeFilters() ? html`<span class="count">${activeFilters()}</span>` : ""}</button>
      </div>
    </div>
    <div class="filters" id="filters">
      <label><span>Food type</span><select data-filter="foodCategory">
        ${opt("", "All food", st.foodCategory)}
        ${Object.keys(CATEGORIES).map((c) => opt(c, c, st.foodCategory))}
      </select></label>
      <label><span>Area</span><select data-filter="approximateArea">
        ${opt("", "All areas", st.approximateArea)}
        ${all.map((a) => opt(a.name, a.name, st.approximateArea))}
      </select></label>
      <label><span>Pickup time</span><select data-filter="pickup">
        ${opt("", "Any time", st.pickup)}
        ${opt("now", "Right now", st.pickup)}
        ${opt("tonight", "This evening (6 pm)", st.pickup)}
        ${opt("tomorrow-am", "Tomorrow morning (10 am)", st.pickup)}
        ${opt("tomorrow-pm", "Tomorrow evening (6 pm)", st.pickup)}
      </select></label>
      <label><span>Sort by</span><select data-filter="sortBy">
        ${opt("expirationDate", "Expiring soonest", st.sortBy)}
        ${opt("createdDate", "Newest first", st.sortBy)}
      </select></label>
    </div>
    <div id="results" aria-live="polite"></div>`);

  const results = el.querySelector("#results");

  async function load() {
    render(results, html`<p class="loading">Finding food…</p>`);
    const q = new URLSearchParams({ page: st.page, pageSize: PAGE_SIZE, sortBy: st.sortBy });
    for (const k of ["search", "foodCategory", "approximateArea"]) if (st[k]) q.set(k, st[k]);
    const t = pickupTimeFor(st.pickup);
    if (t) q.set("pickupTime", isoNoMs(t));
    let out;
    try {
      out = await api("GET", "/listings?" + q);
    } catch (e) {
      return render(results, html`<div class="empty"><span class="ico">${icon("frown")}</span><h3>Couldn't load listings</h3><p>${e.message}</p></div>`);
    }
    const pages = Math.max(1, Math.ceil(out.count / PAGE_SIZE));
    if (!out.data.length) {
      render(results, html`<div class="empty"><span class="ico">${icon("leaf")}</span>
        <h3>No listings match right now</h3>
        <p>Try another food type, area or pickup time, or check back soon: neighbours post new food every day.</p>
        <button class="btn btn-secondary" id="clear-filters">Clear filters</button></div>`);
      results.querySelector("#clear-filters").addEventListener("click", () => {
        Object.assign(st, { search: "", foodCategory: "", approximateArea: "", pickup: "", page: 1 });
        browse(el, _params, session);
      });
      return;
    }
    render(results, html`
      <p class="result-count">${out.count} ${out.count === 1 ? "listing" : "listings"} available</p>
      <div class="listing-grid">${out.data.map((l) => listingCard(l, favs))}</div>
      ${pages > 1 ? html`<nav class="pager" aria-label="Pages">
        <button class="btn btn-secondary btn-sm" data-page="${st.page - 1}" ${st.page <= 1 ? raw("disabled") : ""}>${icon("arrow-left")} Previous</button>
        <span>Page ${st.page} of ${pages}</span>
        <button class="btn btn-secondary btn-sm" data-page="${st.page + 1}" ${st.page >= pages ? raw("disabled") : ""}>Next ${icon("arrow-right")}</button>
      </nav>` : ""}`);
    wireFavButtons(results, favs, session);
    results.querySelectorAll("[data-page]").forEach((b) => b.addEventListener("click", () => {
      st.page = Number(b.dataset.page);
      load();
      el.scrollIntoView({ behavior: "smooth" });
    }));
    fillDistances(results, myLocation(all));
  }

  const toggle = el.querySelector("#filter-toggle");
  const panel = el.querySelector("#filters");
  if (activeFilters()) { panel.classList.add("open"); toggle.setAttribute("aria-expanded", "true"); }
  toggle.addEventListener("click", () => {
    const open = panel.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });
  el.querySelectorAll("[data-filter]").forEach((s) => s.addEventListener("change", () => {
    st[s.dataset.filter] = s.value;
    st.page = 1;
    const n = activeFilters();
    render(toggle, html`${icon("sliders-horizontal")} Filters ${n ? html`<span class="count">${n}</span>` : ""}`);
    load();
  }));
  const search = el.querySelector("#search");
  let timer;
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => { st.search = search.value.trim(); st.page = 1; load(); }, 350);
  });
  el.querySelector("#search-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    clearTimeout(timer);
    st.search = search.value.trim(); st.page = 1; load();
  });
  wireLocationPicker(el, all, () => fillDistances(results, myLocation(all)));
  await load();
}

// ------------------------------------------------------------------ detail
function initials(name) {
  return name.split(/\s+/).map((p) => p[0]).join("").slice(0, 2).toUpperCase();
}

function fact(ico, label, value, hint) {
  return html`<div class="fact"><span class="ico" aria-hidden="true">${ico}</span><div>
    <span class="lbl">${label}</span><span class="val">${value}</span>
    ${hint ? html`<span class="private-hint">${hint}</span>` : ""}</div></div>`;
}

function mapsLink(a) {
  const q = encodeURIComponent(`${a.street}, ${a.city}, ${a.state} ${a.zip}`);
  return `https://www.google.com/maps/search/?api=1&query=${q}`;
}

export async function detail(el, { id }, session) {
  let l;
  try {
    l = await api("GET", `/listings/${id}`);
  } catch (e) {
    if (e.status !== 403 && e.status !== 404) throw e;
    return render(el, html`<a class="back" href="#/browse">${icon("arrow-left")} Back to browse</a>
      <div class="empty"><span class="ico">${icon("utensils")}</span><h3>This food has found a home</h3>
      <p>Someone else claimed it, or it expired. There's plenty more nearby.</p>
      <a class="btn btn-primary" href="#/browse">Browse listings</a></div>`);
  }
  const [all, favs] = await Promise.all([areas(), favouriteMap(session)]);
  const mine = !!l.claim;
  const summary = await api("GET", `/rating-summaries?ratedPartyId=${l.giverId}&ratedPartyRole=Giver`);

  const giverRating = summary.totalRatings
    ? html`${stars(summary.averageStars)} <b>${summary.averageStars.toFixed(1)}</b> <span class="muted">(${summary.totalRatings} ${summary.totalRatings === 1 ? "rating" : "ratings"})</span>`
    : html`<span class="muted">No ratings yet</span>`;

  const before = html`
    <div class="card facts">
      ${fact(icon("map-pin"), "Area", html`${l.approximateArea} · <span data-distance="${l.id}"></span>`,
        html`${icon("lock")} The exact address is shown only to the person who claims.`)}
      ${fact(icon("clock"), "Pickup window", pickupWindow(l.pickupWindow))}
      ${fact(icon("hourglass"), "Expires", `${timeLeft(l.expirationDate)}`)}
      ${fact(icon("star"), "Giver's rating", giverRating)}
    </div>
    <div class="card claim-box">
      <div id="claim-error"></div>
      <button class="btn btn-claim btn-block" id="claim-btn">Claim this listing</button>
      <p class="small muted center" style="margin:0">Claiming reserves it for you alone. You'll then see the
        address and the Giver's contact details. You can cancel later if plans change.</p>
    </div>`;

  const after = mine && html`
    <div class="card reveal stack">
      <h2>${icon("party-popper")} It's yours</h2>
      <div class="row">${badge(l.claim.status)}<span class="small muted">Arrange pickup with the Giver.</span></div>
      <div class="facts" style="padding:0">
        ${fact(icon("house"), "Pickup address", html`${l.contactInfo.address.street}<br>${l.contactInfo.address.city},
          ${l.contactInfo.address.state} ${l.contactInfo.address.zip}
          <br><a href="${mapsLink(l.contactInfo.address)}" target="_blank" rel="noopener">Open in Maps ${icon("external-link")}</a>`)}
        ${fact(icon("clock"), "Pickup window", pickupWindow(l.pickupWindow))}
      </div>
      <div class="giver-line">
        <span class="avatar" aria-hidden="true">${initials(l.contactInfo.giverName)}</span>
        <div><b>${l.contactInfo.giverName}</b><br>${giverRating}<br>
          <a href="tel:${l.contactInfo.giverPhone}">${icon("phone")} ${l.contactInfo.giverPhone}</a></div>
      </div>
      <a class="btn btn-primary btn-block" href="#/claim/${l.claim.id}">${icon("message-circle")} Message ${l.contactInfo.giverName.split(" ")[0]} and manage pickup</a>
    </div>`;

  render(el, html`
    <a class="back" href="#/browse">${icon("arrow-left")} Back to browse</a>
    <div class="detail">
      <div class="stack">
        <div class="detail-photo">
          <img src="${photoFor(l)}" data-fallback="${drawingFor(l)}" alt="Photo of ${l.title}">
          ${mine ? "" : favButton(l.id, favs)}
        </div>
      </div>
      <div class="stack">
        <div>
          <h1>${l.title}</h1>
          <div class="row">${categoryChip(l.foodCategory)} <span class="chip">Quantity: ${l.quantity}</span></div>
        </div>
        <p>${l.description}</p>
        ${mine ? after : before}
      </div>
    </div>`);

  wireFavButtons(el, favs, session);
  if (!mine) fillDistances(el, myLocation(all));
  const btn = el.querySelector("#claim-btn");
  if (btn) btn.addEventListener("click", () => busy(btn, "Claiming…", async () => {
    try {
      await api("POST", `/listings/${id}/claims`);
      toast("Claimed! It's reserved just for you.");
      await detail(el, { id }, session);
    } catch (e) {
      const msg = e.status === 409 ? "Sorry, someone else just claimed this one, or it expired." : e.message;
      render(el.querySelector("#claim-error"), html`<div class="inline-error">${msg}
        ${e.status === 409 ? html` <a href="#/browse">Find other food ${icon("arrow-right")}</a>` : ""}</div>`);
      if (e.status === 409) setTimeout(() => { btn.disabled = true; }, 0);
    }
  }));
}

// -------------------------------------------------------------- favourites
export async function favourites(el, _params, session) {
  const favs = await favouriteMap(session);
  const list = (await api("GET", `/receivers/${session.userId}/favourites?pageSize=100`)).data;
  const all = await areas();
  render(el, html`
    <div class="page-head"><h1>Favourites</h1>
      <p>Saved listings, soonest to expire first. They disappear once claimed or expired.</p></div>
    ${list.length ? html`<div class="listing-grid" id="fav-grid">${list.map((f) => listingCard(f.listing, favs))}</div>`
      : html`<div class="empty"><span class="ico">${icon("heart")}</span><h3>No favourites yet</h3>
        <p>Tap the heart on any listing to save it for later.</p>
        <a class="btn btn-primary" href="#/browse">Browse listings</a></div>`}`);
  wireFavButtons(el, favs, session, () => favourites(el, _params, session));
  fillDistances(el, myLocation(all));
}

// --------------------------------------------------------------- my claims
const claimsState = { tab: "active" };

export async function claims(el, _params, session) {
  const data = (await api("GET", "/claims?pageSize=100")).data;
  const active = data.filter((c) => c.status === "pending" || c.status === "disputed");
  const past = data.filter((c) => c.status === "completed" || c.status === "cancelled");
  const shown = claimsState.tab === "active" ? active : past;

  const row = (c) => {
    const body = html`<img class="thumb" src="${photoFor(c.listing)}" data-fallback="${drawingFor(c.listing)}" alt="">
      <div class="grow"><h3>${c.listing.title}</h3>
        <div class="row" style="gap:6px">${badge(c.status)}
          ${c.status === "completed" && !c.ratedByMe ? html`<span class="nudge">${icon("star")} Rate ${c.giverName.split(" ")[0]}</span>` : ""}</div>
        <span class="small muted">from ${c.giverName} · claimed ${ago(c.claimDate)}</span>
        ${c.status === "pending" ? html`<span class="small">${icon("clock")} ${pickupWindow(c.listing.pickupWindow)}</span>` : ""}
      </div>`;
    return c.status === "cancelled"
      ? html`<div class="row-item">${body}</div>`
      : html`<a class="row-item" href="#/claim/${c.id}">${body}</a>`;
  };

  render(el, html`
    <div class="page-head"><h1>My claims</h1></div>
    <div class="tabs" role="tablist">
      <button role="tab" data-tab="active" aria-selected="${claimsState.tab === "active"}">Active (${active.length})</button>
      <button role="tab" data-tab="past" aria-selected="${claimsState.tab === "past"}">Past (${past.length})</button>
    </div>
    ${shown.length ? html`<div class="rows">${shown.map(row)}</div>`
      : html`<div class="empty"><span class="ico">${icon(claimsState.tab === "active" ? "shopping-basket" : "scroll-text")}</span>
        <h3>${claimsState.tab === "active" ? "No active claims" : "Nothing here yet"}</h3>
        <p>${claimsState.tab === "active" ? "Claim a listing and it will show up here until pickup." : "Finished and cancelled claims will show here."}</p>
        ${claimsState.tab === "active" ? html`<a class="btn btn-primary" href="#/browse">Find food</a>` : ""}</div>`}`);

  el.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
    claimsState.tab = b.dataset.tab;
    claims(el, _params, session);
  }));
}
