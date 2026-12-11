// src/components/DecisionModal.jsx
import { whatItIs } from '../services/counterMoves';
import React, { useState, useEffect, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  X,
  CheckCircle2,
  XCircle,
  Edit3,
  AlertTriangle,
  ShieldAlert,
  MapPin,
  Users,
  Calculator,
  FileText,
  MessageSquare,
  GitCompare,
  ClipboardCheck,
  Info,
} from 'lucide-react';
import { ROLES, STATUS_LABELS, isOpen, calculatePlayEconomics, confidenceBadge } from '../services/radarApi';
import { FireHeatBadge } from './Tilt3D';

const MODAL_TABS = [
  { id: 'RELEVANCY', label: 'Why', icon: GitCompare },
  { id: 'ECONOMICS', label: 'Numbers', icon: Calculator },
  { id: 'EVIDENCE', label: 'Evidence', icon: FileText },
  { id: 'COPY', label: 'Our message', icon: MessageSquare },
  { id: 'SIGNOFFS', label: 'Sign-offs', icon: ClipboardCheck },
];

// A term with a short explanation that shows on hover or keyboard focus.
function Tip({ text, children, align = 'left' }) {
  return (
    <span className="relative inline-flex items-center gap-1 group/tip cursor-help" tabIndex={0}>
      {children}
      <Info className="w-3 h-3 shrink-0 opacity-60" />
      <span
        role="tooltip"
        className={`pointer-events-none absolute top-full mt-1.5 z-30 w-64 rounded-lg border border-white/15 bg-[#111A2B] p-2.5 text-[11px] font-normal normal-case tracking-normal leading-snug text-left text-[#E2E8F0] shadow-xl opacity-0 group-hover/tip:opacity-100 group-focus/tip:opacity-100 transition-opacity ${
          align === 'right' ? 'right-0' : 'left-0'
        }`}
      >
        {text}
      </span>
    </span>
  );
}

const PART_NAMES = {
  evidence: 'evidence',
  trigger_fit: 'trigger fit',
  relevance: 'relevance',
  track_record: 'track record',
  expected_return: 'expected return',
};

export default function DecisionModal({
  offer,
  allDecisions = [],
  actions = [],
  user,
  onSelectOffer,
  onClose,
  onSubmitDecision,
  onSignoff,
}) {
  const [activeTab, setActiveTab] = useState('RELEVANCY');
  const [scenario, setScenario] = useState('MID');
  const [customParticipation, setCustomParticipation] = useState(null);

  const [outcome, setOutcome] = useState('approve');
  const [editActionId, setEditActionId] = useState('');
  const [reason, setReason] = useState(null); // null until the approver types: the suggested reason is shown
  const [errorMsg, setErrorMsg] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [signForm, setSignForm] = useState({}); // signoff id -> { note, dlt, wa }
  const [signError, setSignError] = useState('');
  const [signing, setSigning] = useState(false);

  useEffect(() => {
    if (offer) {
      setActiveTab('RELEVANCY');
      setScenario('MID');
      setCustomParticipation(null);
      setOutcome('approve');
      const alt = (offer.candidates || []).find(
        (c) => c.ok && c.action_id !== 'A00' && c.action_id !== offer.recommended_action_id
      );
      setEditActionId(alt?.action_id || '');
      setReason(null);
      setErrorMsg('');
      setSignForm({});
      setSignError('');
    }
    // Keyed on the offer's id: the page re-reads the offer after a sign-off, and that must not reset the form.
  }, [offer?.offer_id]);

  const economics = useMemo(() => {
    if (!offer?.economics_inputs) return null;
    const inp = offer.economics_inputs;
    const aud = offer.audience?.size || 0;
    const partByScenario =
      scenario === 'LOW'
        ? inp.participation_low_pct
        : scenario === 'HIGH'
        ? inp.participation_high_pct
        : inp.participation_mid_pct;
    const activeParticipation = customParticipation !== null ? customParticipation : partByScenario;
    const rpm =
      scenario === 'LOW' ? inp.rpm_p25 : scenario === 'HIGH' ? inp.rpm_p75 : inp.rpm_median;

    return {
      ...calculatePlayEconomics({
        audienceSize: aud,
        fixedCost: inp.fixed_cost_inr,
        sendCostPer1000: inp.send_cost_per_1000_inr,
        participationPct: activeParticipation,
        rewardCostPerParticipant: inp.reward_cost_per_participant_inr,
        mediaBudget: inp.media_budget_inr,
        revenuePerMember: rpm,
      }),
      activeParticipation,
      rpm,
      lowConfidence: inp.low_confidence_flag,
      pastPlays: inp.past_plays_n,
    };
  }, [offer, scenario, customParticipation]);

  if (!offer) return null;

  const heat = confidenceBadge(offer);
  const validAlternatives = (offer.candidates || []).filter(
    (c) => c.ok && c.action_id !== 'A00' && c.action_id !== offer.recommended_action_id
  );
  const selectedCandidate =
    outcome === 'edit'
      ? offer.candidates?.find((c) => c.action_id === editActionId)
      : offer.candidates?.find((c) => c.action_id === offer.recommended_action_id);
  const requiredTier = selectedCandidate?.approval_tier || offer.approval_tier;
  // The server applies R01 to approve, edit and reject alike, and refuses an approval while a sign-off is open
  // or a soft rule is not accepted by name. The page only mirrors those checks so the buttons do not mislead.
  const roleAuthorized =
    ROLES.indexOf(user.role) >= 0 && (!requiredTier || ROLES.indexOf(user.role) >= ROLES.indexOf(requiredTier));
  const signoffs = offer.signoffs || [];
  const unsigned = signoffs.filter((s) => s.status !== 'signed');
  const acknowledge = offer.acknowledge || [];
  const blockedBySignoff = outcome === 'approve' && unsigned.length > 0;
  const acting = offer.recommended_action_id !== 'A00';
  const chosenReturn =
    (offer.candidates || []).find((c) => c.action_id === offer.recommended_action_id)?.expected_return || {};
  const detail = offer.confidence_detail;
  const confidenceTip =
    'The server\u2019s score from 0 to 100 for how sure it is of this counter-move: the average of evidence quality, trigger fit, relevance, the counter-move\u2019s track record and its expected return. It is capped by how often the counter-move has run before, and at 69 when the counter-move is modelled to lose money.' +
    (detail?.parts
      ? ` Here: ${Object.entries(detail.parts)
          .map(([k, v]) => `${PART_NAMES[k] || k} ${Math.round(v * 100)}%`)
          .join(', ')}.`
      : '');
  const inp = offer.economics_inputs;
  // A counter-move with no reward (a menu spotlight, a media burst) has nobody "taking part", so that figure and the slider are left out.
  const hasParticipation = Boolean(inp && (inp.participation_high_pct > 0 || inp.reward_cost_per_participant_inr > 0));
  const holdoutPct = offer.audience?.holdout?.pct;
  const copyEntries = Object.entries(offer.draft?.copy || {});
  // Each warning: who raised it (a numbered rule, the system, or the agent in its own words) and the text.
  const warnings = (offer.flags || []).map((flag) => {
    const agent = /^Agent concern:\s*/i.exec(flag);
    const rule = /^(R\d+|Policy|ROI):\s*/.exec(flag);
    const text = flag.slice((agent || rule)?.[0].length || 0);
    return {
      source: agent ? 'agent' : 'system',
      label: agent ? 'Agent’s note' : rule ? (rule[1].startsWith('R') ? `Rule ${rule[1]}` : rule[1]) : 'Check',
      text: text.charAt(0).toUpperCase() + text.slice(1),
    };
  });
  // "…same audience within 7 days: CS01 (S01)" -> CS01 becomes a link to that offer.
  const offersById = Object.fromEntries(allDecisions.map((o) => [o.offer_id, o]));
  // Backend rule text is written for the audit log; say the same thing in plain words here.
  const plain = (text) =>
    String(text)
      .replace(/^R\d+:\s*/, '')
      .replace(/\s*\(S\d+(?:,\s*S\d+)*\)/g, '')
      .replace(/also waiting for approval and messaging the same audience within 7 days:\s*/i, 'These offers are also waiting and would message the same members within 7 days: ')
      .replace(/;\s+/g, ', ')
      .replace(/Sequence or merge\./i, 'Space them out or combine them.');
  const withOfferLinks = (raw) =>
    plain(raw)
      .split(/\b((?:LIVE-|SIM-)?[A-Z]{2}-?\d{2})\b/)
      .map((part, i) =>
        offersById[part] && part !== offer.offer_id ? (
          // Named, not numbered, and not a link: opening another offer from here took the reader away from this decision.
          <span
            key={i}
            title={offersById[part].summary || part}
            className="font-semibold text-white underline decoration-dotted decoration-white/40 underline-offset-4 cursor-help"
          >
            {offersById[part].brand}
            {offersById[part].recommended_action_name && offersById[part].recommended_action_id !== 'A00'
              ? ` (${offersById[part].recommended_action_name})`
              : ''}
          </span>
        ) : (
          part
        )
      );
  const pending = offer.status === 'pending_approval';
  const idTip = offer.offer_id.startsWith('LIVE-')
    ? 'This offer came from the live feed: someone pressed Run agent on a post or headline. LIVE, then the brand’s two-letter code, then a running number for that brand.'
    : 'The offer’s id in the sample data: the brand’s two-letter code and a running number.';
  const hasGeo = (offer.geo?.breakdown || []).length > 0;
  // A tab with nothing behind it is left out, so every tab that shows has something to read or do.
  const tabHasContent = {
    RELEVANCY: true,
    ECONOMICS: acting,
    EVIDENCE: (offer.evidence_items || []).length > 0 || (offer.posters_detail || []).length > 0,
    COPY: copyEntries.length > 0 || (offer.draft?.findings || []).length > 0 || Boolean(offer.draft?.note),
    SIGNOFFS: signoffs.length > 0,
  };
  const tabs = MODAL_TABS.filter((t) => tabHasContent[t.id]);
  const fmtWhen = (iso) => (iso || '').replace('T', ' ').slice(0, 16);

  // A suggested reason the approver can keep or overwrite. A rejection has none: its reason is saved as a lesson
  // for the agent, so it has to be the approver's own.
  const rupees = (n) => `₹${(n || 0).toLocaleString('en-IN')}`;
  const suggestedReason =
    outcome === 'approve'
      ? `Approved as recommended: ${offer.recommended_action_name} at ${rupees(offer.cost_inr)}.`
      : outcome === 'edit' && selectedCandidate
      ? `Use ${selectedCandidate.name} (${rupees(selectedCandidate.cost?.total_inr)}) instead of ${offer.recommended_action_name}.`
      : '';
  const reasonText = reason ?? suggestedReason;

  const handleSign = async (s, signOutcome) => {
    const f = signForm[s.id] || {};
    const details = {};
    if (f.dlt?.trim()) details.dlt_template_id = f.dlt.trim();
    if (f.wa?.trim()) details.whatsapp_template = f.wa.trim();
    setSignError('');
    setSigning(true);
    try {
      await onSignoff({ offerId: offer.offer_id, signoffId: s.id, outcome: signOutcome, note: f.note || '', details });
      setSignForm((prev) => ({ ...prev, [s.id]: {} }));
    } catch (err) {
      setSignError(err.message);
    } finally {
      setSigning(false);
    }
  };
  const setSignField = (id, key, value) =>
    setSignForm((prev) => ({ ...prev, [id]: { ...(prev[id] || {}), [key]: value } }));

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setSubmitting(true);
    try {
      await onSubmitDecision({
        offer,
        outcome,
        user,
        reason: reasonText,
        actionId: outcome === 'edit' ? editActionId : undefined,
        // No tick box: the notice is shown above the buttons, and confirming the approval is the acknowledgement.
        acknowledged: outcome === 'reject' ? [] : [...new Set([...acknowledge, ...(selectedCandidate?.acknowledge || [])].map((a) => a.rule))],
      });
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        onClick={onClose}
        className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-md"
      >
        <motion.div
          initial={{ opacity: 0, scale: 0.94, y: 16 }}
          animate={{ opacity: 1, scale: 1, y: 0 }}
          exit={{ opacity: 0, scale: 0.94, y: 16 }}
          transition={{ type: 'spring', stiffness: 320, damping: 28 }}
          onClick={(e) => e.stopPropagation()}
          className={`w-full max-w-3xl rounded-3xl overflow-y-auto flex flex-col max-h-[92vh] ${
            heat.tier === 'BLAZING' ? 'fire-blazing' : 'fire-warm'
          }`}
        >
          {/* Top Modal Header */}
          <div className="p-6 pb-4 border-b border-white/10 space-y-3 shrink-0">
            <div className="flex items-start justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <Tip text={idTip}>
                  <span className="font-mono text-xs font-black px-2.5 py-0.5 rounded-lg bg-[#3B82F6]/20 text-[#7DB0FF] border border-[#3B82F6]/40">
                    {offer.offer_id}
                  </span>
                </Tip>
                <span className="text-xs font-extrabold text-white">{offer.brand}</span>
                {heat.score != null ? (
                  <Tip text={confidenceTip}>
                    <FireHeatBadge heat={heat} />
                  </Tip>
                ) : (
                  <FireHeatBadge heat={heat} />
                )}
              </div>
              <button
                onClick={onClose}
                className="p-1.5 rounded-xl bg-white/5 hover:bg-white/15 text-[#A7B4C6] hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <h2 className="text-base font-extrabold text-white leading-snug">{offer.summary}</h2>

            <div className="flex flex-wrap items-center justify-between gap-2 bg-black/40 border border-white/10 rounded-xl px-4 py-2.5 text-xs">
              <div>
                <span className="text-[#8A99AE] mr-2">{acting ? 'Recommended counter-move:' : 'Recommendation:'}</span>
                <strong className="text-white">{offer.recommended_action_name}</strong>
              </div>
              {acting && (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <span className="text-[#8A99AE]">
                    Cost <strong className="font-mono text-sm text-[#60A5FA]">₹{offer.cost_inr.toLocaleString('en-IN')}</strong>
                  </span>
                  {chosenReturn.roi_pct != null && (
                    <span className="text-[#8A99AE]">
                      <Tip
                        align="right"
                        text="Profit after cost, as a share of cost, estimated from past runs of this counter-move. Profit is 30% of the extra revenue, minus the cost. Negative means the counter-move is expected to lose money inside its own window."
                      >
                        Modelled ROI
                      </Tip>{' '}
                      <strong className={`font-mono text-sm ${chosenReturn.roi_pct >= 0 ? 'text-[#34D399]' : 'text-[#FBBF24]'}`}>
                        {chosenReturn.roi_pct}%
                      </strong>
                    </span>
                  )}
                  {offer.approval_tier && <span className="text-[#8A99AE]">Approver: {offer.approval_tier}</span>}
                </div>
              )}
            </div>

            {/* Top Horizontal Headings inside Modal to switch sections without scrolling */}
            <div className="flex gap-1.5 pt-1 overflow-x-auto">
              {tabs.length > 1 && tabs.map((t) => {
                const Icon = t.icon;
                const active = activeTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setActiveTab(t.id)}
                    className={`relative flex items-center gap-1.5 text-xs font-bold px-2.5 py-2 rounded-xl transition cursor-pointer shrink-0 ${
                      active ? 'text-white' : 'text-[#8A99AE] hover:text-white'
                    }`}
                  >
                    {active && (
                      <motion.div
                        layoutId="modalTopHeading"
                        className="absolute inset-0 bg-[#2563EB]/25 border border-[#3B82F6]/50 rounded-xl"
                      />
                    )}
                    <span className="relative z-10 flex items-center gap-1.5">
                      <Icon className="w-3.5 h-3.5 text-[#60A5FA]" />
                      {t.label}
                      {t.id === 'SIGNOFFS' && unsigned.length > 0 && (
                        <span className="ml-0.5 min-w-[16px] h-4 px-1 rounded-full bg-[#3B82F6] text-white text-[10px] font-black flex items-center justify-center">
                          {unsigned.length}
                        </span>
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Focused Single-Tab Workspace */}
          <div className="p-6 space-y-4 shrink-0">
            <AnimatePresence mode="wait">
              {activeTab === 'RELEVANCY' && (
                <motion.div
                  key="rel"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  className="space-y-4"
                >
                  {(() => {
                    const acted = offer.reason_code === 'acted';
                    const day = (s) => new Date(s).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
                    const cov = offer.covered_by;
                    // The agent's own sentence, without the headline and the "It matches ..." opening that the rows above already say.
                    let rest = String(offer.justification || '');
                    if (offer.summary && rest.startsWith(offer.summary)) rest = rest.slice(offer.summary.length).trim();
                    rest = rest.replace(/^It matches [^.]*\.\s*/, '');
                    // Relevance: a score out of 100. The model's reading is 40 of it; the other 60 is counted from the offer.
                    const rel = offer.relevance && typeof offer.relevance === 'object' ? offer.relevance : null;
                    const relLabels = { model: 'What the model read', members: 'Our members in its cities', strength: 'Strength of the offer',
                                        channels: 'Channels it appeared on', duration: 'How long it runs' };
                    const relevanceRow = rel?.score != null ? (
                      <details>
                        <summary className="cursor-pointer">
                          <span className="font-bold text-white">{rel.score} of 100</span> ({rel.level}){' '}
                          <span className="underline text-[#7DB0FF]">how it adds up</span>
                        </summary>
                        <table className="mt-2 w-full text-[13px]">
                          <tbody>
                            {Object.entries(rel.parts || {}).map(([k, p]) => (
                              <tr key={k} className="border-t border-white/10">
                                <td className="py-1 pr-3 text-[#B6C2D4] whitespace-nowrap">{relLabels[k] || k}</td>
                                <td className="py-1 pr-3 text-[#E2E8F0]">{p.detail}</td>
                                <td className="py-1 text-right font-mono text-white whitespace-nowrap">{p.points} / {p.weight}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                        {rel.reason && <p className="mt-2 text-[13px] text-[#B6C2D4]">The model’s reason: “{rel.reason}”</p>}
                        {rel.held_low_by_model && (
                          <p className="mt-1 text-[13px] text-[#FBBF24]">
                            The parts add up to {rel.before_cap}, but the model read this as low, which holds the score at 44.
                          </p>
                        )}
                        {rel.model_level && rel.level !== rel.model_level && !rel.held_low_by_model && (
                          <p className="mt-1 text-[13px] text-[#FBBF24]">
                            The model alone rated this {rel.model_level}; the counted facts make it {rel.level}.
                          </p>
                        )}
                      </details>
                    ) : null;
                    const libEntry = actions.find((a) => a.action_id === offer.recommended_action_id);
                    const rows = [
                      ['What it is', acted && libEntry ? whatItIs(libEntry) : null],
                      ['Rule matched', offer.trigger_name ? `${offer.trigger_id ? `${offer.trigger_id} · ` : ''}${offer.trigger_name}` : 'None of our rules'],
                      acted
                        ? ['The plan', `${offer.recommended_action_name}${
                            offer.proposed_start
                              ? `, starting ${new Date(offer.proposed_start).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}`
                              : ''
                          }${offer.audience?.size ? `, reaching about ${offer.audience.size.toLocaleString('en-IN')} members` : ''}.`]
                        : ['Why no action', cov
                            ? `Our own campaign “${cov.name}” (${day(cov.start)} to ${day(cov.end)}${cov.status ? `, ${cov.status.toLowerCase()}` : ''}) already answers this offer, so nothing extra is needed.`
                            : rest || null],
                      ['Relevance', relevanceRow],
                      ['Where', hasGeo
                        ? `${offer.geo?.rr_stores_overlap || 0} of our stores: ${(offer.geo?.breakdown || []).map((m) => `${m.metro} (${m.rr_stores})`).join(', ')}.`
                        : null],
                      ['Note', acted && offer.reason_note ? withOfferLinks(offer.reason_note.charAt(0).toUpperCase() + offer.reason_note.slice(1)) : null],
                    ].filter(([, v]) => v);
                    return (
                      <dl className="bg-black/35 border border-white/10 rounded-xl p-4 space-y-2.5 text-[14px] leading-snug">
                        {rows.map(([k, v]) => (
                          <div key={k} className="flex gap-3">
                            <dt className="w-28 shrink-0 text-[#8A99AE]">{k}</dt>
                            <dd className="text-[#E2E8F0]">{v}</dd>
                          </div>
                        ))}
                      </dl>
                    );
                  })()}

                  {/* Guardrails: every counter-move the agent costed, and the rule that stopped each one that was stopped. */}
                  {(offer.candidates || []).some((c) => c.action_id !== 'A00') && (
                    <div className="bg-black/35 border border-white/10 rounded-xl p-4 space-y-2">
                      <div className="text-[13px] font-bold text-[#B6C2D4]">
                        Rules check: every counter-move the agent considered
                      </div>
                      <ul className="space-y-1.5 text-[14px] leading-snug">
                        {(offer.candidates || []).filter((c) => c.action_id !== 'A00').map((c) => {
                          const blocks = c.blocks || [];
                          const chosen = c.action_id === offer.recommended_action_id;
                          return (
                            <li key={c.action_id} className="flex gap-2">
                              <span className={`shrink-0 font-bold ${blocks.length ? 'text-[#F87171]' : 'text-[#34D399]'}`}>
                                {blocks.length ? 'Blocked' : 'Passed'}
                              </span>
                              <span className="text-[#E2E8F0]">
                                <span className="font-semibold text-white">{c.name}</span>
                                {chosen ? ' (recommended)' : ''}
                                {blocks.length > 0 && <span className="text-[#CBD5E1]">: {blocks.join("; ")}</span>}
                              </span>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}
                </motion.div>
              )}

              {activeTab === 'ECONOMICS' && (
                <motion.div
                  key="econ"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  className="space-y-4"
                >
                  {/* Who the counter-move reaches */}
                  {/* The * note under the tiles: the audience sum in plain words (segment codes and "x national" taken out). */}
                  <div className={`grid ${hasParticipation ? 'grid-cols-3' : 'grid-cols-2'} gap-2.5 text-xs`}>
                    <div className="bg-black/40 border border-white/10 rounded-xl p-3">
                      <div className="text-[10px] text-[#8A99AE]">
                        <Tip text="The loyalty members this counter-move is aimed at: the member group set for this counter-move, limited to the regions where the competitor's offer runs. The working is in the note marked * below.">
                          Members targeted *
                        </Tip>
                      </div>
                      <div className="font-mono text-sm font-black text-white mt-0.5">
                        {(offer.audience_capture?.eligible_pool || 0).toLocaleString('en-IN')}
                      </div>
                    </div>
                    <div className="bg-black/40 border border-white/10 rounded-xl p-3">
                      <div className="text-[10px] text-[#8A99AE]">
                        <Tip text="The members who actually receive the message. A small share of the targeted members is deliberately sent nothing, so we can compare the two groups afterwards and see what the counter-move really added. The working is in the note marked ** below.">
                          Will be messaged **
                        </Tip>
                      </div>
                      <div className="font-mono text-sm font-black text-white mt-0.5">
                        {(offer.audience_capture?.reachable_after_holdout || 0).toLocaleString('en-IN')}
                      </div>
                    </div>
                    {hasParticipation && (
                      <div className="bg-[#10B981]/15 border border-[#10B981]/40 rounded-xl p-3">
                        <div className="text-[10px] text-[#6EE7B7]">
                          <Tip align="right" text="Members expected to take up the offer, from the lowest to the highest participation rate this counter-move has seen before.">
                            Expected to take part
                          </Tip>
                        </div>
                        <div className="font-mono text-sm font-black text-[#34D399] mt-0.5">
                          {(offer.audience_capture?.est_participants_low || 0).toLocaleString('en-IN')} –{' '}
                          {(offer.audience_capture?.est_participants_high || 0).toLocaleString('en-IN')}
                        </div>
                      </div>
                    )}
                  </div>
                  {offer.audience?.basis && (
                    <p className="text-[13px] leading-snug text-[#A7B4C6]">
                      <span className="font-bold text-white">* Where this number comes from:</span>{' '}
                      {String(offer.audience.basis)
                        .replace(/\bS\d+\s+/g, '')
                        .replace(/\((\d[\d,]*)\)/g, (_, n) => `(${Number(n.replace(/,/g, '')).toLocaleString('en-IN')} members)`)
                        .replace(/\s+x national\s*=\s*[\d,]+/, ', in every region we operate in')
                        .replace(/\s+x\s+(\d+%) of members are in regions ([^;]+)/, ', of whom $1 are in the regions this offer runs in ($2)')}
                      . Source: our loyalty member segments.
                    </p>
                  )}
                  {offer.audience_capture?.reachable_after_holdout > 0 && holdoutPct != null && (
                    <p className="text-[13px] leading-snug text-[#A7B4C6]">
                      <span className="font-bold text-white">** Why fewer are messaged:</span>{' '}
                      {holdoutPct}% of the targeted members
                      {offer.audience?.holdout?.size ? ` (${offer.audience.holdout.size.toLocaleString('en-IN')})` : ''} are kept as a
                      comparison group and sent nothing. After the counter-move, their visits are compared with everyone else's to show
                      what the counter-move really added. The other {(offer.audience_capture.reachable_after_holdout).toLocaleString('en-IN')} get
                      the message. Source: our measurement rule R07.
                    </p>
                  )}

                  {/* What it costs and returns, in three cases */}
                  {economics && (
                    <div className="space-y-3 bg-black/40 border border-white/10 rounded-2xl p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <div className="flex bg-black/60 p-1 rounded-xl border border-white/10">
                            {[
                              { id: 'LOW', label: 'Cautious' },
                              { id: 'MID', label: 'Expected' },
                              { id: 'HIGH', label: 'Optimistic' },
                            ].map((sc) => (
                              <button
                                key={sc.id}
                                type="button"
                                onClick={() => {
                                  setScenario(sc.id);
                                  setCustomParticipation(null);
                                }}
                                className={`text-xs px-3 py-1 rounded-lg transition cursor-pointer ${
                                  scenario === sc.id
                                    ? 'bg-[#3B82F6] text-white font-extrabold'
                                    : 'text-[#8A99AE] hover:text-white'
                                }`}
                              >
                                {sc.label}
                              </button>
                            ))}
                          </div>
                          <span className="text-[#8A99AE]">
                            <Tip text={`We ran this counter-move ${economics.pastPlays} time${economics.pastPlays === 1 ? '' : 's'} before. Cautious is how it did on a weak run, Expected on a typical run, Optimistic on a strong run.`}>
                              <span className="text-[13px]">Based on {economics.pastPlays} past run{economics.pastPlays === 1 ? '' : 's'} of this counter-move: weak, typical or strong result</span>
                            </Tip>
                          </span>
                        </div>
                        {hasParticipation && (
                          <span className="font-mono text-xs text-[#7DB0FF]">
                            {economics.activeParticipation}% take part ({economics.participants.toLocaleString('en-IN')} members)
                          </span>
                        )}
                      </div>

                      {hasParticipation && (
                        <input
                          type="range"
                          aria-label="Share of messaged members who take part"
                          min="0"
                          max="25"
                          step="0.5"
                          value={economics.activeParticipation}
                          onChange={(e) => setCustomParticipation(parseFloat(e.target.value))}
                          className="w-full accent-[#3B82F6] cursor-pointer"
                        />
                      )}

                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                        <div className="bg-black/50 border border-white/10 rounded-xl p-2.5">
                          <div className="text-[10px] text-[#8A99AE]">
                            <Tip align="left" text="Fixed set-up cost, plus the cost of sending the messages, plus rewards given to members who take part, plus any media budget.">Cost</Tip>
                          </div>
                          <div className={`font-mono font-black text-white`}>₹{economics.totalCost.toLocaleString('en-IN')}</div>
                        </div>
                        <div className="bg-black/50 border border-white/10 rounded-xl p-2.5">
                          <div className="text-[10px] text-[#8A99AE]">
                            <Tip align="left" text="Sales the counter-move is expected to add on top of a normal week, estimated from what past runs of this counter-move returned.">Extra revenue</Tip>
                          </div>
                          <div className={`font-mono font-black text-white`}>₹{economics.incrementalRevenue.toLocaleString('en-IN')}</div>
                        </div>
                        <div className="bg-black/50 border border-white/10 rounded-xl p-2.5">
                          <div className="text-[10px] text-[#8A99AE]">
                            <Tip align="left" text="30% of the extra revenue (the margin assumed on promo visits), minus the cost of the counter-move.">Profit</Tip>
                          </div>
                          <div className={`font-mono font-black ${economics.incrementalProfit >= 0 ? 'text-[#34D399]' : 'text-[#FBBF24]'}`}>{economics.incrementalProfit >= 0 ? '+' : '−'}₹{Math.abs(economics.incrementalProfit).toLocaleString('en-IN')}</div>
                        </div>
                        <div className="bg-black/50 border border-white/10 rounded-xl p-2.5">
                          <div className="text-[10px] text-[#8A99AE]">
                            <Tip align="right" text="Profit as a share of cost. Above 0% the counter-move pays for itself; below 0% it loses money inside its own window.">ROI</Tip>
                          </div>
                          <div className={`font-mono font-black ${economics.roiPct >= 0 ? 'text-[#34D399]' : 'text-[#FBBF24]'}`}>{economics.roiPct}%</div>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs pt-1 text-[#CBD5E1]">
                        <Tip text="At a 30% margin, every rupee spent has to bring back ₹3.33 of revenue for the counter-move to pay for itself.">
                          <span>
                            ₹{economics.revPerCostRupee} of revenue per ₹1 spent; break-even is ₹3.33
                          </span>
                        </Tip>
                        <span
                          className={`text-[10px] font-black px-2.5 py-0.5 rounded-full ${
                            economics.breaksEven ? 'bg-[#10B981]/20 text-[#34D399]' : 'bg-[#FBBF24]/20 text-[#FBBF24]'
                          }`}
                        >
                          {economics.breaksEven ? 'Pays for itself' : 'Loses money: a defensive counter-move'}
                        </span>
                      </div>
                    </div>
                  )}
                </motion.div>
              )}

              {activeTab === 'EVIDENCE' && (
                <motion.div
                  key="ev"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  className="space-y-3"
                >
                  {(offer.evidence_items || []).map((ev) => (
                    <div
                      key={ev.signal_id}
                      className="bg-black/40 border border-white/10 rounded-xl p-3.5 text-xs space-y-1"
                    >
                      <div className="flex justify-between text-[10px] font-bold uppercase text-[#7DB0FF]">
                        <span>
                          {ev.signal_id} • {ev.channel}
                        </span>
                        <span>{(ev.received_at || '').slice(0, 16).replace('T', ' ')}</span>
                      </div>
                      {ev.subject && <div className="font-bold text-white">{ev.subject}</div>}
                      {ev.account && <div className="text-[#8A99AE]">{ev.account}</div>}
                      <p className="text-[#CBD5E1] leading-relaxed whitespace-pre-line">{ev.text}</p>
                      {/^https:\/\//.test(ev.source_url || '') && (
                        <a href={ev.source_url} target="_blank" rel="noopener noreferrer" className="text-[#7DB0FF] underline">
                          Open the source
                        </a>
                      )}
                    </div>
                  ))}

                  {/* Competitor posters: the image (when the API signs a link) and the text read from it */}
                  <div className="bg-black/40 border border-dashed border-[#3B82F6]/45 rounded-xl p-4 text-xs space-y-3">
                    <div className="font-bold text-[#7DB0FF]">Competitor posters</div>
                    {(offer.posters_detail || []).length === 0 && (
                      <p className="text-[#8A99AE]">No poster is attached to this offer.</p>
                    )}

                    {(offer.posters_detail || []).map((p) => (
                      <div key={p.poster_id} className="space-y-1 text-[#CBD5E1]">
                        {p.image_url && (
                          <img
                            src={p.image_url}
                            alt={`Competitor poster ${p.poster_id}`}
                            className="max-h-96 rounded-lg border border-white/15 object-contain"
                          />
                        )}
                        <div className="font-bold text-white">
                          {p.poster_id}: {p.extracted?.headline}
                        </div>
                        <p>{p.extracted?.subline}</p>
                        <div className="text-[11px] text-[#8A99AE]">
                          Terms: {p.extracted?.key_terms || '-'}
                        </div>
                      </div>
                    ))}
                  </div>
                </motion.div>
              )}

              {activeTab === 'COPY' && (
                <motion.div
                  key="copy"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  className="space-y-3"
                >
                  {copyEntries.length > 0 ? (
                    copyEntries.map(([channel, text]) => (
                      <div
                        key={channel}
                        className="bg-black/40 border border-white/10 rounded-xl p-4 text-xs space-y-1.5"
                      >
                        <div className="flex justify-between text-[10px] font-bold uppercase text-[#7DB0FF]">
                          <span>{channel}</span>
                          <span>
                            {String(text).length} chars • Draft {offer.draft.status || ''}
                          </span>
                        </div>
                        <p className="text-white leading-relaxed">{text}</p>
                      </div>
                    ))
                  ) : (
                    <div className="text-xs text-[#8A99AE] bg-black/30 border border-white/10 rounded-xl p-4">
                      No customer message has been drafted for this decision
                      {offer.draft?.note ? `: ${offer.draft.note}.` : '.'}
                    </div>
                  )}
                  {(offer.draft?.findings || []).map((f, i) => (
                    <div key={i} className="flex items-start gap-1.5 text-[11px] text-[#FBBF24]">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                      <span>{f}</span>
                    </div>
                  ))}
                </motion.div>
              )}

              {activeTab === 'SIGNOFFS' && (
                <motion.div
                  key="signoffs"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  className="space-y-3"
                >
                  {signoffs.length === 0 && (
                    <div className="text-xs text-[#8A99AE] bg-black/30 border border-white/10 rounded-xl p-4">
                      No other party has to sign this counter-move off.
                    </div>
                  )}
                  {signoffs.map((s) => {
                    const mine = isOpen(offer) && s.status !== 'signed' && (s.signed_by_roles || []).includes(user.role);
                    const late = (offer.overdue_signoffs || []).includes(s.id);
                    const f = signForm[s.id] || {};
                    return (
                      <div key={s.id} className="bg-black/40 border border-white/10 rounded-xl p-3.5 text-xs space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-bold text-white">
                            {s.party} <span className="font-mono text-[#8A99AE]">({s.rule})</span>
                          </span>
                          <span
                            className={`text-[10px] font-black uppercase px-2.5 py-0.5 rounded-full ${
                              s.status === 'signed' ? 'bg-[#10B981]/20 text-[#34D399]' : 'bg-[#3B82F6]/20 text-[#7DB0FF]'
                            }`}
                          >
                            {s.status}
                            {late ? ' • overdue' : ''}
                          </span>
                        </div>
                        <p className="text-[#CBD5E1]">
                          {s.reason}
                          {s.due_at ? ` Due ${fmtWhen(s.due_at)}.` : ''}
                        </p>
                        {s.by && (
                          <p className="text-[#8A99AE]">
                            By {s.by}{s.role && s.role !== s.by ? ` (${s.role})` : ''}: {s.note}
                          </p>
                        )}
                        {mine && (
                          <div className="space-y-2 pt-1">
                            <input
                              type="text"
                              aria-label={`Note for the ${s.party} sign-off`}
                              placeholder="Note (required)"
                              value={f.note || ''}
                              onChange={(e) => setSignField(s.id, 'note', e.target.value)}
                              className="w-full bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#3B82F6]"
                            />
                            {s.id === 'template_registration' && (
                              <div className="grid grid-cols-2 gap-2">
                                <input
                                  type="text"
                                  aria-label="DLT template id"
                                  placeholder="DLT template id (SMS)"
                                  value={f.dlt || ''}
                                  onChange={(e) => setSignField(s.id, 'dlt', e.target.value)}
                                  className="bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#3B82F6]"
                                />
                                <input
                                  type="text"
                                  aria-label="WhatsApp template name"
                                  placeholder="WhatsApp template name"
                                  value={f.wa || ''}
                                  onChange={(e) => setSignField(s.id, 'wa', e.target.value)}
                                  className="bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#3B82F6]"
                                />
                              </div>
                            )}
                            <div className="flex gap-2">
                              <button
                                type="button"
                                disabled={signing}
                                onClick={() => handleSign(s, 'sign')}
                                className="px-4 py-2 rounded-xl bg-gradient-to-r from-[#10B981] to-[#059669] disabled:opacity-40 text-white font-extrabold text-xs cursor-pointer"
                              >
                                Sign
                              </button>
                              <button
                                type="button"
                                disabled={signing}
                                onClick={() => handleSign(s, 'decline')}
                                className="px-4 py-2 rounded-xl bg-white/5 border border-white/15 disabled:opacity-40 text-[#FF8A9B] font-extrabold text-xs cursor-pointer"
                              >
                                Decline
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                  {signError && <div className="text-[11px] text-[#FF8A9B]">{signError}</div>}
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          {/* Sticky Bottom Sign-Off Footer */}
          <div className="p-5 bg-black/65 border-t border-white/10 space-y-3 shrink-0">
            {warnings.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[13px] font-bold uppercase tracking-wider text-[#FBBF24]">
                  <Tip text="Things to check before you decide. They do not block approval. A rule number or “Check” means the system’s own rules raised it. “Agent’s note” is a comment the AI agent wrote in its own words, and it may repeat the checks above it.">
                    <span className="inline-flex items-center gap-1.5">
                      <AlertTriangle className="w-4 h-4" /> {pending ? 'Check before you decide' : 'Notes on this offer'} ({warnings.length})
                    </span>
                  </Tip>
                </div>
                <ul aria-label="Warnings on this decision" className="space-y-2 text-[15px] leading-snug">
                  {warnings.map((w, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <span
                        className={`shrink-0 text-xs font-bold px-2 py-0.5 rounded-md whitespace-nowrap ${
                          w.source === 'agent' ? 'bg-white/10 text-[#CBD5E1]' : 'bg-[#FBBF24]/20 text-[#FBBF24]'
                        }`}
                      >
                        {w.label}
                      </span>
                      <span className={w.source === 'agent' ? 'text-[#A7B4C6] italic' : 'text-[#F1F5F9]'}>{withOfferLinks(w.text)}
                        {/^Poster PST-/.test(w.text) && (offer.posters_detail || []).length > 0 && (
                          <button type="button" onClick={() => setActiveTab('EVIDENCE')} className="ml-2 font-bold underline text-[#7DB0FF] cursor-pointer not-italic">
                            View poster
                          </button>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {offer.status !== 'pending_approval' ? (
              <div className="text-xs text-[#CBD5E1]">
                {offer.approval?.outcome
                  ? `Logged: ${offer.approval.outcome.toUpperCase()} by ${offer.approval.approver}${offer.approval.role && offer.approval.role !== offer.approval.approver ? ` (${offer.approval.role})` : ''} — “${offer.approval.reason}”`
                  : offer.status === 'logged'
                  ? 'Auto-logged as Do Nothing (A00).'
                  : `${STATUS_LABELS[offer.status] || offer.status}: no decision can be recorded here yet.`}
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-2.5">
                <div className="flex gap-2">
                  {[
                    { id: 'approve', label: 'Approve', icon: CheckCircle2, hint: `Run the recommended counter-move: ${offer.recommended_action_name}` },
                    { id: 'edit', label: 'Approve a different counter-move', icon: Edit3, hidden: validAlternatives.length === 0,
                      hint: 'Respond to this offer, but with one of the other counter-moves the agent costed instead of the recommended one' },
                    { id: 'reject', label: 'Reject', icon: XCircle, hint: 'Do not respond to this offer' },
                  ].filter((btn) => !btn.hidden).map((btn) => {
                    const Icon = btn.icon;
                    const active = outcome === btn.id;
                    return (
                      <button
                        key={btn.id}
                        type="button"
                        title={btn.hint}
                        onClick={() => {
                          setOutcome(btn.id);
                          setReason(null);
                        }}
                        className={`flex-1 flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl border text-xs font-extrabold transition cursor-pointer disabled:opacity-35 ${
                          active
                            ? 'bg-[#3B82F6]/25 border-[#3B82F6] text-white'
                            : 'bg-white/5 border-white/10 text-[#8A99AE] hover:text-white'
                        }`}
                      >
                        <Icon className="w-3.5 h-3.5" /> {btn.label}
                      </button>
                    );
                  })}
                </div>

                {outcome === 'edit' && (
                  <label className="block text-[13px] text-[#B6C2D4]">
                    Instead of {offer.recommended_action_name}, run:
                  <select
                    value={editActionId}
                    onChange={(e) => setEditActionId(e.target.value)}
                    className="mt-1 w-full bg-black/70 border border-white/15 rounded-xl px-3 py-2 text-[13px] text-white"
                  >
                    {validAlternatives.map((c) => (
                      <option key={c.action_id} value={c.action_id}>
                        {c.name} (₹{c.cost?.total_inr?.toLocaleString('en-IN')})
                      </option>
                    ))}
                  </select>
                  </label>
                )}

                {outcome !== 'reject' &&
                  acknowledge.map((a) => (
                    <div key={a.rule} className="flex items-start gap-2 text-[15px] leading-snug text-[#E2E8F0] bg-[#FBBF24]/10 border border-[#FBBF24]/30 rounded-xl p-3">
                      <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-[#FBBF24]" />
                      {(() => {
                        // R04 (same members, same week): list the other waiting counter-moves by what we would send and whom it answers.
                        const others = a.rule === 'R04'
                          ? [...new Set(String(a.text).match(/\b(?:LIVE-|SIM-)?[A-Z]{2}-?\d{2}\b/g) || [])].map((id) => offersById[id]).filter(Boolean)
                          : [];
                        if (!others.length) return <span>{withOfferLinks(a.text)} Approving confirms you have seen this.</span>;
                        return (
                          <details className="flex-1">
                            <summary className="cursor-pointer">
                              Heads-up: if {others.length === 1 ? 'one other waiting counter-move is' : `the ${others.length} other waiting counter-moves are`} also
                              approved, these members get {others.length + 1} messages from us in one week.{' '}
                              <span className="underline text-[#7DB0FF]">See which</span>
                            </summary>
                            <ul className="mt-1.5 ml-4 list-disc space-y-0.5 text-[14px] text-[#CBD5E1]">
                              {others.map((o) => (
                                <li key={o.offer_id} title={o.summary}>
                                  <span className="font-semibold text-white">{o.recommended_action_name}</span>, our answer to {o.brand}
                                </li>
                              ))}
                            </ul>
                            <p className="mt-1.5 text-[14px] text-[#CBD5E1]">
                              Nothing is blocked. When you decide on those, approve only what is worth sending or delay some.
                            </p>
                          </details>
                        );
                      })()}
                    </div>
                  ))}

                <div className="text-[13px] text-[#B6C2D4]">
                  {outcome === 'reject'
                    ? 'Your reason for rejecting (saved in the audit log, and the agent learns from it):'
                    : 'Your reason (saved in the audit log). A suggestion is filled in; edit it if you like:'}
                </div>
                <div className="flex flex-col sm:flex-row gap-2">
                  <input
                    type="text"
                    required
                    aria-label="Reason for this decision"
                    placeholder={
                      outcome === 'reject'
                        ? 'Why are you rejecting it? The agent keeps this as a lesson'
                        : `Your reason, recorded as ${user.name} (${user.role})`
                    }
                    value={reasonText}
                    onChange={(e) => setReason(e.target.value)}
                    className="flex-1 bg-black/60 border border-white/15 rounded-xl px-3.5 py-2.5 text-xs text-white focus:outline-none focus:border-[#3B82F6]"
                  />
                  <button
                    type="submit"
                    disabled={submitting || !roleAuthorized || blockedBySignoff}
                    className="px-5 py-2.5 rounded-xl bg-[#2563EB] hover:brightness-110 disabled:opacity-35 text-white font-extrabold text-xs transition cursor-pointer shrink-0"
                  >
                    {submitting ? 'Logging…' : { approve: 'Confirm approval', edit: 'Confirm this counter-move', reject: 'Confirm rejection' }[outcome]}
                  </button>
                </div>

                {!roleAuthorized && (
                  <div className="flex items-center gap-1.5 text-[11px] text-[#FF8A9B]">
                    <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
                    <span>
                      Rule R01: this counter-move needs {requiredTier || 'a cost approver'} or above. Your role ({user.role})
                      cannot approve, switch or reject it.
                    </span>
                  </div>
                )}
                {roleAuthorized && blockedBySignoff && (
                  <div className="flex items-center gap-1.5 text-[11px] text-[#FBBF24]">
                    <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
                    <span>
                      Waiting on sign-off from: {unsigned.map((s) => s.party).join(', ')}. You can still reject.
                    </span>
                  </div>
                )}

                {errorMsg && <div className="text-[11px] text-[#FF8A9B]">{errorMsg}</div>}
              </form>
            )}
          </div>
        </motion.div>
      </motion.div>
    </AnimatePresence>
  );
}