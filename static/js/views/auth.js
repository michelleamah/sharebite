// Log in and sign up. Each person picks Giver or Receiver, because the design
// keeps them as separate accounts (one email can have one of each).

import { api, startSession } from "../api.js";
import { go, homeFor } from "../app.js";
import { busy, formData, html, render, showFormError, toast } from "../ui.js";
import { icon } from "../icons.js";

function rolePicker(selected = "Receiver") {
  const opt = (role, iconName, hint) => html`
    <input type="radio" name="role" id="role-${role}" value="${role}" ${role === selected ? html`checked` : ""}>
    <label for="role-${role}"><span class="ico" aria-hidden="true">${icon(iconName)}</span>${role}<small>${hint}</small></label>`;
  return html`<fieldset style="border:0;padding:0;margin:0">
    <legend class="visually-hidden">I am a</legend>
    <div class="role-pick">
      ${opt("Receiver", "shopping-basket", "I want to find food")}
      ${opt("Giver", "house", "I have food to share")}
    </div></fieldset>`;
}

export function login(el) {
  render(el, html`
    <div class="card auth-card">
      <h1>Welcome back</h1>
      <p class="muted">Log in to find food or share yours.</p>
      <form id="login-form" novalidate>
        <div class="form-error" hidden></div>
        ${rolePicker()}
        <label class="field"><span>Email</span>
          <input name="email" type="email" autocomplete="email" required></label>
        <label class="field"><span>Password</span>
          <input name="password" type="password" autocomplete="current-password" required></label>
        <button class="btn btn-primary btn-block" type="submit">Log in</button>
      </form>
      <p class="center small muted" style="margin-top:16px">New here? <a href="#/signup">Create an account</a>
        or <a href="#/">try the demo</a>.</p>
    </div>`);

  const form = el.querySelector("#login-form");
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const d = formData(form);
    if (!d.email || !d.password) return showFormError(form, "Please enter your email and password.");
    showFormError(form, "");
    await busy(form.querySelector("button[type=submit]"), "Logging in…", async () => {
      try {
        const s = await startSession(await api("POST", "/sessions", d));
        toast(`Hi ${s.name}!`);
        go(homeFor(s.role));
      } catch (e) {
        showFormError(form, e.message);
      }
    });
  });
}

export function signup(el) {
  render(el, html`
    <div class="card auth-card">
      <h1>Join ShareBite</h1>
      <p class="muted">It's free. Your phone number is only shared with the person on a claim.</p>
      <form id="signup-form" novalidate>
        <div class="form-error" hidden></div>
        ${rolePicker()}
        <label class="field"><span>Your name</span>
          <input name="name" autocomplete="name" required></label>
        <label class="field"><span>Email</span>
          <input name="email" type="email" autocomplete="email" required></label>
        <label class="field"><span>Phone number</span>
          <input name="phone" type="tel" autocomplete="tel" required placeholder="412-555-0123"></label>
        <label class="field"><span>Password</span>
          <input name="password" type="password" autocomplete="new-password" minlength="8" required>
          <small>At least 8 characters.</small></label>
        <button class="btn btn-primary btn-block" type="submit">Create account</button>
      </form>
      <p class="center small muted" style="margin-top:16px">Already have an account? <a href="#/login">Log in</a></p>
    </div>`);

  const form = el.querySelector("#signup-form");
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const { role, ...d } = formData(form);
    if (!d.name || !d.email || !d.phone) return showFormError(form, "Please fill in every field.");
    if ((d.password || "").length < 8) return showFormError(form, "Your password needs at least 8 characters.");
    showFormError(form, "");
    await busy(form.querySelector("button[type=submit]"), "Creating your account…", async () => {
      try {
        await api("POST", role === "Giver" ? "/givers" : "/receivers", d);
        const s = await startSession(await api("POST", "/sessions",
          { email: d.email, password: d.password, role }));
        toast(`Welcome to ShareBite, ${s.name}!`);
        go(role === "Giver" ? "#/locations" : homeFor(role));
      } catch (e) {
        showFormError(form, e.message);
      }
    });
  });
}
