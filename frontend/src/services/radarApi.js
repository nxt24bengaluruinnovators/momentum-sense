// src/services/radarApi.js
// Talks to (1) Cognito directly for sign-in (USER_PASSWORD_AUTH on a public app client, no client secret) and
// (2) the inbox API (API Gateway -> ms-inbox-api Lambda, src/inbox_api.py). The server decides who may approve
// what from the sign-in token; nothing here is trusted by it.
//
// `npm run dev` with no VITE_COGNITO_CLIENT_ID set is the local mode: requests go through Vite's /api proxy to
// `python src/inbox_api.py --serve 8501`, with the name and role sent as X-Dev-* headers. That branch is
// compiled out of `npm run build`.
const ENV = import.meta.env;
const COGNITO_REGION = ENV.VITE_COGNITO_REGION || 'us-west-2';
const COGNITO_CLIENT_ID = ENV.VITE_COGNITO_CLIENT_ID || '';

export const DEV_AUTH = ENV.DEV && !COGNITO_CLIENT_ID;
const API_BASE = DEV_AUTH ? '/api' : (ENV.VITE_API_BASE_URL || '').replace(/\/$/, '');
// A signed link is absolute; the local dev server gives a path on itself.
const posterSrc = (u) => (u ? (u.startsWith('/') ? API_BASE + u : u) : null);
export const CONFIGURED = DEV_AUTH || Boolean(COGNITO_CLIENT_ID && API_BASE);

// Cost approvers, lowest first. Replaced by the server's own list (GET /summary) once it has been read.
export let ROLES = ['Loyalty Marketing Manager', 'Director of Marketing', 'VP Marketing and Finance'];

const OPEN_STATUSES = ['pending_approval', 'needs_review'];
export const STATUS_LABELS = {
  pending_approval: 'Pending approval',
  needs_review: 'Needs review',
  approved: 'Approved',
  rejected: 'Rejected',
  logged: 'Logged, no action',
};
export const isOpen = (d) => OPEN_STATUSES.includes(d?.status);

export const COMPETITOR_BRANDS = [
  {
    id: 'Starbucks India',
    name: 'Starbucks India',
    short: 'SB',
    logoPath: '/assets/brands/starbucks.jpg',
    accent: '#10B981',
  },
  {
    id: 'Third Wave Coffee',
    name: 'Third Wave Coffee',
    short: 'TW',
    logoPath: '/assets/brands/thirdwave.png',
    accent: '#F59E0B',
  },
  {
    id: 'Chaayos',
    name: 'Chaayos',
    short: 'CH',
    logoPath: '/assets/brands/chaayos.png',
    accent: '#FF6B00',
  },
  {
    id: 'Cafe Coffee Day',
    name: 'Cafe Coffee Day',
    short: 'CC',
    logoPath: '/assets/brands/ccd.jpg',
    accent: '#EF4444',
  },
  {
    id: 'Chai Sutta Bar',
    name: 'Chai Sutta Bar',
    short: 'CS',
    logoPath: null, // no logo file in public/assets/brands yet; the initials show instead
    accent: '#FB7185',
  },
  {
    id: 'Zepto Cafe',
    name: 'Zepto Cafe',
    short: 'ZC',
    logoPath: '/assets/brands/zepto-cafe.png',
    accent: '#A855F7',
  },
];

// The badge on each card: the server's own confidence score (0-100) for the recommended play, the same number
// GET /decisions ranks the queue by. Nothing here is worked out in the browser.
export function confidenceBadge(offer) {
  if (!isOpen(offer)) {
    return { score: null, tier: 'COOLED', level: null, status: offer?.status, label: STATUS_LABELS[offer?.status] || offer?.status };
  }
  const score = offer.confidence_score;
  if (score === null || score === undefined) return { score: null, tier: 'WARM', level: null };
  const level = score <= 39 ? 'Low' : score <= 69 ? 'Medium' : 'High';
  return { score, tier: level === 'High' ? 'BLAZING' : 'WARM', level };
}

export function calculatePlayEconomics({
  audienceSize,
  fixedCost,
  sendCostPer1000,
  participationPct,
  rewardCostPerParticipant,
  mediaBudget,
  revenuePerMember,
}) {
  const sendCost = (audienceSize * sendCostPer1000) / 1000;
  const participants = Math.round(audienceSize * (participationPct / 100));
  const rewardCost = participants * rewardCostPerParticipant;
  const totalCost = Math.round(fixedCost + sendCost + rewardCost + mediaBudget);

  const incrementalRevenue = Math.round(audienceSize * revenuePerMember);
  const incrementalProfit = Math.round(incrementalRevenue * 0.3 - totalCost);
  const roiPct = totalCost > 0 ? +((incrementalProfit / totalCost) * 100).toFixed(1) : 0;
  const revPerCostRupee = totalCost > 0 ? +(incrementalRevenue / totalCost).toFixed(2) : 0;

  return {
    participants,
    sendCost: Math.round(sendCost),
    rewardCost: Math.round(rewardCost),
    totalCost,
    incrementalRevenue,
    incrementalProfit,
    roiPct,
    revPerCostRupee,
    breaksEven: revPerCostRupee >= 3.33,
  };
}

// ---------- sign-in ----------
// Kept in memory only: a reload signs the user out, and no token is ever written to storage.
let session = null;

async function cognito(action, body) {
  const res = await fetch(`https://cognito-idp.${COGNITO_REGION}.amazonaws.com/`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-amz-json-1.1',
      'X-Amz-Target': `AWSCognitoIdentityProviderService.${action}`,
    },
    body: JSON.stringify(body),
  });
  const j = await res.json();
  if (!res.ok) throw new Error(j.message || j.__type || 'Sign-in failed');
  return j;
}

function claimsOf(idToken) {
  const part = idToken.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
  return JSON.parse(decodeURIComponent(escape(atob(part))));
}

export async function signIn({ username, password }) {
  const j = await cognito('InitiateAuth', {
    AuthFlow: 'USER_PASSWORD_AUTH',
    ClientId: COGNITO_CLIENT_ID,
    AuthParameters: { USERNAME: username.trim(), PASSWORD: password },
  });
  if (j.ChallengeName) {
    throw new Error(`Sign-in needs an extra step (${j.ChallengeName}); ask an admin to complete it first.`);
  }
  const { IdToken, RefreshToken } = j.AuthenticationResult;
  const claims = claimsOf(IdToken);
  if (!claims['custom:role']) throw new Error('This account has no custom:role attribute set; ask an admin.');
  const user = {
    name: claims['cognito:username'] || username.trim(),
    email: claims.email || '',
    role: claims['custom:role'],
  };
  session = { idToken: IdToken, refreshToken: RefreshToken, user };
  return user;
}

// Local mode only (see the top of this file).
export function devSignIn({ name, role }) {
  if (!DEV_AUTH) throw new Error('Local sign-in is only available under `npm run dev` without Cognito settings.');
  const user = { name: name.trim(), email: '', role };
  session = { user };
  return user;
}

export function signOut() {
  session = null;
}

async function refreshSession() {
  if (!session?.refreshToken) return false;
  try {
    const j = await cognito('InitiateAuth', {
      AuthFlow: 'REFRESH_TOKEN_AUTH',
      ClientId: COGNITO_CLIENT_ID,
      AuthParameters: { REFRESH_TOKEN: session.refreshToken },
    });
    session.idToken = j.AuthenticationResult.IdToken;
    return true;
  } catch {
    return false;
  }
}

async function api(path, opts = {}) {
  const doFetch = () => {
    const auth = DEV_AUTH
      ? session
        ? { 'X-Dev-Approver': session.user.name, 'X-Dev-Role': session.user.role }
        : {}
      : { Authorization: `Bearer ${session?.idToken}` };
    return fetch(API_BASE + path, { ...opts, headers: { ...(opts.headers || {}), ...auth } });
  };
  let res = await doFetch();
  if (res.status === 401 && (await refreshSession())) res = await doFetch();
  const j = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw Object.assign(new Error(j.error || j.message || res.statusText || `HTTP ${res.status}`), {
      status: res.status,
    });
  }
  return j;
}

const post = (path, body) =>
  api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });

// Role names for the local sign-in form; the local server answers GET requests without a sign-in.
export async function fetchRoleNames() {
  const s = await api('/summary');
  return { roles: s.roles || ROLES, signerRoles: s.signer_roles || [] };
}

// ---------- reading ----------
const num = (v, fallback = 0) => {
  const n = parseFloat(String(v ?? '').replace(/,/g, ''));
  return Number.isFinite(n) ? n : fallback;
};

// The API's decision (GET /decisions/{id}) plus the fields the cards and the modal read. `row` is the same
// offer's entry in GET /decisions, which carries a few values the full record does not (first seen, ROI).
function adaptDecision(detail, row, actions) {
  const d = detail || row;
  const chosen = (d.candidates || []).find((c) => c.action_id === d.recommended_action_id);
  const cost = chosen?.cost;
  const ret = chosen?.expected_return;
  const lib = actions[d.recommended_action_id] || {};
  const metros = d.metros || row.metros || [];

  const size = d.audience?.size || cost?.audience_size || 0;
  const mid = cost?.participation_pct ?? 0;
  const low = Math.min(mid, num(lib.participation_low_pct, mid));
  const high = Math.max(mid, num(lib.participation_high_pct, mid));
  const people = (pct) => Math.round((size * pct) / 100);

  // Revenue per targeted member, back-derived from the server's modelled estimate so the calculator's middle
  // case reproduces the server's numbers; the low and high cases scale it by the action's past lift range.
  const rpm = size && ret?.incremental_revenue_inr ? ret.incremental_revenue_inr / size : 0;
  const liftMid = num(lib.lift_median_pct);
  const scaled = (lift) => (liftMid > 0 && num(lift) > 0 ? +((rpm * num(lift)) / liftMid).toFixed(2) : +rpm.toFixed(2));

  return {
    ...d,
    first_seen: row.first_seen,
    regions: row.regions || [],
    roi_pct: row.roi_pct ?? ret?.roi_pct ?? null,
    confidence_score: d.confidence_score ?? row.confidence_score ?? null,
    relevance_score: d.relevance?.score ?? row.relevance_score ?? null,
    cost_inr: d.cost_inr || 0,
    // Left out: the two "not yet reviewed/verified by a person" notes. The page has no way to do that review, so they
    // would sit on every offer and never clear. The server keeps them, and they still count in the confidence score.
    flags: (d.flags || []).filter((f) => !/not yet (reviewed|verified) by a person/i.test(f)),
    candidates: d.candidates || [],
    signoffs: d.signoffs || [],
    acknowledge: d.acknowledge || [],
    relevance_level: typeof d.relevance === 'string' ? d.relevance : d.relevance?.level || null,
    geo: d.geo || { metros, breakdown: [], rr_stores_overlap: 0, rr_members_overlap: 0 },
    audience_capture: {
      eligible_pool: size,
      reachable_after_holdout: d.audience?.send_size ?? size,
      est_participants_low: people(low),
      est_participants_mid: cost?.participants ?? people(mid),
      est_participants_high: people(high),
    },
    economics_inputs: cost
      ? {
          fixed_cost_inr: cost.fixed_inr || 0,
          send_cost_per_1000_inr: size ? ((cost.sends_inr || 0) / size) * 1000 : 0,
          reward_cost_per_participant_inr: cost.participants ? (cost.rewards_inr || 0) / cost.participants : 0,
          participation_low_pct: low,
          participation_mid_pct: mid,
          participation_high_pct: high,
          media_budget_inr: cost.media_inr || 0,
          rpm_p25: scaled(lib.lift_p25_pct),
          rpm_median: +rpm.toFixed(2),
          rpm_p75: scaled(lib.lift_p75_pct),
          past_plays_n: ret?.based_on_plays ?? num(lib.past_plays_n),
          low_confidence_flag: (chosen?.confidence_cap || d.confidence) === 'Low',
        }
      : null,
    evidence_items: d.evidence_items || [],
    posters_detail: (d.posters_detail || []).map((p) => ({ ...p, image_url: posterSrc(d.poster_urls?.[p.poster_id]) })),
  };
}

// Everything the page shows, in one call. GET /reference is newer than the other routes, so a deployed API
// that does not have it yet only leaves the calendar and playbook views empty.
export async function fetchRadar() {
  const [summary, rows, log, reference] = await Promise.all([
    api('/summary'),
    api('/decisions'),
    api('/log'),
    api('/reference').catch(() => ({})),
  ]);
  ROLES = summary.roles || ROLES;
  const actions = Object.fromEntries((reference.action_library || []).map((a) => [a.action_id, a]));
  const details = await Promise.all(
    rows.map((r) => api(`/decisions/${encodeURIComponent(r.offer_id)}`).catch(() => null))
  );
  const month = (summary.as_of || '').slice(0, 7);
  return {
    summary,
    llm_ops: summary.llm_ops || null,
    as_of: summary.as_of,
    budget_month: month,
    budget_remaining_inr: summary.budget_remaining_inr?.[month] ?? null,
    decisions: rows.map((r, i) => adaptDecision(details[i], r, actions)),
    logs: log.slice().reverse(), // newest first
    rr_calendar: reference.rr_calendar || [],
    action_library: reference.action_library || [],
  };
}

// ---------- writing ----------
// A refusal (a rule, a missing sign-off, the wrong role) comes back as HTTP 409 and is thrown with the rule's text.
export function submitRadarDecision({ offer, outcome, reason, actionId, acknowledged }) {
  return post(`/decisions/${encodeURIComponent(offer.offer_id)}/approval`, {
    outcome,
    reason: reason.trim(),
    action_id: actionId || undefined,
    acknowledged: acknowledged || [],
  });
}

export function submitSignoff({ offerId, signoffId, outcome, note, details }) {
  return post(`/decisions/${encodeURIComponent(offerId)}/signoffs/${encodeURIComponent(signoffId)}`, {
    outcome,
    note: note.trim(),
    details: details || {},
  });
}

// Live competitor Instagram posts and news headlines, newest first. Read-only: none of these is an offer yet.
export function fetchLiveFeed(fresh = false) {
  return api(`/feed${fresh ? '?fresh=1' : ''}`);
}

// An approver asks the agent to read one feed item. The answer comes back at once; the decision arrives on the
// row itself (run: 'running' then 'done') in later reads of the feed.
export function runAgentOnFeedItem(id) {
  return post('/feed/run', { id });
}

// Director of Marketing or above: runs the agent on every offer that has no decision yet.
export function startReplay() {
  return post('/replay');
}
