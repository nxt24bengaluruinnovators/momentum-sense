// Vanilla JS, no build step. Talks to: (1) Cognito directly for sign-in (USER_PASSWORD_AUTH, a public
// app client, no client secret), (2) the inbox API (API Gateway -> ms-inbox-api Lambda -> State/approve()).
//
// Every value rendered below can originate from someone other than the signed-in user: an approval
// reason typed by a lower-role approver, or an offer summary/justification/draft copy that ultimately
// comes from a competitor's own message text via the model. None of it is trusted. `esc()` escapes it
// for use inside innerHTML, and buttons are wired with addEventListener + closures (never a
// string-interpolated onclick="...") so a value can never break out of an attribute either.
const CFG = window.MS_CONFIG;
let TOKEN = null, REFRESH_TOKEN = null, CLAIMS = null, ROLES = [], SIGNER_ROLES = [];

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

let SUMMARY = null, FEED = [], SORT = { key: null, dir: -1 };
const OPEN = ["pending_approval", "needs_review"];
const STATUS_LABELS = { pending_approval: "Pending approval", needs_review: "Needs review", approved: "Approved", rejected: "Rejected", logged: "Logged, no action" };
const CONFIDENCE_PARTS = { evidence: "Evidence", trigger_fit: "Trigger fit", relevance: "Relevance", track_record: "Track record", expected_return: "Expected return" };
const FILTER_IDS = ["f-search", "f-status", "f-brand", "f-geo", "f-date", "f-relevance", "f-tier"];

function statusLabel(s) { return STATUS_LABELS[s] || s; }
function shortDate(iso) { return iso ? new Date(iso.slice(0, 10) + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "-"; }
function confidenceLevel(score) { return score <= 39 ? "Low" : score <= 69 ? "Medium" : "High"; }

function confidenceText(score) {
  return score === null || score === undefined ? "-" : `${score} / 100 (${confidenceLevel(score)})`;
}

// score is a number worked out by the server; Number() keeps anything else out of the style attribute
function confidenceHtml(score) {
  if (score === null || score === undefined) return '<span class="muted">-</span>';
  const n = Math.max(0, Math.min(100, Number(score) || 0)), level = confidenceLevel(n);
  return `<div class="conf ${level}"><span class="bar"><i style="width:${n}%"></i></span><b>${n}</b><span class="lvl">${level}</span></div>`;
}

function confidencePartsHtml(detail) {
  if (!detail) return "";
  const parts = Object.entries(detail.parts || {}).map(([k, v]) => {
    const pct = Math.round(Math.max(0, Math.min(1, Number(v) || 0)) * 100);
    return `<div class="part"><span class="bar"><i style="width:${pct}%"></i></span>${esc(CONFIDENCE_PARTS[k] || k)} ${pct}%</div>`;
  }).join("");
  const capped = detail.before_cap > detail.score
    ? `<p class="muted">Would be ${esc(detail.before_cap)}; held at the ${esc(detail.r11_cap)} level because the action has few past plays (R11).</p>` : "";
  return `<div class="parts">${parts}</div>${capped}`;
}

function roiHtml(pct) {
  return pct === null || pct === undefined ? '<span class="muted">-</span>' : `<span class="${pct < 0 ? "neg" : "pos"}">${esc(pct)}%</span>`;
}

async function refreshAll() {
  SUMMARY = await api("/summary");
  ROLES = SUMMARY.roles;
  SIGNER_ROLES = SUMMARY.signer_roles || [];
  document.getElementById("hdr-asof").textContent = `As of ${shortDate(SUMMARY.as_of)}`;
  const next = SUMMARY.next_calendar_rule;
  document.getElementById("hdr-rule").textContent = next ? `Next calendar rule: ${next.name} (${shortDate(next.start)})` : "";
  await loadFeed();
}

async function loadFeed() {
  FEED = await api("/decisions");
  renderTiles();
  fillFilters();
  renderFeed();
}

function renderTiles() {
  const open = FEED.filter(d => OPEN.includes(d.status));
  const cost = open.reduce((sum, d) => sum + (d.cost_inr || 0), 0);
  const overdue = (SUMMARY.overdue || []).length, waiting = (SUMMARY.waiting_on_signoffs || []).length;
  const budget = Object.entries(SUMMARY.budget_remaining_inr || {});
  const month = m => new Date(m + "-01T00:00:00").toLocaleDateString("en-GB", { month: "short", year: "numeric" });
  const tiles = [
    { label: "Waiting for approval", value: open.length, note: waiting ? `${waiting} waiting on other sign-offs` : "none waiting on other sign-offs" },
    { label: "Cost of pending plays", value: inr(cost), note: "if every pending play is approved" },
    ...budget.slice(0, 2).map(([m, v]) => ({ label: `Budget left, ${month(m)}`, value: inr(v), note: "reactive play budget" })),
    { label: "Overdue", value: overdue, note: overdue ? "approval or sign-off is late" : "nothing is late", alert: overdue > 0 },
    { label: "Logged, no action", value: FEED.filter(d => d.status === "logged").length, note: `of ${FEED.length} offers seen` },
  ];
  document.getElementById("tiles").innerHTML = tiles.map(t => `
    <div class="tile ${t.alert ? "alert" : ""}"><div class="label">${esc(t.label)}</div><div class="value">${esc(t.value)}</div><div class="note">${esc(t.note)}</div></div>`).join("");
}

// Options come from the rows on the page, so a filter never offers a value that matches nothing.
function fillFilters() {
  const uniq = values => [...new Set(values.filter(Boolean))].sort();
  const options = (id, groups) => {
    const el = document.getElementById(id), was = el.value;
    el.innerHTML = groups.map(g => {
      const opts = g.items.map(([value, label]) => `<option value="${esc(value)}">${esc(label)}</option>`).join("");
      return g.label ? `<optgroup label="${esc(g.label)}">${opts}</optgroup>` : opts;
    }).join("");
    el.value = [...el.options].some(o => o.value === was) ? was : "";
  };
  const same = values => values.map(v => [v, v]);
  options("f-status", [{ items: [["", "All statuses"], ["open", "Waiting for a person"], ...uniq(FEED.map(d => d.status)).map(s => [s, statusLabel(s)])] }]);
  options("f-brand", [{ items: [["", "All competitors"], ...same(uniq(FEED.map(d => d.brand)))] }]);
  options("f-geo", [{ items: [["", "Anywhere"]] },
    { label: "Region", items: uniq(FEED.flatMap(d => d.regions || [])).map(r => ["region:" + r, r]) },
    { label: "Metro", items: uniq(FEED.flatMap(d => d.metros || [])).map(m => ["metro:" + m, m]) }]);
  options("f-date", [{ items: [["", "Any date"], ["7", "Next 7 days"], ["30", "Next 30 days"], ["this", "This month"], ["next", "Next month"]] }]);
  options("f-relevance", [{ items: [["", "Any relevance"], ["high", "High"], ["medium", "Medium"], ["low", "Low"], ["not-low", "High and medium"]] }]);
  options("f-tier", [{ items: [["", "Any approver"], ["mine", "What I can decide"], ...same(uniq(FEED.map(d => d.approval_tier)))] }]);
}

// Dates are compared as YYYY-MM-DD text against the server's business date, so the browser's clock and time zone play no part.
function inDateRange(d, range) {
  if (!range) return true;
  const start = (d.proposed_start || "").slice(0, 10), today = SUMMARY.as_of.slice(0, 10);
  if (!start) return false;
  const plusDays = n => { const t = new Date(today + "T00:00:00Z"); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
  const monthOf = n => { const t = new Date(today.slice(0, 7) + "-01T00:00:00Z"); t.setUTCMonth(t.getUTCMonth() + n); return t.toISOString().slice(0, 7); };
  if (range === "this") return start.slice(0, 7) === monthOf(0);
  if (range === "next") return start.slice(0, 7) === monthOf(1);
  return start >= today && start <= plusDays(Number(range));
}

function matches(d, f) {
  const text = [d.offer_id, d.brand, d.recommended_action_name, d.summary, d.trigger_name].join(" ").toLowerCase();
  const [geoKind, geoName] = f.geo ? [f.geo.slice(0, f.geo.indexOf(":")), f.geo.slice(f.geo.indexOf(":") + 1)] : [];
  const myRank = roleRank(CLAIMS["custom:role"]);
  return (!f.search || text.includes(f.search))
    && (!f.status || (f.status === "open" ? OPEN.includes(d.status) : d.status === f.status))
    && (!f.brand || d.brand === f.brand)
    && (!f.geo || ((geoKind === "region" ? d.regions : d.metros) || []).includes(geoName))
    && inDateRange(d, f.date)
    && (!f.relevance || (f.relevance === "not-low" ? ["high", "medium"].includes(d.relevance) : d.relevance === f.relevance))
    && (!f.tier || (f.tier === "mine" ? d.status === "pending_approval" && myRank >= 0 && myRank >= roleRank(d.approval_tier) : d.approval_tier === f.tier));
}

function renderFeed() {
  const value = id => document.getElementById(id).value;
  const f = { search: value("f-search").trim().toLowerCase(), status: value("f-status"), brand: value("f-brand"), geo: value("f-geo"),
              date: value("f-date"), relevance: value("f-relevance"), tier: value("f-tier") };
  FILTER_IDS.forEach(id => document.getElementById(id).classList.toggle("active-filter", !!value(id).trim()));
  let rows = FEED.filter(d => matches(d, f));
  if (SORT.key) {                                        // rows with no value go last whichever way the column is sorted
    const v = d => d[SORT.key];
    rows = rows.slice().sort((x, y) => (v(x) == null) - (v(y) == null) || SORT.dir * ((v(x) ?? 0) - (v(y) ?? 0)));
  }
  document.querySelectorAll("th.sortable").forEach(th => {
    th.textContent = th.textContent.replace(/ [▲▼]$/, "") + (th.dataset.sort === SORT.key ? (SORT.dir < 0 ? " ▼" : " ▲") : "");
  });
  const filtered = rows.length !== FEED.length;
  document.getElementById("feed-count").textContent = `${filtered ? `${rows.length} of ${FEED.length}` : FEED.length} offers. `
    + (SORT.key ? "Sorted by the column you chose." : "Waiting for approval first, highest confidence first; then the rest, newest first.");
  document.getElementById("f-clear").style.display = FILTER_IDS.some(id => value(id).trim()) || SORT.key ? "" : "none";
  document.getElementById("feed-empty").style.display = rows.length ? "none" : "block";

  const body = document.getElementById("feed-body");
  body.innerHTML = "";
  for (const d of rows) {
    const metros = d.metros || [];
    const where = metros.length ? metros.slice(0, 2).join(", ") + (metros.length > 2 ? ` +${metros.length - 2}` : "") : "-";
    const tr = document.createElement("tr");
    tr.className = "row";
    tr.tabIndex = 0;
    tr.addEventListener("click", () => openCard(d.offer_id));
    tr.addEventListener("keydown", e => { if (e.key === "Enter") openCard(d.offer_id); });
    tr.innerHTML = `
      <td><b>${esc(d.brand)}</b><div class="sub">${esc(d.offer_id)}${d.trigger_name ? ` · ${esc(d.trigger_name)}` : ""}</div></td>
      <td><span class="badge ${esc(d.status)}">${esc(statusLabel(d.status))}</span></td>
      <td>${esc(d.recommended_action_name || "-")}${d.proposed_start ? `<div class="sub">from ${esc(shortDate(d.proposed_start))}</div>` : ""}</td>
      <td title="${esc(metros.join(", "))}">${esc(where)}${(d.regions || []).length ? `<div class="sub">${esc(d.regions.join(", "))}</div>` : ""}</td>
      <td>${d.relevance ? `<span class="pill ${esc(d.relevance)}">${esc(d.relevance)}</span>` : '<span class="muted">-</span>'}</td>
      <td class="num">${d.cost_inr ? esc(inr(d.cost_inr)) : '<span class="muted">-</span>'}</td>
      <td class="num" title="${d.net_profit_inr == null ? "" : esc(`Modelled estimate: ${inr(d.net_profit_inr)} net inside the play's own window`)}">${roiHtml(d.roi_pct)}</td>
      <td>${esc(d.approval_tier || "-")}</td>
      <td>${confidenceHtml(d.confidence_score)}</td>`;
    body.appendChild(tr);
  }
}

function clearFilters() {
  FILTER_IDS.forEach(id => { document.getElementById(id).value = ""; });
  SORT = { key: null, dir: -1 };
  renderFeed();
}

function sortBy(key) {
  SORT = SORT.key !== key ? { key, dir: -1 } : SORT.dir < 0 ? { key, dir: 1 } : { key: null, dir: -1 };   // high first, low first, then back to the ranking
  renderFeed();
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

async function loadDirectory() {
  const rows = await api("/directory");
  const body = document.getElementById("directory-body");
  body.innerHTML = "";
  for (const r of rows.slice().sort((a, b) => a.team.localeCompare(b.team))) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td></td><td></td><td></td><td></td><td></td>`;
    const cells = tr.children;
    cells[0].textContent = r.team || "";
    cells[1].textContent = r.role || "";
    cells[2].textContent = r.party || "-";
    cells[3].textContent = r.person || "";
    cells[4].textContent = r.username || "";
    body.appendChild(tr);
  }
}

function showTab(name) {
  document.getElementById("tab-feed").classList.toggle("active", name === "feed");
  document.getElementById("tab-log").classList.toggle("active", name === "log");
  document.getElementById("tab-directory").classList.toggle("active", name === "directory");
  document.getElementById("view-feed").style.display = name === "feed" ? "block" : "none";
  document.getElementById("view-log").style.display = name === "log" ? "block" : "none";
  document.getElementById("view-directory").style.display = name === "directory" ? "block" : "none";
  if (name === "log") loadLog();
  if (name === "directory") loadDirectory();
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

  const chosen = (d.candidates || []).find(c => c.action_id === d.recommended_action_id) || {};
  const flagsHtml = (d.flags || []).map(f => `<span class="flag ${f.startsWith("Agent concern") ? "concern" : ""}">${esc(f)}</span>`).join("");
  const candHtml = (d.candidates || []).map(c => `
    <div class="cand ${c.ok ? "" : "notok"} ${c.action_id === d.recommended_action_id ? "chosen" : ""}">
      <div class="head">
        <b>${esc(c.action_id)} ${esc(c.name)}</b>
        ${c.action_id === d.recommended_action_id ? '<span class="pill high">Recommended</span>' : ""}
        <span class="pill ${c.ok ? "" : "medium"}">${c.ok ? "Passed checks" : "Blocked"}</span>
        <span class="fill"></span>
        <span>${esc(inr(c.cost_inr ?? c.cost?.total_inr))}</span>
      </div>
      ${c.confidence_score != null ? `<div style="margin-top:6px">${confidenceHtml(c.confidence_score)}</div>${confidencePartsHtml(c.confidence_detail)}` : ""}
      ${c.expected_return?.roi_pct != null ? `<div class="muted" style="margin-top:6px">Expected return (modelled estimate): ${esc(inr(c.expected_return.net_profit_inr))} net, ${esc(c.expected_return.roi_pct)}% ROI</div>` : ""}
      ${(c.required_signoffs || []).length ? `<div class="muted">Needs sign-off from: ${esc(c.required_signoffs.map(s => s.party).join(", "))}</div>` : ""}
      ${(c.blocks || []).map(b => `<div class="flag">${esc(b)}</div>`).join("")}
    </div>`).join("");

  // Sign-offs by other parties, and soft rules the approver must accept by name. The server enforces both;
  // the page only shows them and disables Approve until they are in place.
  const myRole = CLAIMS["custom:role"];
  const open = d.status === "pending_approval" || d.status === "needs_review";
  const signoffs = d.signoffs || [];
  const unsigned = signoffs.filter(s => s.status !== "signed");
  const signoffHtml = signoffs.map((s, i) => {
    const mine = open && s.status !== "signed" && (s.signed_by_roles || []).includes(myRole);
    const late = (d.overdue_signoffs || []).includes(s.id);
    return `
    <div class="cand ${s.status === "signed" ? "" : "notok"}">
      <b>${esc(s.party)}</b> (${esc(s.rule)}) — ${esc(s.status)}${late ? " — <b>overdue</b>" : ""}
      <div class="muted">${esc(s.reason)}${s.due_at ? ` Due ${esc(s.due_at.replace("T", " ").slice(0, 16))}.` : ""}</div>
      ${s.by ? `<div class="muted">By ${esc(s.by)} (${esc(s.role)}): ${esc(s.note)}</div>` : ""}
      ${mine ? `
        <textarea id="so-note-${i}" placeholder="Note (required)"></textarea>
        ${s.id === "template_registration" ? `
          <input id="so-dlt-${i}" placeholder="DLT template id (SMS)" />
          <input id="so-wa-${i}" placeholder="WhatsApp template name" />` : ""}
        <div class="actions">
          <button class="btn primary" id="so-sign-${i}">Sign</button>
          <button class="btn danger" id="so-decline-${i}">Decline</button>
        </div>` : ""}
    </div>`;
  }).join("");
  const ackHtml = (d.acknowledge || []).map((a, i) => `
    <label class="copy-line"><input type="checkbox" class="ack" id="ack-${i}" value="${esc(a.rule)}" /> I accept: ${esc(a.text)}</label>`).join("");
  const draftHtml = d.draft ? `
    <h4>Draft (${esc(d.draft.status)})</h4>
    ${Object.entries(d.draft.copy || {}).map(([ch, txt]) => `<div class="copy-line"><b>${esc(ch)}:</b> ${esc(txt)}</div>`).join("") || '<p class="muted">No copy yet.</p>'}
    <p class="muted">Written by: ${esc(d.draft.written_by || "-")}; reviewed by: ${esc(d.draft.reviewed_by || "-")}</p>
    ${(d.draft.findings || []).map(f => `<div class="flag">${esc(f)}</div>`).join("")}` : "";

  const roleOk = d.status === "pending_approval" && roleRank(myRole) >= 0 && roleRank(myRole) >= roleRank(d.approval_tier);
  const canApprove = roleOk && unsigned.length === 0;
  const editOptions = (d.candidates || []).filter(c => c.ok && c.action_id !== "A00" && c.action_id !== d.recommended_action_id)
    .map(c => `<option value="${esc(c.action_id)}">${esc(c.action_id)} ${esc(c.name)}</option>`).join("");

  el.innerHTML = `
    <button class="btn close" id="btn-close">Close</button>
    <h2>${esc(d.offer_id)} — ${esc(d.brand)}</h2>
    <span class="badge ${esc(d.status)}">${esc(statusLabel(d.status))}</span>
    <div class="facts">
      <div class="fact"><div class="label">Recommendation</div><div class="value">${esc(d.recommended_action_name || "-")}</div></div>
      <div class="fact"><div class="label">Cost</div><div class="value">${esc(d.cost_inr ? inr(d.cost_inr) : "-")}</div></div>
      <div class="fact"><div class="label">Modelled ROI</div><div class="value">${roiHtml(chosen.expected_return?.roi_pct)}</div></div>
      <div class="fact"><div class="label">Confidence</div><div class="value">${esc(confidenceText(d.confidence_score))}</div></div>
      <div class="fact"><div class="label">Proposed start</div><div class="value">${esc(d.proposed_start ? d.proposed_start.replace("T", " ").slice(0, 16) : "-")}</div></div>
      <div class="fact"><div class="label">Approver</div><div class="value">${esc(d.approval_tier || "-")}</div></div>
    </div>
    ${d.overdue ? `<span class="flag negroi">Approval overdue${d.escalate_to ? `; escalate to ${esc(d.escalate_to)}` : ""}</span>` : ""}
    ${negRoi ? '<span class="flag negroi">Negative modelled ROI on the recommended action</span>' : ""}
    ${concern.map(c => `<span class="flag concern">${esc(c)}</span>`).join("")}

    <section>
      <h4>What happened</h4>
      <p>${esc(d.summary)}</p>
      ${posterUrl ? `<img id="poster" src="${esc(posterUrl)}" alt="poster ${esc(posterId)}" />` : ""}
      <p class="muted">Evidence: tier ${esc(d.evidence?.tier)}, ${esc(d.evidence?.n_channels)} channel(s): ${esc((d.evidence?.channels || []).join(", "))}</p>
      <p class="muted">Relevance: ${d.relevance?.level ? `<span class="pill ${esc(d.relevance.level)}">${esc(d.relevance.level)}</span>` : "-"} ${esc(d.relevance?.reason || "")}</p>
      <p class="muted">Where: ${esc((d.metros || []).join(", ") || "-")}</p>
      <p class="muted">Offer dates: ${esc(d.offer_dates?.start || "-")} to ${esc(d.offer_dates?.end || "-")}</p>
    </section>

    <section>
      <h4>What we recommend</h4>
      <p><b>${esc(d.trigger_name)}</b> (${esc(d.trigger_id_final || d.trigger_id)}) → <b>${esc(d.recommended_action_name)}</b></p>
      <p>${esc(d.justification || "")} <span class="muted">(${esc(d.justification_source)})</span></p>
      <p class="muted">Audience: ${esc(d.audience?.basis || "-")}</p>
      ${d.covered_by ? `<p class="muted">Covered by: ${esc(d.covered_by.name || d.covered_by.campaign_id)} (${esc(d.covered_by.start)} to ${esc(d.covered_by.end)})</p>` : ""}
    </section>

    <section><h4>Options considered</h4>${candHtml}</section>

    ${draftHtml ? `<section>${draftHtml}</section>` : ""}

    <section>
      <h4>Sign-off</h4>
      <p class="muted">Approval tier: ${esc(d.approval_tier || "-")}${d.confidence ? ` | Confidence cap from past plays (R11): ${esc(d.confidence)}` : ""}${d.approval_due_at ? ` | Due ${esc(d.approval_due_at.replace("T", " ").slice(0, 16))}` : ""}</p>
      ${flagsHtml}
      ${signoffs.length ? `<h4>Sign-offs by other parties</h4>${signoffHtml}<div id="so-err" class="err"></div>` : ""}
      ${d.status === "pending_approval" && ackHtml ? `<h4>Soft rules to accept before approving</h4>${ackHtml}` : ""}
      ${d.status === "pending_approval" ? `
        <textarea id="reason" placeholder="Reason (required)"></textarea>
        <select id="edit-action"><option value="">-- choose an alternative to switch to (for Edit) --</option>${editOptions}</select>
        <div class="actions">
          <button class="btn primary" id="btn-approve" ${canApprove ? "" : "disabled"}>Approve</button>
          <button class="btn" id="btn-edit" ${roleOk ? "" : "disabled"}>Edit</button>
          <button class="btn danger" id="btn-reject" ${roleOk ? "" : "disabled"}>Reject</button>
        </div>
        ${roleOk ? "" : `<p class="err">Your role (${esc(myRole)}) cannot decide this play; it needs ${esc(d.approval_tier)} or above. The server applies that rule (R01) to approve, edit and reject alike.</p>`}
        ${roleOk && unsigned.length ? `<p class="err">Waiting on sign-off from: ${esc(unsigned.map(s => s.party).join(", "))}. You can still reject.</p>` : ""}
        <div id="act-err" class="err"></div>` : `<p class="muted">Already decided: ${esc(d.approval?.outcome || "-")} by ${esc(d.approval?.approver || "-")} (${esc(d.approval?.role || "-")}).</p>`}
    </section>
  `;
  document.getElementById("btn-close").addEventListener("click", closeCard);
  document.getElementById("btn-approve")?.addEventListener("click", () => act(d.offer_id, "approve"));
  document.getElementById("btn-edit")?.addEventListener("click", () => act(d.offer_id, "edit"));
  document.getElementById("btn-reject")?.addEventListener("click", () => act(d.offer_id, "reject"));
  signoffs.forEach((s, i) => {
    document.getElementById(`so-sign-${i}`)?.addEventListener("click", () => signOff(d.offer_id, s.id, i, "sign"));
    document.getElementById(`so-decline-${i}`)?.addEventListener("click", () => signOff(d.offer_id, s.id, i, "decline"));
  });
  document.getElementById("overlay").style.display = "block";
  el.style.display = "block";
}

async function signOff(offerId, signoffId, i, outcome) {
  const note = document.getElementById(`so-note-${i}`).value.trim();
  const details = {};
  const dlt = document.getElementById(`so-dlt-${i}`)?.value.trim();
  const wa = document.getElementById(`so-wa-${i}`)?.value.trim();
  if (dlt) details.dlt_template_id = dlt;
  if (wa) details.whatsapp_template = wa;
  document.getElementById("so-err").textContent = "";
  try {
    await api(`/decisions/${encodeURIComponent(offerId)}/signoffs/${encodeURIComponent(signoffId)}`, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ outcome, note, details }) });
    await openCard(offerId);
  } catch (e) {
    document.getElementById("so-err").textContent = e.message;
  }
}

async function act(offerId, outcome) {
  const reason = document.getElementById("reason").value.trim();
  const action_id = document.getElementById("edit-action").value;
  const acknowledged = Array.from(document.querySelectorAll("input.ack:checked")).map(el => el.value);
  document.getElementById("act-err").textContent = "";
  try {
    await api(`/decisions/${encodeURIComponent(offerId)}/approval`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome, reason, action_id: action_id || undefined, acknowledged }) });
    closeCard();
    await refreshAll();
  } catch (e) {
    document.getElementById("act-err").textContent = e.message;
  }
}

document.getElementById("tab-feed").addEventListener("click", () => showTab("feed"));
document.getElementById("tab-log").addEventListener("click", () => showTab("log"));
document.getElementById("tab-directory").addEventListener("click", () => showTab("directory"));
document.getElementById("replay-btn")?.addEventListener("click", replay);
document.getElementById("login-btn")?.addEventListener("click", login);
document.getElementById("logout-btn")?.addEventListener("click", logout);
document.getElementById("overlay").addEventListener("click", closeCard);
document.addEventListener("keydown", e => { if (e.key === "Escape") closeCard(); });
FILTER_IDS.forEach(id => document.getElementById(id).addEventListener("input", renderFeed));
document.getElementById("f-clear").addEventListener("click", clearFilters);
document.querySelectorAll("th.sortable").forEach(th => th.addEventListener("click", () => sortBy(th.dataset.sort)));
document.getElementById("password").addEventListener("keydown", e => { if (e.key === "Enter") login(); });
