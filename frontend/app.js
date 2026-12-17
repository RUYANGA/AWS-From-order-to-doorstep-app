// Onward web app: one page for customers and riders.
// The page only chooses which screen to show. Every permission is enforced
// again by the backend from the signed token, so editing this file in the
// browser cannot give anyone extra rights.
(() => {
  "use strict";
  const cfg = window.ONWARD_CONFIG;
  const $ = (id) => document.getElementById(id);
  const state = { pendingEmail: null, pendingPassword: null, session: null };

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
    if (!res.ok) throw new Error(data.message || data.__type || "Request failed");
    return data;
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
    const r = await cognito("InitiateAuth", {
      AuthFlow: "USER_PASSWORD_AUTH",
      AuthParameters: { USERNAME: email, PASSWORD: password },
    });
    if (r.ChallengeName === "NEW_PASSWORD_REQUIRED") {
      // Cognito's own username for this user (not the email alias).
      state.pendingEmail = (r.ChallengeParameters && r.ChallengeParameters.USER_ID_FOR_SRP) || email;
      state.session = r.Session;
      show("newPassword");
      say("Welcome, rider. Please choose your own password.");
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
    if (res.status === 401) { signOut(); throw new Error("Your session expired. Please sign in again."); }
    if (!res.ok) throw new Error(data.error || data.message || `Request failed (${res.status})`);
    return data;
  }

  // ---------------------------------------------------------------- UI
  function say(text, isError = false) { const m = $("message"); m.textContent = text; m.className = isError ? "error" : ""; }
  function show(which) {
    $("confirmForm").hidden = which !== "confirm";
    $("newPasswordForm").hidden = which !== "newPassword";
    $("signInForm").hidden = $("signUpForm").hidden = which !== "signIn";
  }
  const when = (s) => (s ? new Date(s * 1000).toLocaleString() : "");
  function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }

  function render() {
    const c = claims();
    const groups = (c && c["cognito:groups"]) || [];
    const role = groups.includes("riders") ? "rider" : groups.includes("customers") ? "customer" : null;
    $("auth").hidden = !!c;
    $("customer").hidden = role !== "customer";
    $("rider").hidden = role !== "rider";
    $("signOut").hidden = !c;
    $("who").textContent = c ? `${c.email} · ${role || "no role yet"}` : "";
    if (!c) { show("signIn"); return; }
    if (role === "customer") loadOrders();
    if (role === "rider") loadDeliveries();
    if (!role) say("Your account has no role yet. If you just confirmed your email, sign out and in again.", true);
  }

  async function loadOrders() {
    const list = $("orders");
    try {
      const { orders } = await api("GET", "/orders");
      list.replaceChildren(...(orders.length ? orders.map((o) => {
        const li = el("li");
        li.append(el("span", o.status === "DELIVERED" ? "Delivered" : "Waiting for delivery", "badge" + (o.status === "DELIVERED" ? " delivered" : "")));
        li.append(el("strong", o.items), el("span", o.address));
        li.append(el("span", `Ordered ${when(o.createdAt)}${o.deliveredAt ? " · delivered " + when(o.deliveredAt) : ""}`, "meta"));
        return li;
      }) : [el("li", "No orders yet.", "meta")]));
    } catch (e) { say(e.message, true); }
  }

  async function loadDeliveries() {
    const list = $("deliveries");
    try {
      const { deliveries } = await api("GET", "/deliveries");
      list.replaceChildren(...(deliveries.length ? deliveries.map(deliveryItem) : [el("li", "No open deliveries.", "meta")]));
    } catch (e) { say(e.message, true); }
  }

  function deliveryItem(d) {
    const li = el("li");
    li.append(el("strong", d.items), el("span", d.address), el("span", `Order ${d.orderId.slice(0, 8)} · placed ${when(d.placedAt)}`, "meta"));
    const form = el("form");
    const label = el("label", "Photo of the parcel at the door");
    const file = el("input"); file.type = "file"; file.accept = "image/*"; file.capture = "environment"; file.required = true;
    label.append(file);
    const button = el("button", "Complete delivery");
    form.append(label, button);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const photo = file.files[0];
      if (!photo) return;
      button.disabled = true;
      try {
        // 1) Ask our backend for a one-time upload form (no photo sent to it).
        const { upload } = await api("POST", `/deliveries/${d.orderId}/photo`, { contentType: photo.type || "image/jpeg" });
        // 2) Send the photo straight to private S3 storage.
        const fd = new FormData();
        Object.entries(upload.fields).forEach(([k, v]) => fd.append(k, v));
        fd.append("file", photo); // must be last
        const res = await fetch(upload.url, { method: "POST", body: fd });
        if (!res.ok) throw new Error(`Photo upload failed (${res.status})`);
        say("Photo uploaded. The delivery will be marked complete in a moment.");
        setTimeout(loadDeliveries, 2500);
      } catch (e) { say(e.message, true); button.disabled = false; }
    });
    li.append(form);
    return li;
  }

  function signOut() { sessionStorage.removeItem("onward.idToken"); say(""); render(); }

  // ---------------------------------------------------------------- events
  const busy = (form, fn) => async (ev) => {
    ev.preventDefault();
    const btn = form.querySelector("button"); btn.disabled = true;
    try { say(""); await fn(new FormData(form)); } catch (e) { say(e.message, true); } finally { btn.disabled = false; }
  };

  $("signInForm").addEventListener("submit", busy($("signInForm"), (f) => signIn(f.get("email"), f.get("password"))));

  $("signUpForm").addEventListener("submit", busy($("signUpForm"), async (f) => {
    await cognito("SignUp", { Username: f.get("email"), Password: f.get("password"), UserAttributes: [{ Name: "email", Value: f.get("email") }] });
    state.pendingEmail = f.get("email"); state.pendingPassword = f.get("password");
    show("confirm");
    say("We emailed you a confirmation code.");
  }));

  $("confirmForm").addEventListener("submit", busy($("confirmForm"), async (f) => {
    await cognito("ConfirmSignUp", { Username: state.pendingEmail, ConfirmationCode: f.get("code").trim() });
    say("Email confirmed. You will also get an email from AWS Notifications: confirm it to receive delivery updates.");
    await signIn(state.pendingEmail, state.pendingPassword);
    state.pendingPassword = null;
  }));

  $("newPasswordForm").addEventListener("submit", busy($("newPasswordForm"), async (f) => {
    const r = await cognito("RespondToAuthChallenge", {
      ChallengeName: "NEW_PASSWORD_REQUIRED", Session: state.session,
      ChallengeResponses: { USERNAME: state.pendingEmail, NEW_PASSWORD: f.get("password") },
    });
    saveTokens(r); say(""); render();
  }));

  $("orderForm").addEventListener("submit", busy($("orderForm"), async (f) => {
    await api("POST", "/orders", { items: f.get("items"), address: f.get("address") }, { "Idempotency-Key": crypto.randomUUID() });
    $("orderForm").reset();
    say("Order placed. Our riders have been told.");
    loadOrders();
  }));

  $("refreshOrders").addEventListener("click", loadOrders);
  $("refreshDeliveries").addEventListener("click", loadDeliveries);
  $("signOut").addEventListener("click", signOut);

  if (!cfg) { say("Missing config.js. See frontend/config.example.js.", true); return; }
  render();
})();
