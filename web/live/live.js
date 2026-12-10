// Local live console. Talks only to src/live_server.py on the same origin: /api/mode, /api/live/*, and
// /api/inbox/* (proxied to the unchanged inbox_api.py dev server for the effective mode).
// Every value from the server is escaped before it reaches the page; links are allowed only for http(s).
"use strict";

const ROLES = ["Loyalty Marketing Manager", "Director of Marketing", "VP Marketing and Finance"];
let MODE = null, TAB = "feed", OFFERS = {};

const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = n => (n === null || n === undefined) ? "-" : "Rs " + Number(n).toLocaleString("en-IN");
const safeUrl = u => /^https?:\/\//i.test(String(u || "")) ? String(u) : null;
const link = (u, label) => safeUrl(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(label || u)}</a>` : esc(label || "");

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", "X-Dev-Approver": $("approver").value || "Local Tester", "X-Dev-Role": $("role").value };
  const r = await fetch(path, { ...opts, headers });
  let body = {};
  try { body = await r.json(); } catch (_) { /* empty */ }
  if (!r.ok) throw new Error(body.error || `HTTP ${r.status}`);
  return body;
}

async function loadMode() {
  MODE = await api("/api/mode");
  $("mode").value = MODE.requested;
  $("effective").innerHTML = `showing <span class="badge ${MODE.effective === "replay" ? "" : "live"}">${esc(MODE.effective)}</span>`;
  const b = $("banner");
  b.style.display = MODE.banner ? "block" : "none";
  b.textContent = MODE.banner || "";
  const jb = $("jobbar");
  if (MODE.busy) { jb.style.display = "block"; jb.textContent = `Running: ${MODE.busy.kind}${MODE.busy.mode ? " on " + MODE.busy.mode : ""} since ${MODE.busy.started}…`; }
  else if (MODE.last_job && MODE.last_job.result && MODE.last_job.result.error) { jb.style.display = "block"; jb.textContent = `Last ${MODE.last_job.kind} failed: ${MODE.last_job.result.error}`; }
  else jb.style.display = "none";
  $("btn-poll").disabled = !MODE.live_enabled || !!MODE.busy;
  $("btn-agent").disabled = MODE.effective === "replay" || !!MODE.busy;
}

async function loadSummary() {
  try {
    const s = await api("/api/inbox/summary");
    $("clock").textContent = "as of " + (s.as_of || "").replace("T", " ").slice(0, 16);
    const months = Object.entries(s.budget_remaining_inr || {});
    $("budget").textContent = months.length ? `budget left ${months[0][0]}: ${inr(months[0][1])}` : "";
  } catch (e) { $("clock").textContent = ""; }
}

async function loadFeed() {
  const [rows, offers] = await Promise.all([api("/api/inbox/decisions"), api("/api/live/offers").catch(() => [])]);
  OFFERS = Object.fromEntries(offers.map(o => [o.offer_id, o]));
  const tr = rows.map(d => {
    const lo = OFFERS[d.offer_id];
    const live = d.offer_id.startsWith("LIVE-");
    return `<tr class="row" data-id="${esc(d.offer_id)}">
      <td>${esc(d.offer_id)} ${live ? '<span class="badge live">LIVE</span>' : ""}<div class="muted">${esc(lo ? lo.sources.join(", ") : "")}</div></td>
      <td>${esc(d.brand)}</td><td class="clip">${esc(d.summary || "")}</td>
      <td><span class="badge ${esc(d.status)}">${esc(d.status)}</span>${(d.flags || []).some(f => f.startsWith("Live evidence changed")) ? ' <span class="badge rejected">evidence changed</span>' : ""}</td>
      <td>${esc(d.recommended_action_name || "")}</td><td>${inr(d.cost_inr)}</td>
      <td class="muted">${esc((d.first_seen || "").replace("T", " ").slice(0, 16))}</td></tr>`;
  }).join("");
  $("view-feed").innerHTML = `<table><thead><tr><th>Offer</th><th>Brand</th><th>Summary</th><th>Status</th><th>Recommended</th><th>Cost</th><th>First seen</th></tr></thead>
    <tbody>${tr || '<tr><td colspan="7" class="muted">No decisions yet. In hybrid or live mode, poll and run the agent.</td></tr>'}</tbody></table>`;
  document.querySelectorAll("#view-feed tr.row").forEach(r => r.onclick = () => openCard(r.dataset.id));
}

async function loadSources() {
  const s = await api("/api/live/status");
  const rows = s.sources.map(x => {
    const c = x.last_counts || {};
    const state = !x.enabled ? "off" : x.ok === false ? "fail" : x.ok ? "ok" : "";
    return `<tr><td>${esc(x.source)}</td><td><span class="badge ${state}">${esc(state || "not polled")}</span></td>
      <td>${esc(x.last_poll || "-")}</td><td>${esc(c.fetched ?? "-")} / ${esc(c.new ?? "-")} / ${esc(c.duplicate ?? "-")} / ${esc(c.filtered_out ?? "-")}</td>
      <td>${esc(x.quota_used ?? "")}</td><td class="err">${esc(x.last_error || "")}</td></tr>`;
  }).join("");
  const ev = (s.events || []).map(e => `<tr><td class="muted">${esc(e.at)}</td><td>${esc(e.kind)}</td><td class="muted clip">${esc(JSON.stringify(Object.fromEntries(Object.entries(e).filter(([k]) => !["at", "kind"].includes(k)))))}</td></tr>`).join("");
  $("view-sources").innerHTML = `
    <p class="muted">LIVE_ENABLED=${esc(s.live_enabled)} · poll every ${esc(s.poll_seconds)}s · model ${s.use_model ? "on" : "off"} · auto-decide ${s.auto_decide ? "on" : "off"} · vision ${esc(s.vision_provider)} ·
      ${esc(s.items)} items · ${esc(s.offers_ready)} ready · ${esc(s.offers_quarantined)} quarantined · last poll ${esc(s.last_poll || "never")}</p>
    <table><thead><tr><th>Source</th><th>Health</th><th>Last poll</th><th>Fetched / new / dup / filtered</th><th>Quota used</th><th>Last error</th></tr></thead><tbody>${rows}</tbody></table>
    <h4>Recent events</h4><table><tbody>${ev || '<tr><td class="muted">none</td></tr>'}</tbody></table>`;
}

async function loadItems() {
  const [items, offers] = await Promise.all([api("/api/live/items"), api("/api/live/offers")]);
  const off = offers.map(o => `<tr><td>${esc(o.offer_id)}</td><td>${esc(o.brand)}</td><td><span class="badge ${esc(o.status)}">${esc(o.status)}</span>
      <div class="muted">${esc(o.quarantine_reason || "")}</div></td><td>v${esc(o.evidence_version)}</td><td>${esc(o.n_signals)}</td>
      <td>${esc(o.terms_extracted?.mechanic)}</td><td>${esc((o.metros || []).join(", ") || "unknown")}</td>
      <td>${(o.conflicts || []).map(c => `<span class="flag">${esc(c)}</span>`).join("")}</td></tr>`).join("");
  const it = items.slice().reverse().map(i => `<tr><td class="muted">${esc((i.received_at || "").replace("T", " ").slice(0, 16))}</td>
      <td>${esc(i.source)}<div class="muted">${esc(i.channel)} · tier ${esc(i.tier)}</div></td><td>${esc(i.brand || "(watch topic)")}</td>
      <td>${esc(i.language)}</td><td class="clip">${link(i.source_url, (i.subject || i.text || "").slice(0, 120))}</td><td>${esc(i.offer_id || "")}</td></tr>`).join("");
  $("view-items").innerHTML = `<h4>Live offers (including quarantined)</h4>
    <table><thead><tr><th>Offer</th><th>Brand</th><th>Status</th><th>Evidence</th><th>Signals</th><th>Mechanic</th><th>Metros</th><th>Conflicts</th></tr></thead>
    <tbody>${off || '<tr><td colspan="8" class="muted">none yet</td></tr>'}</tbody></table>
    <h4>Live items</h4><table><thead><tr><th>Received</th><th>Source</th><th>Brand</th><th>Language</th><th>Text</th><th>Offer</th></tr></thead>
    <tbody>${it || '<tr><td colspan="6" class="muted">none yet</td></tr>'}</tbody></table>`;
}

async function loadLog() {
  const rows = await api("/api/inbox/log");
  $("view-log").innerHTML = `<table><thead><tr><th>At</th><th>Event</th><th>Offer</th><th>Result</th><th>Detail</th></tr></thead><tbody>${
    rows.slice().reverse().map(e => `<tr><td class="muted">${esc((e.at || "").replace("T", " ").slice(0, 19))}</td><td>${esc(e.event)}</td>
      <td>${esc(e.offer_id || "")}</td><td>${esc(e.result || e.status || "")}</td><td>${esc(e.detail || e.reason || "")}</td></tr>`).join("")
    || '<tr><td colspan="5" class="muted">empty</td></tr>'}</tbody></table>`;
}

function closeCard() { $("overlay").style.display = "none"; $("card").style.display = "none"; }

async function openCard(id) {
  const d = await api(`/api/inbox/decisions/${encodeURIComponent(id)}`);
  const lo = OFFERS[id];
  const concern = (d.flags || []).filter(f => f.startsWith("Agent concern"));
  const negRoi = (d.flags || []).some(f => /modelled roi -/i.test(f));
  const canAct = d.status === "pending_approval" && ROLES.indexOf($("role").value) >= ROLES.indexOf(d.approval_tier);
  const cands = (d.candidates || []).map(c => `<div class="cand ${c.ok ? "" : "notok"}"><b>${esc(c.action_id)} ${esc(c.name)}</b> — ${inr(c.cost_inr ?? c.cost?.total_inr)} — ${c.ok ? "passed checks" : "blocked"}
      ${c.action_id === d.recommended_action_id ? " <i>(recommended)</i>" : ""}
      ${c.expected_return ? `<div class="muted">Expected return (modelled estimate): ${inr(c.expected_return.net_profit_inr)} net</div>` : ""}
      ${(c.blocks || []).map(b => `<div class="flag">${esc(b)}</div>`).join("")}</div>`).join("");
  const edits = (d.candidates || []).filter(c => c.ok && c.action_id !== "A00" && c.action_id !== d.recommended_action_id)
    .map(c => `<option value="${esc(c.action_id)}">${esc(c.action_id)} ${esc(c.name)}</option>`).join("");
  const evidence = lo ? `<p class="muted">Live sources: ${esc(lo.sources.join(", "))} · evidence v${esc(lo.evidence_version)} · live tier ${esc(lo.live_tier)}</p>
      ${(lo.source_urls || []).map(u => `<div>${link(u)}</div>`).join("")}
      ${(lo.conflicts || []).map(c => `<span class="flag">${esc(c)}</span>`).join("")}` : "";
  $("card").innerHTML = `<button class="btn close" id="btn-close">Close</button>
    <h2>${esc(d.offer_id)} — ${esc(d.brand)}</h2><span class="badge ${esc(d.status)}">${esc(d.status)}</span>
    ${id.startsWith("LIVE-") ? '<span class="badge live">LIVE</span>' : ""}
    ${negRoi ? '<span class="flag negroi">Negative modelled ROI on the recommended action</span>' : ""}
    ${concern.map(c => `<span class="flag concern">${esc(c)}</span>`).join("")}
    ${(d.flags || []).filter(f => f.startsWith("Live evidence changed")).map(f => `<span class="flag changed">${esc(f)}</span>`).join("")}
    <section><h4>What happened</h4><p>${esc(d.summary)}</p>${evidence}
      <p class="muted">Evidence: tier ${esc(d.evidence?.tier)}, channels ${esc((d.evidence?.channels || []).join(", "))}</p>
      <p class="muted">Offer dates: ${esc(d.offer_dates?.start || "-")} to ${esc(d.offer_dates?.end || "-")}</p></section>
    <section><h4>What we recommend</h4><p><b>${esc(d.trigger_name)}</b> → <b>${esc(d.recommended_action_name)}</b></p>
      <p>${esc(d.justification || "")}</p><p class="muted">Audience: ${esc(d.audience?.basis || "-")} · start ${esc(d.proposed_start || "-")}</p></section>
    <section><h4>Options considered</h4>${cands || '<p class="muted">none</p>'}</section>
    ${d.draft ? `<section><h4>Draft (${esc(d.draft.status)})</h4>${Object.entries(d.draft.copy || {}).map(([ch, t]) => `<div class="copy-line"><b>${esc(ch)}:</b> ${esc(t)}</div>`).join("")}</section>` : ""}
    <section><h4>Sign-off</h4><p class="muted">Approval tier: ${esc(d.approval_tier || "-")} · confidence: ${esc(d.confidence || "-")}</p>
      ${(d.flags || []).filter(f => !f.startsWith("Agent concern") && !f.startsWith("Live evidence changed")).map(f => `<span class="flag">${esc(f)}</span>`).join("")}
      ${d.status === "pending_approval" ? `<textarea id="reason" placeholder="Reason (required)"></textarea>
        <select class="wide" id="edit-action"><option value="">-- alternative action (for Edit) --</option>${edits}</select>
        <div style="display:flex;gap:8px;margin-top:6px"><button class="btn primary" data-o="approve" ${canAct ? "" : "disabled"}>Approve</button>
        <button class="btn" data-o="edit" ${canAct ? "" : "disabled"}>Edit</button><button class="btn danger" data-o="reject" ${canAct ? "" : "disabled"}>Reject</button></div>
        ${canAct ? "" : '<p class="muted">Your role is below the approval tier for this play.</p>'}<div class="err" id="card-err"></div>` : ""}</section>`;
  $("overlay").style.display = "block"; $("card").style.display = "block";
  $("btn-close").onclick = closeCard;
  document.querySelectorAll("#card button[data-o]").forEach(b => b.onclick = async () => {
    const reason = $("reason").value.trim();
    if (!reason) { $("card-err").textContent = "A reason is required."; return; }
    const body = { outcome: b.dataset.o, reason };
    if (b.dataset.o === "edit") { body.action_id = $("edit-action").value; if (!body.action_id) { $("card-err").textContent = "Choose an alternative action."; return; } }
    try { await api(`/api/inbox/decisions/${encodeURIComponent(id)}/approval`, { method: "POST", body: JSON.stringify(body) }); closeCard(); refresh(); }
    catch (e) { $("card-err").textContent = e.message; }
  });
}

function showTab(name) {
  TAB = name;
  document.querySelectorAll("nav.tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  ["feed", "sources", "items", "log"].forEach(t => $("view-" + t).style.display = t === name ? "block" : "none");
  refresh();
}

async function refresh() {
  try {
    await loadMode();
    await loadSummary();
    await ({ feed: loadFeed, sources: loadSources, items: loadItems, log: loadLog }[TAB])();
  } catch (e) { $("view-" + TAB).innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

$("role").innerHTML = ROLES.map(r => `<option>${esc(r)}</option>`).join("");
$("role").value = ROLES[2];
$("mode").onchange = async () => { await api("/api/mode", { method: "POST", body: JSON.stringify({ mode: $("mode").value }) }); refresh(); };
$("btn-poll").onclick = async () => { try { await api("/api/live/poll", { method: "POST", body: "{}" }); } catch (e) { alert(e.message); } refresh(); };
$("btn-agent").onclick = async () => { try { await api("/api/live/decide", { method: "POST", body: JSON.stringify({ mode: MODE.effective }) }); } catch (e) { alert(e.message); } refresh(); };
$("btn-replay").onclick = async () => { try { const r = await api("/api/inbox/replay", { method: "POST", body: "{}" }); alert(`Agent started on ${r.offers.length} offer(s) with no decision.`); } catch (e) { alert(e.message); } refresh(); };
$("overlay").onclick = closeCard;
document.querySelectorAll("nav.tabs button").forEach(b => b.onclick = () => showTab(b.dataset.tab));
refresh();
setInterval(() => { if ($("card").style.display !== "block") refresh(); }, 10000);
