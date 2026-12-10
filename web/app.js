// Vanilla JS, no build step. Talks to: (1) Cognito directly for sign-in (USER_PASSWORD_AUTH, a public
// app client, no client secret), (2) the inbox API (API Gateway -> ms-inbox-api Lambda -> State/approve()).
//
// Every value rendered below can originate from someone other than the signed-in user: an approval
// reason typed by a lower-role approver, or an offer summary/justification/draft copy that ultimately
// comes from a competitor's own message text via the model. None of it is trusted. `esc()` escapes it
// for use inside innerHTML, and buttons are wired with addEventListener + closures (never a
// string-interpolated onclick="...") so a value can never break out of an attribute either.
const CFG = window.MS_CONFIG;
let TOKEN = null, REFRESH_TOKEN = null, CLAIMS = null, ROLES = [];

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function b64urlDecode(s) {
  return JSON.parse(atob(s.replace(/-/g, "+").replace(/_/g, "/")));
}

async function cognito(action, body) {
  const r = await fetch(`https://cognito-idp.${CFG.cognitoRegion}.amazonaws.com/`, {
    method: "POST",
    headers: { "Content-Type": "application/x-amz-json-1.1", "X-Amz-Target": `AWSCognitoIdentityProviderService.${action}` },
    body: JSON.stringify(body),
  });
  const j = await r.json();
  if (!r.ok) throw new Error(j.message || j.__type || "sign-in failed");
  return j;
}

function setSession(result) {
  TOKEN = result.IdToken;
  REFRESH_TOKEN = result.RefreshToken || REFRESH_TOKEN;
  CLAIMS = b64urlDecode(TOKEN.split(".")[1]);
}

async function login() {
  const username = document.getElementById("username").value.trim();
  const password = document.getElementById("password").value;
  document.getElementById("login-err").textContent = "";
  try {
    const j = await cognito("InitiateAuth", { AuthFlow: "USER_PASSWORD_AUTH", ClientId: CFG.cognitoClientId, AuthParameters: { USERNAME: username, PASSWORD: password } });
    if (j.ChallengeName) {
      throw new Error(`sign-in needs an extra step (${j.ChallengeName}); ask an admin to complete it first`);
    }
    setSession(j.AuthenticationResult);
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
  TOKEN = null; REFRESH_TOKEN = null; CLAIMS = null;
  document.getElementById("login").style.display = "block";
  document.getElementById("hdr").style.display = "none";
  document.getElementById("main").style.display = "none";
}

async function refreshSession() {
  if (!REFRESH_TOKEN) return false;
  try {
    const j = await cognito("InitiateAuth", { AuthFlow: "REFRESH_TOKEN_AUTH", ClientId: CFG.cognitoClientId, AuthParameters: { REFRESH_TOKEN: REFRESH_TOKEN } });
    setSession(j.AuthenticationResult);
    return true;
  } catch (e) {
    return false;
  }
}

async function api(path, opts = {}) {
  const doFetch = () => fetch(CFG.apiBase + path, { ...opts, headers: { ...(opts.headers || {}), Authorization: `Bearer ${TOKEN}` } });
  let r = await doFetch();
  if (r.status === 401 && (await refreshSession())) r = await doFetch();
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
    tr.addEventListener("click", () => openCard(d.offer_id));
    tr.innerHTML = `<td></td><td></td><td><span class="badge"></span></td><td></td><td></td><td></td>`;
    const cells = tr.children;
    cells[0].textContent = d.offer_id;
    cells[1].textContent = d.brand;
    const badge = cells[2].firstChild;
    badge.className = `badge ${d.status}`;
    badge.textContent = d.status;
    cells[3].textContent = d.recommended_action_name || "-";
    cells[4].textContent = inr(d.cost_inr);
    cells[5].textContent = d.approval_tier || "-";
    body.appendChild(tr);
  }
}

async function loadLog() {
  const rows = await api("/log");
  const body = document.getElementById("log-body");
  body.innerHTML = "";
  for (const e of rows.slice().reverse()) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td></td><td></td><td></td><td></td><td></td>`;
    const cells = tr.children;
    cells[0].textContent = (e.at || "").replace("T", " ").slice(0, 19);
    cells[1].textContent = e.event;
    cells[2].textContent = e.offer_id || "";
    cells[3].textContent = e.result || "";
    cells[4].textContent = e.detail || e.reason || "";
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

let REPLAYING = false;

async function replay() {
  if (REPLAYING) return;
  REPLAYING = true;
  try {
    const r = await api("/replay", { method: "POST" });
    alert(r.offers && r.offers.length ? `Replay started on ${r.offers.length} offer(s). It can take a few minutes; refresh the feed to see new decisions.`
                                      : "Replay started. Nothing new to replay right now.");
  } catch (e) {
    alert(`Replay did not start: ${e.message}`);
  } finally {
    REPLAYING = false;
  }
}

function roleRank(role) { return ROLES.indexOf(role); }

function closeCard() {
  document.getElementById("overlay").style.display = "none";
  document.getElementById("card").style.display = "none";
}

async function openCard(offerId) {
  const d = await api(`/decisions/${encodeURIComponent(offerId)}`);
  const el = document.getElementById("card");
  const negRoi = (d.flags || []).some(f => /modelled roi -/.test(f.toLowerCase()) || (d.candidates || []).some(c => (c.flags || []).some(cf => /modelled roi -/.test(cf.toLowerCase()) && c.action_id === d.recommended_action_id)));
  const concern = (d.flags || []).filter(f => f.startsWith("Agent concern"));
  const posterId = Object.keys(d.poster_urls || {})[0];
  const posterUrl = posterId ? d.poster_urls[posterId] : null;

  const flagsHtml = (d.flags || []).map(f => `<span class="flag ${f.startsWith("Agent concern") ? "concern" : ""}">${esc(f)}</span>`).join("");
  const candHtml = (d.candidates || []).map(c => `
    <div class="cand ${c.ok ? "" : "notok"}">
      <b>${esc(c.action_id)} ${esc(c.name)}</b> — ${inr(c.cost_inr)} — ${c.ok ? "passed checks" : "blocked"}
      ${c.action_id === d.recommended_action_id ? " <i>(recommended)</i>" : ""}
      ${c.expected_return ? `<div class="muted">Expected return (modelled estimate): Rs ${esc(c.expected_return.net_profit_inr ?? "-")} net, ${esc(c.expected_return.roi_pct ?? "-")}% ROI</div>` : ""}
      ${(c.blocks || []).map(b => `<div class="flag">${esc(b)}</div>`).join("")}
    </div>`).join("");
  const draftHtml = d.draft ? `
    <h4>Draft (${esc(d.draft.status)})</h4>
    ${Object.entries(d.draft.copy || {}).map(([ch, txt]) => `<div class="copy-line"><b>${esc(ch)}:</b> ${esc(txt)}</div>`).join("") || '<p class="muted">No copy yet.</p>'}
    <p class="muted">Written by: ${esc(d.draft.written_by || "-")}; reviewed by: ${esc(d.draft.reviewed_by || "-")}</p>
    ${(d.draft.findings || []).map(f => `<div class="flag">${esc(f)}</div>`).join("")}` : "";

  const canApprove = d.status === "pending_approval" && roleRank(CLAIMS["custom:role"]) >= roleRank(d.approval_tier);
  const editOptions = (d.candidates || []).filter(c => c.ok && c.action_id !== "A00" && c.action_id !== d.recommended_action_id)
    .map(c => `<option value="${esc(c.action_id)}">${esc(c.action_id)} ${esc(c.name)}</option>`).join("");

  el.innerHTML = `
    <button class="btn close" id="btn-close">Close</button>
    <h2>${esc(d.offer_id)} — ${esc(d.brand)}</h2>
    <span class="badge ${d.status}">${esc(d.status)}</span>
    ${negRoi ? '<span class="flag negroi">Negative modelled ROI on the recommended action</span>' : ""}
    ${concern.map(c => `<span class="flag concern">${esc(c)}</span>`).join("")}

    <section>
      <h4>What happened</h4>
      <p>${esc(d.summary)}</p>
      ${posterUrl ? `<img id="poster" src="${esc(posterUrl)}" alt="poster ${esc(posterId)}" />` : ""}
      <p class="muted">Evidence: tier ${esc(d.evidence?.tier)}, ${esc(d.evidence?.n_channels)} channel(s): ${esc((d.evidence?.channels || []).join(", "))}</p>
      <p class="muted">Offer dates: ${esc(d.offer_dates?.start || "-")} to ${esc(d.offer_dates?.end || "-")}</p>
    </section>

    <section>
      <h4>What we recommend</h4>
      <p><b>${esc(d.trigger_name)}</b> (${esc(d.trigger_id_final || d.trigger_id)}) -> <b>${esc(d.recommended_action_name)}</b></p>
      <p>${esc(d.justification || "")} <span class="muted">(${esc(d.justification_source)})</span></p>
      <p class="muted">Audience: ${esc(d.audience?.basis || "-")}</p>
      <p class="muted">Proposed start: ${esc(d.proposed_start || "-")}</p>
      ${d.covered_by ? `<p class="muted">Covered by: ${esc(d.covered_by)}</p>` : ""}
    </section>

    <section><h4>Options considered</h4>${candHtml}</section>

    ${draftHtml ? `<section>${draftHtml}</section>` : ""}

    <section>
      <h4>Sign-off</h4>
      <p class="muted">Approval tier: ${esc(d.approval_tier || "-")} | Confidence: ${esc(d.confidence || "-")}</p>
      ${flagsHtml}
      ${d.status === "pending_approval" ? `
        <textarea id="reason" placeholder="Reason (required)"></textarea>
        <select id="edit-action"><option value="">-- choose an alternative to switch to (for Edit) --</option>${editOptions}</select>
        <div style="display:flex; gap:8px; margin-top:6px">
          <button class="btn primary" id="btn-approve" ${canApprove ? "" : "disabled"}>Approve</button>
          <button class="btn" id="btn-edit" ${canApprove ? "" : "disabled"}>Edit</button>
          <button class="btn danger" id="btn-reject" ${canApprove ? "" : "disabled"}>Reject</button>
        </div>
        ${canApprove ? "" : `<p class="err">Your role (${esc(CLAIMS["custom:role"])}) is below the required tier (${esc(d.approval_tier)}); the server applies that rule (R01) to approve, edit and reject alike.</p>`}
        <div id="act-err" class="err"></div>` : `<p class="muted">Already decided: ${esc(d.approval?.outcome || "-")} by ${esc(d.approval?.approver || "-")} (${esc(d.approval?.role || "-")}).</p>`}
    </section>
  `;
  document.getElementById("btn-close").addEventListener("click", closeCard);
  document.getElementById("btn-approve")?.addEventListener("click", () => act(d.offer_id, "approve"));
  document.getElementById("btn-edit")?.addEventListener("click", () => act(d.offer_id, "edit"));
  document.getElementById("btn-reject")?.addEventListener("click", () => act(d.offer_id, "reject"));
  document.getElementById("overlay").style.display = "block";
  el.style.display = "block";
}

async function act(offerId, outcome) {
  const reason = document.getElementById("reason").value.trim();
  const action_id = document.getElementById("edit-action").value;
  document.getElementById("act-err").textContent = "";
  try {
    await api(`/decisions/${encodeURIComponent(offerId)}/approval`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome, reason, action_id: action_id || undefined }) });
    closeCard();
    await refreshAll();
  } catch (e) {
    document.getElementById("act-err").textContent = e.message;
  }
}

document.getElementById("tab-feed").addEventListener("click", () => showTab("feed"));
document.getElementById("tab-log").addEventListener("click", () => showTab("log"));
document.getElementById("replay-btn")?.addEventListener("click", replay);
document.getElementById("login-btn")?.addEventListener("click", login);
document.getElementById("logout-btn")?.addEventListener("click", logout);
document.getElementById("overlay").addEventListener("click", closeCard);
