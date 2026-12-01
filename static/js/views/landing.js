// The landing page: what ShareBite is, and one-click demo buttons.

import { tryDemo } from "../app.js";
import { busy, html, render } from "../ui.js";
import { icon } from "../icons.js";

const PREVIEW = [
  { photo: "sourdough", title: "Sourdough loaves", area: "Lawrenceville", km: "1.5 km" },
  { photo: "tomatoes", title: "Garden tomatoes", area: "Point Breeze", km: "3 km" },
  { photo: "chicken-soup", title: "Chicken noodle soup", area: "South Side", km: "2.5 km" },
  { photo: "apples", title: "Apples to share", area: "North Side", km: "4 km" },
];

export function show(el) {
  render(el, html`
    <section class="hero">
      <div>
        <h1>Good food, <em>shared with neighbours.</em></h1>
        <p class="lead">Extra groceries, leftovers from dinner, too many tomatoes from the garden?
          Post them on ShareBite, and someone nearby can claim them before they go to waste.</p>

        <div class="try-box">
          <button class="btn btn-claim" data-demo="Receiver">${icon("shopping-basket")} Try as Receiver <small>find free food</small></button>
          <button class="btn btn-primary" data-demo="Giver">${icon("house")} Try as Giver <small>share your extras</small></button>
        </div>
        <p class="small muted">No sign-up needed: each click opens a fresh demo account with some history
          already in it. Or <a href="#/signup">create your own account</a>.</p>
      </div>

      <div class="hero-art" aria-hidden="true">
        <div class="mini">
          ${PREVIEW.map((p) => html`<div class="mini-card">
            <img src="/img/photos/${p.photo}.jpg" alt="">
            <b>${p.title}</b><span class="muted">${icon("map-pin")} ${p.area} · ${p.km}</span></div>`)}
        </div>
      </div>
    </section>

    <section aria-labelledby="how">
      <h2 id="how">How it works</h2>
      <div class="steps">
        <div class="step"><span class="num" aria-hidden="true">${icon("camera")}</span><div>
          <h3>1. A Giver posts food</h3>
          <p>A photo, how much there is, when to pick it up and when it expires.</p></div></div>
        <div class="step"><span class="num" aria-hidden="true">${icon("hand")}</span><div>
          <h3>2. A neighbour claims it</h3>
          <p>Browse by category, area and pickup time. One tap claims it, and nobody else can.</p></div></div>
        <div class="step"><span class="num" aria-hidden="true">${icon("handshake")}</span><div>
          <h3>3. Pick up and say thanks</h3>
          <p>Message to arrange pickup, both confirm, then rate each other.</p></div></div>
      </div>
    </section>

    <section class="card privacy-note">
      <span class="ico" aria-hidden="true">${icon("lock")}</span>
      <div>
        <h3>Your address stays private until someone claims</h3>
        <p>Before a claim, Receivers only see the neighbourhood and a distance rounded to the nearest
          half kilometre. The exact address and phone number are shown only to the one person who claims.</p>
      </div>
    </section>
  `);

  el.querySelectorAll("[data-demo]").forEach((b) =>
    b.addEventListener("click", () => busy(b, "Setting up your demo…", () => tryDemo(b.dataset.demo))));
}
