// Onward web app: one page for customers and riders.
// The page only chooses which screen to show. Every permission is enforced
// again by the backend from the signed token, so editing this file in the
// browser cannot give anyone extra rights.
(() => {
  "use strict";
  const cfg = window.ONWARD_CONFIG;
  const $ = (id) => document.getElementById(id);
  const state = { pendingEmail: null, pendingPassword: null, session: null, resetEmail: null, poll: null };
  const POLL_MS = 20000;

  // ---------------------------------------------------------------- helpers
  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text != null) e.textContent = text; // textContent only: no HTML injection
    if (cls) e.className = cls;
    return e;
  }
  function icon(name, cls) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", `#i-${name}`);
    svg.append(use);
    if (cls) svg.setAttribute("class", cls);
    svg.setAttribute("aria-hidden", "true");
    return svg;
  }
  function ago(seconds) {
    if (!seconds) return "";
    const diff = Math.round(Date.now() / 1000 - seconds);
    if (diff < 60) return "just now";
    if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
    return new Date(seconds * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }
  const exact = (seconds) => (seconds ? new Date(seconds * 1000).toLocaleString() : "");

  // ---------------------------------------------------------------- toasts
  function toast(text, kind = "info", ms = 5000) {
    if (!text) return;
    const t = el("div", null, `toast ${kind}`);
    t.setAttribute("role", kind === "error" ? "alert" : "status");
    const close = el("button", "×"); close.setAttribute("aria-label", "Dismiss");
    close.addEventListener("click", () => t.remove());
    t.append(el("span", text), close);
    $("toasts").append(t);
    if (ms) setTimeout(() => t.remove(), ms);
  }
  const clearToasts = () => $("toasts").replaceChildren();

  // ---------------------------------------------------------------- Cognito
  // Calls the public Cognito user-pool API directly (no SDK needed).
  async function cognito(action, body) {
    const res = await fetch(`https://cognito-idp.${cfg.region}.amazonaws.com/`, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": `AWSCognitoIdentityProviderService.${action}`,
      },
      body: JSON.stringify({ ClientId: cfg.clientId, ...body }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(friendly(data.__type, data.message));
      err.type = (data.__type || "").split("#").pop();
      throw err;
    }
    return data;
  }

  // Plain-language messages for the errors users actually meet.
  function friendly(type = "", message = "") {
    const t = type.split("#").pop();
    return ({
      NotAuthorizedException: /password attempts exceeded/i.test(message) ? "Too many attempts. Wait a few minutes and try again." : "Incorrect email or password.",
      UserNotFoundException: "Incorrect email or password.",
      UsernameExistsException: "An account with this email already exists. Sign in instead.",
      InvalidPasswordException: "That password doesn't meet the requirements below.",
      CodeMismatchException: "That code isn't right. Check the latest email and try again.",
      ExpiredCodeException: "That code has expired. Send a new one.",
      LimitExceededException: "Too many attempts. Wait a few minutes and try again.",
      TooManyRequestsException: "Too many attempts. Wait a few minutes and try again.",
      InvalidParameterException: message || "Please check the details you entered.",
    })[t] || message || "Something went wrong. Please try again.";
  }

  const saveTokens = (r) => sessionStorage.setItem("onward.idToken", r.AuthenticationResult.IdToken);
  const idToken = () => sessionStorage.getItem("onward.idToken");

  function claims() {
    const t = idToken();
    if (!t) return null;
    try {
      const payload = JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
      if (payload.exp * 1000 < Date.now()) return null;
      return payload;
    } catch { return null; }
  }

  async function signIn(email, password) {
    let r;
    try {
      r = await cognito("InitiateAuth", {
        AuthFlow: "USER_PASSWORD_AUTH",
        AuthParameters: { USERNAME: email, PASSWORD: password },
      });
    } catch (e) {
      if (e.type === "UserNotConfirmedException") {
        // Signed up earlier but never confirmed: send a fresh code and continue.
        state.pendingEmail = email; state.pendingPassword = password;
        await cognito("ResendConfirmationCode", { Username: email }).catch(() => {});
        step("confirm");
        toast("Please confirm your email first. We've sent you a new code.");
        return;
      }
      throw e;
    }
    if (r.ChallengeName === "NEW_PASSWORD_REQUIRED") {
      // Cognito's own username for this user (not the email alias).
      state.pendingEmail = (r.ChallengeParameters && r.ChallengeParameters.USER_ID_FOR_SRP) || email;
      state.session = r.Session;
      step("newPassword");
      return;
    }
    saveTokens(r);
    render();
  }

  // ---------------------------------------------------------------- API
  async function api(method, path, body, extraHeaders = {}) {
    const res = await fetch(cfg.apiUrl + path, {
      method,
      headers: { Authorization: idToken(), "Content-Type": "application/json", ...extraHeaders },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) { signOut(); throw new Error("Your session has expired. Please sign in again."); }
    if (res.status === 403) throw new Error("Your account isn't allowed to do that.");
    if (!res.ok) throw new Error(data.error || data.message || `Request failed (${res.status})`);
    return data;
  }

  // ---------------------------------------------------------------- auth screens
  const STEPS = { start: "stepStart", confirm: "confirmForm", newPassword: "newPasswordForm", forgot: "forgotForm", reset: "resetForm" };
  function step(which) {
    Object.entries(STEPS).forEach(([k, id]) => { $(id).hidden = k !== which; });
    if (which === "confirm") $("confirmEmail").textContent = state.pendingEmail || "";
    if (which === "reset") $("resetEmail").textContent = state.resetEmail || "";
    const first = $(STEPS[which]).querySelector("input");
    if (first) setTimeout(() => first.focus(), 0);
  }
  function tab(which) {
    const signIn = which === "signIn";
    $("tabSignIn").setAttribute("aria-selected", String(signIn));
    $("tabSignUp").setAttribute("aria-selected", String(!signIn));
    $("signInForm").hidden = !signIn;
    $("signUpForm").hidden = signIn;
  }

  // Live password checklist, matching the user pool's policy.
  const RULES = { length: (p) => p.length >= 10, upper: (p) => /[A-Z]/.test(p), lower: (p) => /[a-z]/.test(p), number: (p) => /\d/.test(p) };
  function checkRules(input) {
    const list = $(input.dataset.rules);
    let ok = true;
    list.querySelectorAll("li").forEach((li) => {
      const pass = RULES[li.dataset.rule](input.value);
      li.classList.toggle("ok", pass);
      ok = ok && pass;
    });
    return ok;
  }

  // Simple client-side checks so users see problems before a round trip.
  function validate(form) {
    let first = null;
    form.querySelectorAll("input, textarea").forEach((f) => {
      let bad = !f.checkValidity() || (f.required && !f.value.trim());
      if (!bad && f.dataset.rules) bad = !checkRules(f);
      f.setAttribute("aria-invalid", String(bad));
      if (bad && !first) first = f;
    });
    if (first) { first.focus(); throw new Error(first.type === "email" ? "Enter a valid email address." : first.dataset.rules ? "Your password doesn't meet the requirements yet." : "Please fill in the highlighted field."); }
  }

  // ---------------------------------------------------------------- render
  function initials(email) { return (email || "?").split("@")[0].split(/[._-]/).filter(Boolean).slice(0, 2).map((s) => s[0].toUpperCase()).join("") || "?"; }

  function render() {
    const c = claims();
    const groups = (c && c["cognito:groups"]) || [];
    const role = groups.includes("riders") ? "rider" : groups.includes("customers") ? "customer" : null;
    $("auth").hidden = !!c;
    $("app").hidden = !c;
    $("customer").hidden = role !== "customer";
    $("rider").hidden = role !== "rider";
    stopPolling();
    if (!c) { step("start"); tab("signIn"); document.title = "Onward · From order to doorstep"; return; }
    $("who").textContent = c.email;
    $("avatar").textContent = initials(c.email);
    $("rolePill").textContent = role || "No role";
    $("rolePill").className = `role-pill ${role || ""}`;
    document.title = role === "rider" ? "Open deliveries · Onward" : "Your deliveries · Onward";
    if (role === "customer") { loadOrders(true); startPolling(loadOrders); }
    if (role === "rider") { loadDeliveries(true); startPolling(loadDeliveries); }
    if (!role) toast("Your account has no role yet. If you just confirmed your email, sign out and in again.", "error", 0);
  }

  // Refresh on a timer while the tab is visible, so a delivery shows up
  // without the user having to reload.
  function startPolling(fn) {
    state.poll = setInterval(() => { if (!document.hidden) fn(); }, POLL_MS);
  }
  function stopPolling() { clearInterval(state.poll); state.poll = null; }
  const skeletons = (n) => Array.from({ length: n }, () => el("li", null, "skeleton"));

  function empty(iconName, title, text) {
    const li = el("li", null, "empty");
    li.append(icon(iconName), el("strong", title), el("span", text));
    return li;
  }

  // ---------------------------------------------------------------- customer
  async function loadOrders(first = false) {
    const list = $("orders");
    if (first) list.replaceChildren(...skeletons(3));
    try {
      const { orders } = await api("GET", "/orders");
      const delivered = orders.filter((o) => o.status === "DELIVERED").length;
      $("statTotal").textContent = orders.length;
      $("statDelivered").textContent = delivered;
      $("statWaiting").textContent = orders.length - delivered;
      list.replaceChildren(...(orders.length ? orders.map(orderItem)
        : [empty("box", "No orders yet", "Place your first delivery and it will appear here.")]));
    } catch (e) { if (first) list.replaceChildren(); toast(e.message, "error"); }
  }

  function orderItem(o) {
    const done = o.status === "DELIVERED";
    const li = el("li", null, "order");
    const ic = el("span", null, `order-icon${done ? " done" : ""}`); ic.append(icon(done ? "check" : "box"));
    const main = el("div", null, "order-main");
    main.append(el("span", o.items, "order-items"));
    const addr = el("span", null, "meta"); addr.append(icon("pin"), el("span", o.address));
    const when = el("span", null, "meta"); when.append(icon("clock"), el("span", done ? `Delivered ${ago(o.deliveredAt)}` : `Ordered ${ago(o.createdAt)}`));
    when.title = done ? `Ordered ${exact(o.createdAt)} · delivered ${exact(o.deliveredAt)}` : `Ordered ${exact(o.createdAt)}`;
    const bar = el("div", null, `progress${done ? " done" : ""}`);
    bar.setAttribute("aria-hidden", "true");
    bar.append(el("span", null, "on"), el("span", null, done ? "on" : ""), el("span", null, done ? "on" : ""));
    main.append(addr, when, bar);
    li.append(ic, main, el("span", done ? "Delivered" : "On the way", `chip${done ? " done" : ""}`));
    return li;
  }

  // ---------------------------------------------------------------- rider
  async function loadDeliveries(first = false) {
    const list = $("deliveries");
    // Don't redraw while a rider is choosing or uploading a photo.
    if (!first && list.querySelector(".delivery.busy")) return;
    if (first) list.replaceChildren(...skeletons(2));
    try {
      const { deliveries } = await api("GET", "/deliveries");
      $("openCount").textContent = deliveries.length || "";
      list.replaceChildren(...(deliveries.length ? deliveries.map(deliveryItem)
        : [empty("check", "All caught up", "New orders appear here as soon as customers place them.")]));
    } catch (e) { if (first) list.replaceChildren(); toast(e.message, "error"); }
  }

  function deliveryItem(d) {
    const li = el("li", null, "card delivery");
    const top = el("div", null, "delivery-top");
    top.append(el("span", `#${d.orderId.slice(0, 8)}`, "order-ref"));
    const when = el("span", null, "meta"); when.append(icon("clock"), el("span", `Placed ${ago(d.placedAt)}`)); when.title = exact(d.placedAt);
    top.append(when);
    const addr = el("div", null, "address"); addr.append(icon("pin"), el("span", d.address));
    li.append(top, el("h3", d.items), addr);

    const form = el("form");
    form.className = "field";
    form.noValidate = true;
    const zone = el("label", null, "dropzone");
    const file = el("input"); file.type = "file"; file.accept = "image/*"; file.capture = "environment"; file.required = true;
    file.setAttribute("aria-label", "Photo of the parcel at the door");
    const prompt = el("span", null); prompt.style.display = "grid"; prompt.style.justifyItems = "center"; prompt.style.gap = ".35rem";
    prompt.append(icon("camera"), el("strong", "Take or choose a photo"), el("span", "Photo of the parcel at the door"));
    zone.append(file, prompt);
    const button = el("button", null, "btn btn-success btn-block"); button.type = "submit"; button.disabled = true;
    button.append(el("span", "Complete delivery"));
    form.append(zone, button);

    file.addEventListener("change", () => {
      const photo = file.files[0];
      li.classList.toggle("busy", !!photo);
      button.disabled = !photo;
      if (!photo) return;
      const img = el("img"); img.alt = "Selected delivery photo"; img.src = URL.createObjectURL(photo);
      prompt.replaceChildren(img, el("span", `${photo.name} · tap to change`, "file-name"));
    });
    ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, () => zone.classList.add("drag")));
    ["dragleave", "drop"].forEach((t) => zone.addEventListener(t, () => zone.classList.remove("drag")));

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const photo = file.files[0];
      if (!photo) return;
      button.disabled = true; button.classList.add("loading"); button.firstChild.textContent = "Uploading photo";
      try {
        // 1) Ask our backend for a one-time upload form (no photo sent to it).
        const { upload } = await api("POST", `/deliveries/${d.orderId}/photo`, { contentType: photo.type || "image/jpeg" });
        // 2) Send the photo straight to private S3 storage.
        const fd = new FormData();
        Object.entries(upload.fields).forEach(([k, v]) => fd.append(k, v));
        fd.append("file", photo); // must be last
        const res = await fetch(upload.url, { method: "POST", body: fd });
        if (!res.ok) throw new Error(res.status === 400 ? "That photo couldn't be uploaded. Use an image under 10 MB." : `Photo upload failed (${res.status}).`);
        const banner = el("div", null, "done-banner"); banner.append(icon("check"), el("span", "Photo received. Completing delivery…"));
        form.replaceWith(banner);
        li.classList.add("completing");
        toast("Delivery complete. The customer will be emailed.", "success");
        setTimeout(() => { li.classList.remove("busy"); loadDeliveries(); }, 3000);
      } catch (e) {
        toast(e.message, "error");
        button.disabled = false; button.classList.remove("loading"); button.firstChild.textContent = "Complete delivery";
      }
    });
    li.append(form);
    return li;
  }

  function signOut() { sessionStorage.removeItem("onward.idToken"); clearToasts(); render(); }

  // ---------------------------------------------------------------- events
  const busy = (form, fn) => async (ev) => {
    ev.preventDefault();
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true; btn.classList.add("loading");
    try { clearToasts(); validate(form); await fn(new FormData(form)); }
    catch (e) { toast(e.message, "error", 7000); }
    finally { btn.disabled = false; btn.classList.remove("loading"); }
  };

  $("tabSignIn").addEventListener("click", () => tab("signIn"));
  $("tabSignUp").addEventListener("click", () => tab("signUp"));
  $("forgotLink").addEventListener("click", () => { $("fgEmail").value = $("siEmail").value; step("forgot"); });
  document.querySelectorAll(".back").forEach((b) => b.addEventListener("click", () => { step("start"); tab("signIn"); }));
  document.querySelectorAll(".reveal").forEach((b) => b.addEventListener("click", () => {
    const input = b.previousElementSibling;
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    b.setAttribute("aria-pressed", String(show));
    b.setAttribute("aria-label", show ? "Hide password" : "Show password");
  }));
  document.querySelectorAll("input[data-rules]").forEach((i) => i.addEventListener("input", () => checkRules(i)));
  document.querySelectorAll("input, textarea").forEach((i) => i.addEventListener("input", () => i.removeAttribute("aria-invalid")));
  $("ofItems").addEventListener("input", (e) => { $("itemsCount").textContent = e.target.value.length; });

  $("signInForm").addEventListener("submit", busy($("signInForm"), (f) => signIn(f.get("email").trim(), f.get("password"))));

  $("signUpForm").addEventListener("submit", busy($("signUpForm"), async (f) => {
    const email = f.get("email").trim();
    await cognito("SignUp", { Username: email, Password: f.get("password"), UserAttributes: [{ Name: "email", Value: email }] });
    state.pendingEmail = email; state.pendingPassword = f.get("password");
    step("confirm");
  }));

  $("confirmForm").addEventListener("submit", busy($("confirmForm"), async (f) => {
    await cognito("ConfirmSignUp", { Username: state.pendingEmail, ConfirmationCode: f.get("code").trim() });
    toast("Email confirmed. Look out for an \"AWS Notification\" email and confirm it to get delivery updates.", "success", 10000);
    await signIn(state.pendingEmail, state.pendingPassword);
    state.pendingPassword = null;
  }));

  $("resendCode").addEventListener("click", async () => {
    try { await cognito("ResendConfirmationCode", { Username: state.pendingEmail }); toast("We've sent you a new code."); }
    catch (e) { toast(e.message, "error"); }
  });

  $("newPasswordForm").addEventListener("submit", busy($("newPasswordForm"), async (f) => {
    const r = await cognito("RespondToAuthChallenge", {
      ChallengeName: "NEW_PASSWORD_REQUIRED", Session: state.session,
      ChallengeResponses: { USERNAME: state.pendingEmail, NEW_PASSWORD: f.get("password") },
    });
    saveTokens(r);
    toast("Password saved. Welcome to Onward.", "success");
    render();
  }));

  $("forgotForm").addEventListener("submit", busy($("forgotForm"), async (f) => {
    state.resetEmail = f.get("email").trim();
    await cognito("ForgotPassword", { Username: state.resetEmail });
    step("reset");
  }));

  $("resetForm").addEventListener("submit", busy($("resetForm"), async (f) => {
    await cognito("ConfirmForgotPassword", { Username: state.resetEmail, ConfirmationCode: f.get("code").trim(), Password: f.get("password") });
    toast("Password reset. You can sign in now.", "success");
    $("siEmail").value = state.resetEmail;
    step("start"); tab("signIn");
  }));

  $("orderForm").addEventListener("submit", busy($("orderForm"), async (f) => {
    await api("POST", "/orders", { items: f.get("items").trim(), address: f.get("address").trim() }, { "Idempotency-Key": crypto.randomUUID() });
    $("orderForm").reset(); $("itemsCount").textContent = "0";
    toast("Order placed. Our riders have been told.", "success");
    loadOrders();
  }));

  $("refreshOrders").addEventListener("click", () => loadOrders());
  $("refreshDeliveries").addEventListener("click", () => loadDeliveries());
  $("signOut").addEventListener("click", signOut);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || !claims()) return;
    if (!$("customer").hidden) loadOrders();
    if (!$("rider").hidden) loadDeliveries();
  });

  if (!cfg) { toast("Missing config.js. See frontend/config.example.js.", "error", 0); return; }
  render();
})();
