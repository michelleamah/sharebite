// Giver screens: Dashboard, Post / edit food, a Giver's own listing, Pickup locations.

import { api } from "../api.js";
import { go } from "../app.js";
import {
  ago, badge, busy, categoryChip, CATEGORIES, formData, drawingFor, html, photoFor, pickupWindow, raw,
  render, showFormError, stars, timeLeft, toast, when,
} from "../ui.js";
import { icon } from "../icons.js";

// ---------------------------------------------------------------- helpers
function pad(n) { return String(n).padStart(2, "0"); }

// A Date as the value a <input type="datetime-local"> expects, in local time.
function toLocalInput(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

// The value of a datetime-local input as an ISO time the API accepts (UTC, no milliseconds).
function fromLocalInput(v) {
  return new Date(v).toISOString().replace(/\.\d{3}Z$/, "Z");
}

// Shrinks a photo in the browser (longest side 1000 px, JPEG) so it can be sent
// inside the listing as a small data URL. No separate file storage is needed.
function resizePhoto(file) {
  return new Promise((resolve, reject) => {
    if (!file.type.startsWith("image/")) return reject(new Error("Please choose an image file."));
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, 1000 / Math.max(img.width, img.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(img.width * scale);
      canvas.height = Math.round(img.height * scale);
      canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(img.src);
      resolve(canvas.toDataURL("image/jpeg", 0.8));
    };
    img.onerror = () => reject(new Error("That photo couldn't be read. Try a JPEG or PNG."));
    img.src = URL.createObjectURL(file);
  });
}

async function myLocations(session) {
  return (await api("GET", `/givers/${session.userId}/pickuplocations?pageSize=100`)).data;
}

function addressLine(a) {
  return `${a.street}, ${a.city}, ${a.state} ${a.zip}`;
}

// --------------------------------------------------------- pickup locations
function locationForm(loc) {
  const a = (loc && loc.address) || { street: "", city: "Pittsburgh", state: "PA", zip: "" };
  return html`<form class="card loc-form" data-id="${loc ? loc.id : ""}" novalidate>
    <h2>${loc ? `Edit “${loc.label}”` : "Add a pickup location"}</h2>
    <div class="form-error" hidden></div>
    <label class="field"><span>Label</span>
      <input name="label" required placeholder="Home, Garden, Work…" value="${loc ? loc.label : ""}"></label>
    <label class="field"><span>Street address</span>
      <input name="street" required autocomplete="street-address" placeholder="5520 Walnut St" value="${a.street}"></label>
    <div class="two">
      <label class="field"><span>City</span><input name="city" required value="${a.city}"></label>
      <label class="field"><span>State</span><input name="state" required value="${a.state}"></label>
    </div>
    <label class="field"><span>Zip code</span>
      <input name="zip" required inputmode="numeric" placeholder="15232" value="${a.zip}">
      <small>Receivers only see the neighbourhood (for example “Shadyside”) until someone claims.
        Pittsburgh zip codes get a neighbourhood name.</small></label>
    <div class="actions">
      <button class="btn btn-primary" type="submit">${loc ? "Save changes" : "Add location"}</button>
      ${loc ? html`<button class="btn btn-ghost" type="button" data-cancel>Cancel</button>` : ""}
    </div></form>`;
}

export async function locations(el, _params, session) {
  const locs = await myLocations(session);
  let editing = null;

  function draw() {
    render(el, html`
      <div class="page-head"><h1>Pickup locations</h1>
        <p>Places you hand food over. Save them once and pick one for each listing.</p></div>
      <div class="stack" style="max-width:640px">
        ${locs.length ? locs.map((l) => editing === l.id ? locationForm(l) : html`
          <div class="card loc-card">
            <span class="ico" aria-hidden="true">${icon("map-pin")}</span>
            <div class="grow">
              <h3>${l.label}</h3>
              <div>${addressLine(l.address)}</div>
              <div class="small muted">Receivers see: <b>${l.approximateArea}</b></div>
              <div class="actions">
                <button class="btn btn-secondary btn-sm" data-edit="${l.id}">Edit</button>
                <button class="btn btn-danger btn-sm" data-delete="${l.id}">Delete</button>
                <a class="btn btn-ghost btn-sm" href="#/post/at/${l.id}">Post food here ${icon("arrow-right")}</a>
              </div>
            </div></div>`)
          : html`<div class="empty"><span class="ico">${icon("map-pin")}</span><h3>Add your first pickup location</h3>
            <p>You need one before you can post food. Only the neighbourhood is shown until someone claims.</p></div>`}
        ${editing === null ? locationForm(null) : ""}
      </div>`);

    el.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => {
      editing = Number(b.dataset.edit); draw();
    }));
    el.querySelectorAll("[data-cancel]").forEach((b) => b.addEventListener("click", () => {
      editing = null; draw();
    }));
    el.querySelectorAll("[data-delete]").forEach((b) => b.addEventListener("click", async () => {
      const loc = locs.find((l) => l.id === Number(b.dataset.delete));
      if (!confirm(`Delete “${loc.label}”? Past listings keep their record.`)) return;
      try {
        await api("DELETE", `/pickuplocations/${loc.id}`);
        locs.splice(locs.indexOf(loc), 1);
        toast("Location deleted");
        draw();
      } catch (e) {
        toast(e.status === 409 ? "A listing that's available or claimed still uses this location." : e.message, "error");
      }
    }));
    el.querySelectorAll(".loc-form").forEach((form) => form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const d = formData(form);
      if (Object.values(d).some((v) => !v.trim())) return showFormError(form, "Please fill in every field.");
      const body = { label: d.label.trim(), address: { street: d.street.trim(), city: d.city.trim(),
        state: d.state.trim(), zip: d.zip.trim(), country: "USA" } };
      await busy(form.querySelector("[type=submit]"), "Saving…", async () => {
        try {
          if (form.dataset.id) {
            const saved = await api("PATCH", `/pickuplocations/${form.dataset.id}`, body);
            locs[locs.findIndex((l) => l.id === saved.id)] = saved;
            toast(`Saved. Receivers will see “${saved.approximateArea}”.`);
          } else {
            const saved = await api("POST", `/givers/${session.userId}/pickuplocations`, body);
            locs.push(saved);
            toast(`Added “${saved.label}”. Receivers will see “${saved.approximateArea}”.`);
          }
          editing = null;
          draw();
        } catch (e) {
          showFormError(form, e.message);
        }
      });
    }));
  }
  draw();
}

// -------------------------------------------------------------- post / edit
// mode "new": a blank form; "edit": change an available listing;
// "copy": a new listing pre-filled from an old one ("Post again").
async function listingForm(el, session, mode, source, preferLocId) {
  const locs = await myLocations(session);
  if (!locs.length) {
    return render(el, html`<div class="page-head"><h1>Post food</h1></div>
      <div class="empty"><span class="ico">${icon("map-pin")}</span><h3>First, add a pickup location</h3>
      <p>Tell us where neighbours will collect food. Only the neighbourhood is shown until someone claims.</p>
      <a class="btn btn-primary" href="#/locations">Add a pickup location</a></div>`);
  }

  // Default times: start at the next half hour, a 3-hour window, expire when it ends.
  const start = new Date(); start.setMinutes(start.getMinutes() < 30 ? 30 : 60, 0, 0);
  const end = new Date(start.getTime() + 3 * 3600e3);
  const editing = mode === "edit";
  const keepTimes = editing && source;
  const v = {
    title: source ? source.title : "", description: source ? source.description : "",
    foodCategory: source ? source.foodCategory : "Produce", quantity: source ? source.quantity : 1,
    pickupLocationId: source ? source.pickupLocationId
      : (locs.find((l) => l.id === preferLocId) || locs[0]).id,
    start: toLocalInput(keepTimes ? new Date(source.pickupWindow.start) : start),
    end: toLocalInput(keepTimes ? new Date(source.pickupWindow.end) : end),
    expires: toLocalInput(keepTimes ? new Date(source.expirationDate) : end),
  };
  let photo = source ? source.photo : "";
  const preview = () => photo || photoFor({ foodCategory: v.foodCategory });

  render(el, html`
    <a class="back" href="${editing ? `#/mine/${source.id}` : "#/dashboard"}">${icon("arrow-left")} Back</a>
    <div class="page-head"><h1>${editing ? "Edit listing" : "Post food"}</h1>
      <p>${editing ? "You can change a listing until someone claims it." : "Share what you have. It takes a minute."}</p></div>
    <form class="card" id="listing-form" style="max-width:640px" novalidate>
      <div class="form-error" hidden></div>
      <div class="form-section">
        <h2>What are you sharing?</h2>
        <label class="field"><span>Title</span>
          <input name="title" required maxlength="80" placeholder="Two loaves of sourdough" value="${v.title}"></label>
        <label class="field"><span>Description</span>
          <textarea name="description" required maxlength="500" placeholder="How much, how fresh, anything to know (allergens, bring a container…)">${v.description}</textarea></label>
        <fieldset class="plain"><legend>Food type</legend><div class="choice-chips">
          ${Object.keys(CATEGORIES).map((c) => html`
            <input type="radio" name="foodCategory" id="cat-${c}" value="${c}" ${c === v.foodCategory ? raw("checked") : ""}>
            <label for="cat-${c}">${icon(CATEGORIES[c].icon)} ${c}</label>`)}
        </div></fieldset>
        <label class="field" style="max-width:160px"><span>Quantity</span>
          <input name="quantity" type="number" min="1" max="999" required value="${v.quantity}"></label>
        <div class="field"><span>Photo</span>
          <div class="photo-pick">
            <img id="photo-preview" src="${preview()}" alt="Photo preview">
            <div><input type="file" id="photo-input" accept="image/*" class="visually-hidden">
              <label for="photo-input" class="btn btn-secondary btn-sm" style="margin-bottom:6px">${icon("camera")} Choose photo</label>
              <small class="muted">Optional. Without one, we'll use a friendly drawing.</small></div>
          </div></div>
      </div>
      <div class="form-section">
        <h2>Where and when?</h2>
        <label class="field"><span>Pickup location</span>
          <select name="pickupLocationId">${locs.map((l) => html`<option value="${l.id}"
            ${l.id === v.pickupLocationId ? raw("selected") : ""}>${l.label} · ${l.approximateArea}</option>`)}</select>
          <small><a href="#/locations">Manage pickup locations</a></small></label>
        <div class="two">
          <label class="field"><span>Pickup from</span><input name="start" type="datetime-local" required value="${v.start}"></label>
          <label class="field"><span>Pickup until</span><input name="end" type="datetime-local" required value="${v.end}"></label>
        </div>
        <label class="field"><span>Expires at</span>
          <input name="expires" type="datetime-local" required value="${v.expires}">
          <small>After this, the listing disappears from Browse automatically.</small></label>
      </div>
      <button class="btn btn-primary btn-block" type="submit">${editing ? "Save changes" : "Post listing"}</button>
    </form>`);

  const form = el.querySelector("#listing-form");
  const img = el.querySelector("#photo-preview");
  el.querySelector("#photo-input").addEventListener("change", async (ev) => {
    const file = ev.target.files[0];
    if (!file) return;
    try {
      photo = await resizePhoto(file);
      img.src = photo;
    } catch (e) {
      toast(e.message, "error");
      ev.target.value = "";
    }
  });
  form.querySelectorAll("[name=foodCategory]").forEach((r) => r.addEventListener("change", () => {
    v.foodCategory = r.value;
    if (!photo || photo.startsWith("/img/food/")) { photo = ""; img.src = preview(); }
  }));

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const d = formData(form);
    const problems = [];
    if (!d.title.trim()) problems.push("a title");
    if (!d.description.trim()) problems.push("a description");
    if (!(Number(d.quantity) >= 1)) problems.push("a quantity of at least 1");
    if (!d.start || !d.end || !d.expires) problems.push("pickup and expiry times");
    if (problems.length) return showFormError(form, `Please add ${problems.join(", ")}.`);
    if (new Date(d.end) <= new Date(d.start)) return showFormError(form, "The pickup window must end after it starts.");
    if (new Date(d.expires) <= new Date()) return showFormError(form, "The expiry time must be in the future.");

    const body = {
      title: d.title.trim(), description: d.description.trim(), foodCategory: d.foodCategory,
      quantity: Number(d.quantity), pickupLocationId: Number(d.pickupLocationId),
      pickupWindow: { start: fromLocalInput(d.start), end: fromLocalInput(d.end) },
      expirationDate: fromLocalInput(d.expires),
      photo: photo || photoFor({ foodCategory: d.foodCategory }),
    };
    if (editing && body.photo === source.photo) delete body.photo;   // don't resend an unchanged photo
    await busy(form.querySelector("[type=submit]"), editing ? "Saving…" : "Posting…", async () => {
      try {
        const saved = editing
          ? await api("PATCH", `/listings/${source.id}`, body)
          : await api("POST", "/listings", body);
        toast(editing ? "Listing updated" : "Posted! Neighbours nearby can see it now.");
        go(`#/mine/${saved.id}`);
      } catch (e) {
        showFormError(form, e.message);
      }
    });
  });
}

export function post(el, params, session) {
  return listingForm(el, session, "new", null, params.loc);
}

export async function edit(el, { id }, session) {
  const l = await api("GET", `/listings/${id}`);
  if (l.status !== "available") {
    toast("Only available listings can be edited.", "error");
    return go(`#/mine/${id}`);
  }
  return listingForm(el, session, "edit", l);
}

export async function copy(el, { id }, session) {
  return listingForm(el, session, "copy", await api("GET", `/listings/${id}`));
}

// ------------------------------------------------------ a Giver's own listing
function fact(ico, label, value) {
  return html`<div class="fact"><span class="ico" aria-hidden="true">${ico}</span><div>
    <span class="lbl">${label}</span><span class="val">${value}</span></div></div>`;
}

export async function mine(el, { id }, session) {
  const l = await api("GET", `/listings/${id}`);
  let loc = null;
  try { loc = await api("GET", `/pickuplocations/${l.pickupLocationId}`); } catch { /* deleted location */ }

  const claimBox = l.claim ? html`
    <div class="card stack ${l.claim.status === "pending" || l.claim.status === "disputed" ? "attention" : ""}">
      <h2>Claimed by ${l.claimedBy.receiverName}</h2>
      <div class="row">${badge(l.claim.status)}
        ${l.claimedBy.averageRating ? html`${stars(l.claimedBy.averageRating)} <span class="small muted">${l.claimedBy.averageRating.toFixed(1)}</span>` : html`<span class="small muted">No ratings yet</span>`}</div>
      <p class="small muted" style="margin:0">${l.claim.giverConfirmed ? "You've confirmed the pickup." : "Confirm once they've picked it up."}
        ${l.claim.receiverConfirmed ? "They've confirmed too." : ""}</p>
      <a class="btn btn-primary btn-block" href="#/claim/${l.claim.id}">${icon("message-circle")} Messages and pickup</a>
    </div>` : "";

  const actions = html`<div class="actions">
    ${l.status === "available" ? html`<a class="btn btn-secondary" href="#/edit/${l.id}">${icon("pencil")} Edit</a>` : ""}
    ${l.status === "available" || l.status === "expired" ? html`<button class="btn btn-danger" id="delete-btn">${icon("trash-2")} Delete</button>` : ""}
    ${l.status !== "available" ? html`<a class="btn btn-ghost" href="#/copy/${l.id}">${icon("repeat")} Post again</a>` : ""}
  </div>`;

  render(el, html`
    <a class="back" href="#/dashboard">${icon("arrow-left")} Dashboard</a>
    <div class="detail">
      <div class="detail-photo"><img src="${photoFor(l)}" data-fallback="${drawingFor(l)}" alt="Photo of ${l.title}"></div>
      <div class="stack">
        <div><h1>${l.title}</h1>
          <div class="row">${badge(l.status)} ${categoryChip(l.foodCategory)} <span class="chip">Quantity: ${l.quantity}</span></div></div>
        <p>${l.description}</p>
        ${claimBox}
        <div class="card facts">
          ${fact(icon("map-pin"), "Pickup location", loc ? html`${loc.label} · ${addressLine(loc.address)}` : "")}
          ${fact(icon("eye"), "Receivers see", html`${l.approximateArea} <span class="small muted">(until they claim)</span>`)}
          ${fact(icon("clock"), "Pickup window", pickupWindow(l.pickupWindow))}
          ${fact(icon("hourglass"), "Expires", l.status === "available" ? timeLeft(l.expirationDate) : when(l.expirationDate))}
          ${fact(icon("calendar"), "Posted", ago(l.createdDate))}
        </div>
        ${actions}
      </div>
    </div>`);

  const del = el.querySelector("#delete-btn");
  if (del) del.addEventListener("click", async () => {
    if (!confirm(`Delete “${l.title}”? It will disappear from Browse and from favourites.`)) return;
    try {
      await api("DELETE", `/listings/${l.id}`);
      toast("Listing deleted");
      go("#/dashboard");
    } catch (e) {
      toast(e.message, "error");
    }
  });
}

// --------------------------------------------------------------- dashboard
const dashState = { tab: "" };
const TABS = [["", "All"], ["available", "Available"], ["claimed", "Claimed"], ["completed", "Completed"], ["expired", "Expired"]];

export async function dashboard(el, _params, session) {
  const [me, listingsAll, claims, summary] = await Promise.all([
    api("GET", `/givers/${session.userId}`),
    api("GET", "/listings?pageSize=100&sortBy=createdDate"),
    api("GET", "/claims?pageSize=100"),
    api("GET", `/rating-summaries?ratedPartyId=${session.userId}&ratedPartyRole=Giver`),
  ]);
  const listings = listingsAll.data;
  const attention = claims.data.filter((c) => c.status === "pending" || c.status === "disputed");
  const toRate = claims.data.filter((c) => c.status === "completed" && !c.ratedByMe);
  const shown = dashState.tab ? listings.filter((l) => l.status === dashState.tab) : listings;

  const claimRow = (c) => html`<a class="row-item attention" href="#/claim/${c.id}">
    <img class="thumb" src="${photoFor(c.listing)}" data-fallback="${drawingFor(c.listing)}" alt="">
    <div class="grow"><h3>${c.listing.title}</h3>
      <div class="row" style="gap:6px">${badge(c.status)}</div>
      <span class="small muted">${c.receiverName} claimed it ${ago(c.claimDate)}</span></div>
    <span class="muted" aria-hidden="true">${icon("message-circle")}</span></a>`;

  const listingRow = (l) => html`<a class="row-item" href="#/mine/${l.id}">
    <img class="thumb" src="${photoFor(l)}" data-fallback="${drawingFor(l)}" alt="">
    <div class="grow"><h3>${l.title}</h3>
      <div class="row" style="gap:6px">${badge(l.status)}</div>
      <span class="small muted">${icon("map-pin")} ${l.approximateArea} · posted ${ago(l.createdDate)}</span></div></a>`;

  render(el, html`
    <div class="spread page-head"><div><h1>Hi, ${me.name.replace(" (demo)", "").split(" ")[0]} ${icon("hand")}</h1>
      <p>Thanks for keeping good food out of the bin.</p></div>
      <a class="btn btn-primary" href="#/post">+ Post food</a></div>

    <div class="stats">
      <div class="stat"><b>${me.activeListingCount}</b><span>Active listings</span></div>
      <div class="stat"><b>${me.totalListingsPosted}</b><span>Posted in total</span></div>
      <div class="stat"><b>${attention.length}</b><span>Pickups to arrange</span></div>
      <div class="stat"><b>${summary.averageStars ? html`${summary.averageStars.toFixed(1)} ${icon("star", "on")}` : "–"}</b>
        <span>${summary.totalRatings} ${summary.totalRatings === 1 ? "rating" : "ratings"}</span></div>
    </div>

    ${attention.length ? html`<div class="section-title"><h2>Incoming claims</h2></div>
      <div class="rows">${attention.map(claimRow)}</div>` : ""}
    ${toRate.length ? html`<div class="section-title"><h2>Say thanks</h2></div>
      <div class="rows">${toRate.map((c) => html`<a class="row-item" href="#/claim/${c.id}">
        <img class="thumb" src="${photoFor(c.listing)}" data-fallback="${drawingFor(c.listing)}" alt="">
        <div class="grow"><h3>${c.listing.title}</h3>
          <span class="nudge">${icon("star")} Rate ${c.receiverName.split(" ")[0]}</span></div></a>`)}</div>` : ""}

    <div class="section-title"><h2>Your listings</h2></div>
    <div class="tabs scroll" role="tablist">
      ${TABS.map(([k, label]) => html`<button role="tab" data-tab="${k}" aria-selected="${dashState.tab === k}">${label}</button>`)}
    </div>
    ${shown.length ? html`<div class="rows">${shown.map(listingRow)}</div>`
      : html`<div class="empty"><span class="ico">${icon("shopping-basket")}</span>
        <h3>${dashState.tab ? "Nothing here" : "You haven't posted yet"}</h3>
        <p>Extra groceries, leftovers or garden produce? Someone nearby would love them.</p>
        <a class="btn btn-primary" href="#/post">Post food</a></div>`}`);

  el.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
    dashState.tab = b.dataset.tab;
    dashboard(el, _params, session);
  }));
}
