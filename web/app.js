// Vanilla JS, no build step. Talks to: (1) Cognito directly for sign-in (USER_PASSWORD_AUTH, a public
// app client, no client secret), (2) the inbox API (API Gateway -> ms-inbox-api Lambda -> State/approve()).
const CFG = window.MS_CONFIG;
let TOKEN = null, CLAIMS = null, ROLES = [];

function b64urlDecode(s) {
  return JSON.parse(atob(s.replace(/-/g, "+").replace(/_/g, "/")));
}

async function login() {
  const username = document.getElementById("username").value.trim();
  const password = document.getElementById("password").value;
  document.getElementById("login-err").textContent = "";
  try {
    const r = await fetch(`https://cognito-idp.${CFG.cognitoRegion}.amazonaws.com/`, {
      method: "POST",
      headers: { "Content-Type": "application/x-amz-json-1.1", "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth" },
      body: JSON.stringify({ AuthFlow: "USER_PASSWORD_AUTH", ClientId: CFG.cognitoClientId, AuthParameters: { USERNAME: username, PASSWORD: password } }),
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.message || j.__type || "sign-in failed");
    TOKEN = j.AuthenticationResult.IdToken;
    CLAIMS = b64urlDecode(TOKEN.split(".")[1]);
    if (!CLAIMS["custom:role"]) throw new Error("this account has no custom:role attribute set; ask an admin");
    document.getElementById("login").style.display = "none";
    document.getElementById("hdr").style.display = "flex";
    document.getElementById("main").style.display = "block";
    document.getElementById("hdr-who").textContent = `${CLAIMS["cognito:username"] || username} — ${CLAIMS["custom:role"]}`;
    await refreshAll();
  } catch (e) {
    document.getElementById("login-err").textContent = e.message;
  }
}

function logout() {
  TOKEN = null; CLAIMS = null;
  document.getElementById("login").style.display = "block";
  document.getElementById("hdr").style.display = "none";
  document.getElementById("main").style.display = "none";
}

async function api(path, opts = {}) {
  const r = await fetch(CFG.apiBase + path, { ...opts, headers: { ...(opts.headers || {}), Authorization: `Bearer ${TOKEN}` } });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.error || r.statusText), { status: r.status, body: j });
  return j;
}

function inr(n) { return n == null ? "-" : "Rs " + Number(n).toLocaleString("en-IN"); }

async function refreshAll() {
  const s = await api("/summary");
  ROLES = s.roles;
  document.getElementById("hdr-asof").textContent = `As of ${s.as_of.slice(0, 10)}`;
  const budget = Object.entries(s.budget_remaining_inr).map(([m, v]) => `${m}: ${inr(v)}`).join(" / ");
  document.getElementById("hdr-budget").textContent = `Budget left: ${budget}`;
  document.getElementById("hdr-rule").textContent = s.next_calendar_rule ? `Next: ${s.next_calendar_rule.name} (${s.next_calendar_rule.start})` : "";
  await loadFeed();
}

async function loadFeed() {
  const rows = await api("/decisions");
  const body = document.getElementById("feed-body");
  body.innerHTML = "";
  for (const d of rows) {
    const tr = document.createElement("tr");
    tr.className = "row";
    tr.onclick = () => openCard(d.offer_id);
    tr.innerHTML = `<td>${d.offer_id}</td><td>${d.brand}</td>
      <td><span class="badge ${d.status}">${d.status}</span></td>
      <td>${d.recommended_action_name || "-"}</td><td>${inr(d.cost_inr)}</td><td>${d.approval_tier || "-"}</td>`;
    body.appendChild(tr);
  }
}

async function loadLog() {
  const rows = await api("/log");
  const body = document.getElementById("log-body");
  body.innerHTML = "";
  for (const e of rows.slice().reverse()) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${(e.at || "").replace("T", " ").slice(0, 19)}</td><td>${e.event}</td><td>${e.offer_id || ""}</td>
      <td>${e.result || ""}</td><td>${e.detail || e.reason || ""}</td>`;
    body.appendChild(tr);
  }
}

function showTab(name) {
  document.getElementById("tab-feed").classList.toggle("active", name === "feed");
  document.getElementById("tab-log").classList.toggle("active", name === "log");
  document.getElementById("view-feed").style.display = name === "feed" ? "block" : "none";
  document.getElementById("view-log").style.display = name === "log" ? "block" : "none";
  if (name === "log") loadLog();
}

async function replay() {
  await api("/replay", { method: "POST" });
  alert("Replay started. It can take a few minutes; refresh the feed to see new decisions.");
}

function roleRank(role) { return ROLES.indexOf(role); }

function closeCard() {
  document.getElementById("overlay").style.display = "none";
  document.getElementById("card").style.display = "none";
}

async function openCard(offerId) {
  const d = await api(`/decisions/${offerId}`);
  const el = document.getElementById("card");
  const negRoi = (d.flags || []).some(f => /modelled roi -/.test(f.toLowerCase()) || (d.candidates || []).some(c => (c.flags || []).some(cf => /modelled roi -/.test(cf.toLowerCase()) && c.action_id === d.recommended_action_id)));
  const concern = (d.flags || []).filter(f => f.startsWith("Agent concern"));
  const posterId = Object.keys(d.poster_urls || {})[0];
  const posterUrl = posterId ? d.poster_urls[posterId] : null;

  const flagsHtml = (d.flags || []).map(f => `<span class="flag ${f.startsWith("Agent concern") ? "concern" : ""}">${f}</span>`).join("");
  const candHtml = (d.candidates || []).map(c => `
    <div class="cand ${c.ok ? "" : "notok"}">
      <b>${c.action_id} ${c.name}</b> — ${inr(c.cost_inr)} — ${c.ok ? "passed checks" : "blocked"}
      ${c.action_id === d.recommended_action_id ? " <i>(recommended)</i>" : ""}
      ${c.expected_return ? `<div class="muted">Expected return (modelled estimate): Rs ${c.expected_return.net_profit_inr ?? "-"} net, ${c.expected_return.roi_pct ?? "-"}% ROI</div>` : ""}
      ${(c.blocks || []).map(b => `<div class="flag">${b}</div>`).join("")}
    </div>`).join("");
  const draftHtml = d.draft ? `
    <h4>Draft (${d.draft.status})</h4>
    ${Object.entries(d.draft.copy || {}).map(([ch, txt]) => `<div class="copy-line"><b>${ch}:</b> ${txt}</div>`).join("") || '<p class="muted">No copy yet.</p>'}
    <p class="muted">Written by: ${d.draft.written_by || "-"}; reviewed by: ${d.draft.reviewed_by || "-"}</p>
    ${(d.draft.findings || []).map(f => `<div class="flag">${f}</div>`).join("")}` : "";

  const canApprove = d.status === "pending_approval" && roleRank(CLAIMS["custom:role"]) >= roleRank(d.approval_tier);
  const editOptions = (d.candidates || []).filter(c => c.ok && c.action_id !== "A00" && c.action_id !== d.recommended_action_id)
    .map(c => `<option value="${c.action_id}">${c.action_id} ${c.name}</option>`).join("");

  el.innerHTML = `
    <button class="btn close" onclick="closeCard()">Close</button>
    <h2>${d.offer_id} — ${d.brand}</h2>
    <span class="badge ${d.status}">${d.status}</span>
    ${negRoi ? '<span class="flag negroi">Negative modelled ROI on the recommended action</span>' : ""}
    ${concern.map(c => `<span class="flag concern">${c}</span>`).join("")}

    <section>
      <h4>What happened</h4>
      <p>${d.summary}</p>
      ${posterUrl ? `<img id="poster" src="${posterUrl}" alt="poster ${posterId}" />` : ""}
      <p class="muted">Evidence: tier ${d.evidence?.tier}, ${d.evidence?.n_channels} channel(s): ${(d.evidence?.channels || []).join(", ")}</p>
      <p class="muted">Offer dates: ${d.offer_dates?.start || "-"} to ${d.offer_dates?.end || "-"}</p>
    </section>

    <section>
      <h4>What we recommend</h4>
      <p><b>${d.trigger_name}</b> (${d.trigger_id_final || d.trigger_id}) -> <b>${d.recommended_action_name}</b></p>
      <p>${d.justification || ""} <span class="muted">(${d.justification_source})</span></p>
      <p class="muted">Audience: ${d.audience?.basis || "-"}</p>
      <p class="muted">Proposed start: ${d.proposed_start || "-"}</p>
      ${d.covered_by ? `<p class="muted">Covered by: ${d.covered_by}</p>` : ""}
    </section>

    <section><h4>Options considered</h4>${candHtml}</section>

    ${draftHtml ? `<section>${draftHtml}</section>` : ""}

    <section>
      <h4>Sign-off</h4>
      <p class="muted">Approval tier: ${d.approval_tier || "-"} | Confidence: ${d.confidence || "-"}</p>
      ${flagsHtml}
      ${d.status === "pending_approval" ? `
        <textarea id="reason" placeholder="Reason (required)"></textarea>
        <select id="edit-action"><option value="">-- choose an alternative to switch to (for Edit) --</option>${editOptions}</select>
        <div style="display:flex; gap:8px; margin-top:6px">
          <button class="btn primary" ${canApprove ? "" : "disabled"} onclick="act('${d.offer_id}','approve')">Approve</button>
          <button class="btn" ${canApprove ? "" : "disabled"} onclick="act('${d.offer_id}','edit')">Edit</button>
          <button class="btn danger" onclick="act('${d.offer_id}','reject')">Reject</button>
        </div>
        ${canApprove ? "" : `<p class="err">Your role (${CLAIMS["custom:role"]}) is below the required tier; the server would refuse this too.</p>`}
        <div id="act-err" class="err"></div>` : `<p class="muted">Already decided: ${d.approval?.outcome || "-"} by ${d.approval?.approver || "-"} (${d.approval?.role || "-"}).</p>`}
    </section>
  `;
  document.getElementById("overlay").style.display = "block";
  el.style.display = "block";
}

async function act(offerId, outcome) {
  const reason = document.getElementById("reason").value.trim();
  const action_id = document.getElementById("edit-action").value;
  document.getElementById("act-err").textContent = "";
  try {
    await api(`/decisions/${offerId}/approval`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome, reason, action_id: action_id || undefined }) });
    closeCard();
    await refreshAll();
  } catch (e) {
    document.getElementById("act-err").textContent = e.message;
  }
}
