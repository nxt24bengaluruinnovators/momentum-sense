// src/components/DecisionModal.jsx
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
  ArrowUpRight,
  ClipboardCheck,
} from 'lucide-react';
import { ROLES, STATUS_LABELS, isOpen, calculatePlayEconomics, confidenceBadge } from '../services/radarApi';
import { FireHeatBadge } from './Tilt3D';

const MODAL_TABS = [
  { id: 'RELEVANCY', label: 'Relevancy & Geo', icon: GitCompare },
  { id: 'ECONOMICS', label: 'Audience & ROI', icon: Calculator },
  { id: 'EVIDENCE', label: 'Evidence & Posters', icon: FileText },
  { id: 'COPY', label: 'Customer Copy', icon: MessageSquare },
  { id: 'SIGNOFFS', label: 'Sign-offs', icon: ClipboardCheck },
];

export default function DecisionModal({
  offer,
  allDecisions = [],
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
  const [reason, setReason] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [acked, setAcked] = useState([]);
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
      setReason('');
      setErrorMsg('');
      setAcked([]);
      setSignForm({});
      setSignError('');
    }
    // Keyed on the offer's id: the page re-reads the offer after a sign-off, and that must not reset the form.
  }, [offer?.offer_id]);

  const relatedCompetitorOffers = useMemo(() => {
    if (!offer) return [];
    const currentMetros = new Set(offer.geo?.metros || []);
    return allDecisions.filter((other) => {
      if (other.offer_id === offer.offer_id) return false;
      const sameTrigger = other.trigger_id && other.trigger_id === offer.trigger_id;
      const sharedMetros = (other.geo?.metros || []).filter((m) => currentMetros.has(m));
      return sameTrigger || (sharedMetros.length >= 3 && other.status === 'pending_approval');
    });
  }, [offer, allDecisions]);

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
  const fmtWhen = (iso) => (iso || '').replace('T', ' ').slice(0, 16);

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
        reason,
        actionId: outcome === 'edit' ? editActionId : undefined,
        acknowledged: acked,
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
          className={`w-full max-w-3xl rounded-3xl overflow-hidden flex flex-col max-h-[90vh] ${
            heat.tier === 'BLAZING' ? 'fire-blazing' : 'fire-warm'
          }`}
        >
          {/* Top Modal Header */}
          <div className="p-6 pb-4 border-b border-white/10 space-y-3">
            <div className="flex items-start justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs font-black px-2.5 py-0.5 rounded-lg bg-[#FF6B00]/20 text-[#FF9E44] border border-[#FF6B00]/40">
                  {offer.offer_id}
                </span>
                <span className="text-xs font-extrabold text-white">{offer.brand}</span>
                <FireHeatBadge heat={heat} />
              </div>
              <button
                onClick={onClose}
                className="p-1.5 rounded-xl bg-white/5 hover:bg-white/15 text-[#B8A394] hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <h2 className="text-base font-extrabold text-white leading-snug">{offer.summary}</h2>

            <div className="flex flex-wrap items-center justify-between gap-2 bg-black/40 border border-white/10 rounded-xl px-4 py-2.5 text-xs">
              <div>
                <span className="text-[#9C887B] mr-2">Recommended Play:</span>
                <strong className="text-white">
                  {offer.recommended_action_id} — {offer.recommended_action_name}
                </strong>
              </div>
              <span className="font-mono font-black text-sm text-[#FF8A00]">
                ₹{offer.cost_inr.toLocaleString('en-IN')}
              </span>
            </div>

            {/* Top Horizontal Headings inside Modal to switch sections without scrolling */}
            <div className="flex gap-1.5 pt-1 overflow-x-auto">
              {MODAL_TABS.map((t) => {
                const Icon = t.icon;
                const active = activeTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setActiveTab(t.id)}
                    className={`relative flex items-center gap-1.5 text-xs font-bold px-2.5 py-2 rounded-xl transition cursor-pointer shrink-0 ${
                      active ? 'text-white' : 'text-[#9C887B] hover:text-white'
                    }`}
                  >
                    {active && (
                      <motion.div
                        layoutId="modalTopHeading"
                        className="absolute inset-0 bg-gradient-to-r from-[#FF3B1D]/30 to-[#FF7A00]/30 border border-[#FF6B00]/50 rounded-xl"
                      />
                    )}
                    <span className="relative z-10 flex items-center gap-1.5">
                      <Icon className="w-3.5 h-3.5 text-[#FF8A00]" />
                      {t.label}
                      {t.id === 'SIGNOFFS' && unsigned.length > 0 && (
                        <span className="ml-0.5 min-w-[16px] h-4 px-1 rounded-full bg-[#FF6B00] text-white text-[10px] font-black flex items-center justify-center">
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
          <div className="p-6 overflow-y-auto flex-1 space-y-4">
            <AnimatePresence mode="wait">
              {activeTab === 'RELEVANCY' && (
                <motion.div
                  key="rel"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  className="space-y-4"
                >
                  <p className="text-xs text-[#D6C6B9] leading-relaxed bg-black/35 border border-white/10 rounded-xl p-3.5">
                    {offer.justification}
                  </p>

                  {offer.covered_by && (
                    <div className="bg-[#10B981]/15 border border-[#10B981]/40 rounded-xl p-3 text-xs text-[#6EE7B7]">
                      <strong>Covered by Roast Republic:</strong> {offer.covered_by.name} (
                      {offer.covered_by.campaign_id}, {offer.covered_by.start} – {offer.covered_by.end}).
                    </div>
                  )}

                  {/* Other Relevant Competitor Campaigns */}
                  <div className="space-y-2">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-[#FF9E44]">
                      Cross-Campaign Relevancy &amp; Cooldown Check
                    </div>
                    {relatedCompetitorOffers.length === 0 ? (
                      <div className="text-xs text-[#9C887B] bg-black/30 border border-white/10 rounded-xl p-3">
                        No competing signals collide with Trigger {offer.trigger_id}.
                      </div>
                    ) : (
                      relatedCompetitorOffers.map((rel) => (
                        <div
                          key={rel.offer_id}
                          className="flex items-center justify-between gap-3 bg-[#FF6B00]/15 border border-[#FF6B00]/40 rounded-xl p-3 text-xs"
                        >
                          <div>
                            <span className="font-mono font-black text-[#FF8A00] mr-1.5">
                              {rel.offer_id}
                            </span>
                            <strong className="text-white">{rel.brand}:</strong>{' '}
                            <span className="text-[#E6D7CB]">{rel.summary}</span>
                          </div>
                          <button
                            type="button"
                            onClick={() => onSelectOffer(rel)}
                            className="shrink-0 inline-flex items-center gap-1 text-[11px] font-extrabold text-[#FF9E44] hover:underline cursor-pointer"
                          >
                            Switch <ArrowUpRight className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>

                  {/* Geo Store Overlap Grid */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-[#FF9E44]">
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="w-3.5 h-3.5" /> Geo Footprint ({offer.geo?.rr_stores_overlap || 0} RR Stores)
                      </span>
                      <span>
                        {(offer.geo?.rr_members_overlap || 0).toLocaleString('en-IN')} Active RR Members
                      </span>
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                      {(offer.geo?.breakdown || []).map((m) => (
                        <div
                          key={m.metro}
                          className="bg-black/40 border border-white/10 rounded-xl px-3 py-2 text-xs flex items-center justify-between"
                        >
                          <span className="font-bold text-white">{m.metro}</span>
                          <span className="font-mono text-[11px] text-[#B8A394]">
                            {m.rr_stores} stores
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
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
                  {/* 4-Stage Audience Capture Funnel */}
                  <div className="space-y-2">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-[#FF9E44] flex items-center gap-1.5">
                      <Users className="w-3.5 h-3.5" /> Approximate Audience Capture Funnel
                    </div>
                    <div className="grid grid-cols-3 gap-2.5 text-xs">
                      <div className="bg-black/40 border border-white/10 rounded-xl p-3">
                        <div className="text-[10px] text-[#9C887B]">1. Geo Segment Pool</div>
                        <div className="font-mono text-sm font-black text-white mt-0.5">
                          {(offer.audience_capture?.eligible_pool || 0).toLocaleString('en-IN')}
                        </div>
                      </div>
                      <div className="bg-black/40 border border-white/10 rounded-xl p-3">
                        <div className="text-[10px] text-[#9C887B]">2. Reachable (-10% R07)</div>
                        <div className="font-mono text-sm font-black text-white mt-0.5">
                          {(offer.audience_capture?.reachable_after_holdout || 0).toLocaleString('en-IN')}
                        </div>
                      </div>
                      <div className="bg-[#10B981]/15 border border-[#10B981]/40 rounded-xl p-3">
                        <div className="text-[10px] text-[#6EE7B7]">3. Est. Active Capture</div>
                        <div className="font-mono text-sm font-black text-[#34D399] mt-0.5">
                          {(offer.audience_capture?.est_participants_low || 0).toLocaleString('en-IN')} –{' '}
                          {(offer.audience_capture?.est_participants_high || 0).toLocaleString('en-IN')}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Interactive ROI Formula Calculator */}
                  {economics && offer.recommended_action_id !== 'A00' ? (
                    <div className="space-y-3 bg-black/40 border border-white/10 rounded-2xl p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex bg-black/60 p-1 rounded-xl border border-white/10">
                          {[
                            { id: 'LOW', label: 'Low (p25)' },
                            { id: 'MID', label: 'Mid (Median)' },
                            { id: 'HIGH', label: 'High (p75)' },
                          ].map((s) => (
                            <button
                              key={s.id}
                              type="button"
                              onClick={() => {
                                setScenario(s.id);
                                setCustomParticipation(null);
                              }}
                              className={`text-xs px-3 py-1 rounded-lg transition cursor-pointer ${
                                scenario === s.id
                                  ? 'bg-[#FF6B00] text-white font-extrabold'
                                  : 'text-[#9C887B] hover:text-white'
                              }`}
                            >
                              {s.label}
                            </button>
                          ))}
                        </div>
                        <span className="font-mono text-xs text-[#FF9E44]">
                          Participation: {economics.activeParticipation}% (
                          {economics.participants.toLocaleString('en-IN')} members)
                        </span>
                      </div>

                      <input
                        type="range"
                        min="1"
                        max="25"
                        step="0.5"
                        value={economics.activeParticipation}
                        onChange={(e) => setCustomParticipation(parseFloat(e.target.value))}
                        className="w-full accent-[#FF6B00] cursor-pointer"
                      />

                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                        <div className="bg-black/50 border border-white/10 rounded-xl p-2.5">
                          <div className="text-[10px] text-[#9C887B]">Modelled Cost</div>
                          <div className="font-mono font-black text-white">
                            ₹{economics.totalCost.toLocaleString('en-IN')}
                          </div>
                        </div>
                        <div className="bg-black/50 border border-white/10 rounded-xl p-2.5">
                          <div className="text-[10px] text-[#9C887B]">Inc. Revenue</div>
                          <div className="font-mono font-black text-white">
                            ₹{economics.incrementalRevenue.toLocaleString('en-IN')}
                          </div>
                        </div>
                        <div className="bg-black/50 border border-white/10 rounded-xl p-2.5">
                          <div className="text-[10px] text-[#9C887B]">Inc. Profit (30%)</div>
                          <div
                            className={`font-mono font-black ${
                              economics.incrementalProfit >= 0 ? 'text-[#34D399]' : 'text-[#FB7185]'
                            }`}
                          >
                            {economics.incrementalProfit >= 0 ? '+' : ''}₹
                            {economics.incrementalProfit.toLocaleString('en-IN')}
                          </div>
                        </div>
                        <div className="bg-black/50 border border-white/10 rounded-xl p-2.5">
                          <div className="text-[10px] text-[#9C887B]">Modelled ROI</div>
                          <div
                            className={`font-mono font-black ${
                              economics.roiPct >= 0 ? 'text-[#34D399]' : 'text-[#FB7185]'
                            }`}
                          >
                            {economics.roiPct}%
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center justify-between text-xs pt-1 text-[#D6C6B9]">
                        <span>
                          Rev per ₹1 spent: <strong className="font-mono text-white">₹{economics.revPerCostRupee}</strong> (Break-even = <strong>₹3.33</strong>)
                        </span>
                        <span
                          className={`text-[10px] font-black px-2.5 py-0.5 rounded-full ${
                            economics.breaksEven
                              ? 'bg-[#10B981]/20 text-[#34D399]'
                              : 'bg-[#FF6B00]/20 text-[#FF9E44]'
                          }`}
                        >
                          {economics.breaksEven ? 'Above Break-Even' : 'Defensive Retention'}
                        </span>
                      </div>
                    </div>
                  ) : (
                    <div className="text-xs text-[#9C887B] bg-black/30 border border-white/10 rounded-xl p-4">
                      Action A00 (Do Nothing) incurs ₹0 reactive spend.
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
                      <div className="flex justify-between text-[10px] font-bold uppercase text-[#FF9E44]">
                        <span>
                          {ev.signal_id} • {ev.channel}
                        </span>
                        <span>{(ev.received_at || '').slice(0, 16).replace('T', ' ')}</span>
                      </div>
                      {ev.subject && <div className="font-bold text-white">{ev.subject}</div>}
                      {ev.account && <div className="text-[#9C887B]">{ev.account}</div>}
                      <p className="text-[#D6C6B9] leading-relaxed whitespace-pre-line">{ev.text}</p>
                      {/^https:\/\//.test(ev.source_url || '') && (
                        <a href={ev.source_url} target="_blank" rel="noopener noreferrer" className="text-[#FF9E44] underline">
                          Open the source
                        </a>
                      )}
                    </div>
                  ))}

                  {/* Competitor posters: the image (when the API signs a link) and the text read from it */}
                  <div className="bg-black/40 border border-dashed border-[#FF6B00]/45 rounded-xl p-4 text-xs space-y-3">
                    <div className="font-bold text-[#FF9E44]">Competitor posters</div>
                    {(offer.posters_detail || []).length === 0 && (
                      <p className="text-[#9C887B]">No poster is attached to this offer.</p>
                    )}

                    {(offer.posters_detail || []).map((p) => (
                      <div key={p.poster_id} className="space-y-1 text-[#D6C6B9]">
                        {p.image_url && (
                          <img
                            src={p.image_url}
                            alt={`Competitor poster ${p.poster_id}`}
                            className="max-h-64 rounded-lg border border-white/15 object-contain"
                          />
                        )}
                        <div className="font-bold text-white">
                          {p.poster_id}: {p.extracted?.headline}
                        </div>
                        <p>{p.extracted?.subline}</p>
                        <div className="text-[11px] text-[#9C887B]">
                          Terms: {p.extracted?.key_terms || '-'}
                          {p.verified_by_human === false ? ' • Text read by the model, not yet checked by a person' : ''}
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
                  {offer.draft?.copy ? (
                    Object.entries(offer.draft.copy).map(([channel, text]) => (
                      <div
                        key={channel}
                        className="bg-black/40 border border-white/10 rounded-xl p-4 text-xs space-y-1.5"
                      >
                        <div className="flex justify-between text-[10px] font-bold uppercase text-[#FF9E44]">
                          <span>{channel}</span>
                          <span>
                            {String(text).length} chars • Draft {offer.draft.status || ''}
                          </span>
                        </div>
                        <p className="text-white leading-relaxed">{text}</p>
                      </div>
                    ))
                  ) : (
                    <div className="text-xs text-[#9C887B] bg-black/30 border border-white/10 rounded-xl p-4">
                      No customer copy has been drafted for this decision.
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
                    <div className="text-xs text-[#9C887B] bg-black/30 border border-white/10 rounded-xl p-4">
                      No other party has to sign this play off.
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
                            {s.party} <span className="font-mono text-[#9C887B]">({s.rule})</span>
                          </span>
                          <span
                            className={`text-[10px] font-black uppercase px-2.5 py-0.5 rounded-full ${
                              s.status === 'signed' ? 'bg-[#10B981]/20 text-[#34D399]' : 'bg-[#FF6B00]/20 text-[#FF9E44]'
                            }`}
                          >
                            {s.status}
                            {late ? ' • overdue' : ''}
                          </span>
                        </div>
                        <p className="text-[#D6C6B9]">
                          {s.reason}
                          {s.due_at ? ` Due ${fmtWhen(s.due_at)}.` : ''}
                        </p>
                        {s.by && (
                          <p className="text-[#9C887B]">
                            By {s.by} ({s.role}): {s.note}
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
                              className="w-full bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#FF6B00]"
                            />
                            {s.id === 'template_registration' && (
                              <div className="grid grid-cols-2 gap-2">
                                <input
                                  type="text"
                                  aria-label="DLT template id"
                                  placeholder="DLT template id (SMS)"
                                  value={f.dlt || ''}
                                  onChange={(e) => setSignField(s.id, 'dlt', e.target.value)}
                                  className="bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#FF6B00]"
                                />
                                <input
                                  type="text"
                                  aria-label="WhatsApp template name"
                                  placeholder="WhatsApp template name"
                                  value={f.wa || ''}
                                  onChange={(e) => setSignField(s.id, 'wa', e.target.value)}
                                  className="bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-[#FF6B00]"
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
          <div className="p-5 bg-black/65 border-t border-white/10 space-y-3">
            {offer.flags?.length > 0 && (
              <ul
                aria-label="Warnings on this decision"
                className="max-h-28 overflow-y-auto space-y-1.5 pr-1 text-[11px] text-[#FBBF24]"
              >
                {offer.flags.map((flag, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    <span>{flag}</span>
                  </li>
                ))}
              </ul>
            )}

            {offer.status !== 'pending_approval' ? (
              <div className="text-xs text-[#D6C6B9]">
                {offer.approval?.outcome
                  ? `Logged: ${offer.approval.outcome.toUpperCase()} by ${offer.approval.approver} (${offer.approval.role}) — “${offer.approval.reason}”`
                  : offer.status === 'logged'
                  ? 'Auto-logged as Do Nothing (A00).'
                  : `${STATUS_LABELS[offer.status] || offer.status}: no decision can be recorded here yet.`}
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-2.5">
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { id: 'approve', label: 'Accept Play', icon: CheckCircle2 },
                    { id: 'edit', label: 'Switch Play', icon: Edit3, disabled: validAlternatives.length === 0 },
                    { id: 'reject', label: 'Reject', icon: XCircle },
                  ].map((btn) => {
                    const Icon = btn.icon;
                    const active = outcome === btn.id;
                    return (
                      <button
                        key={btn.id}
                        type="button"
                        disabled={btn.disabled}
                        onClick={() => setOutcome(btn.id)}
                        className={`flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl border text-xs font-extrabold transition cursor-pointer disabled:opacity-35 ${
                          active
                            ? 'bg-[#FF6B00]/25 border-[#FF6B00] text-white'
                            : 'bg-white/5 border-white/10 text-[#9C887B] hover:text-white'
                        }`}
                      >
                        <Icon className="w-3.5 h-3.5" /> {btn.label}
                      </button>
                    );
                  })}
                </div>

                {outcome === 'edit' && (
                  <select
                    value={editActionId}
                    onChange={(e) => setEditActionId(e.target.value)}
                    className="w-full bg-black/70 border border-white/15 rounded-xl px-3 py-2 text-xs text-white"
                  >
                    {validAlternatives.map((c) => (
                      <option key={c.action_id} value={c.action_id}>
                        {c.action_id} — {c.name} (₹{c.cost?.total_inr?.toLocaleString('en-IN')})
                      </option>
                    ))}
                  </select>
                )}

                {outcome !== 'reject' &&
                  acknowledge.map((a) => (
                    <label key={a.rule} className="flex items-start gap-2 text-[11px] text-[#E6D7CB] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={acked.includes(a.rule)}
                        onChange={(e) =>
                          setAcked((prev) => (e.target.checked ? [...prev, a.rule] : prev.filter((r) => r !== a.rule)))
                        }
                        className="mt-0.5 accent-[#FF6B00]"
                      />
                      <span>I accept: {a.text}</span>
                    </label>
                  ))}

                <div className="flex flex-col sm:flex-row gap-2">
                  <input
                    type="text"
                    required
                    aria-label="Reason for this decision"
                    placeholder={`Rationale stamped as ${user.name} (${user.role})...`}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    className="flex-1 bg-black/60 border border-white/15 rounded-xl px-3.5 py-2.5 text-xs text-white focus:outline-none focus:border-[#FF6B00]"
                  />
                  <button
                    type="submit"
                    disabled={submitting || !roleAuthorized || blockedBySignoff}
                    className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-[#FF3B1D] to-[#FF7A00] hover:brightness-110 disabled:opacity-35 text-white font-extrabold text-xs transition cursor-pointer shrink-0"
                  >
                    {submitting ? 'Logging...' : `Confirm ${outcome === 'approve' ? 'ACCEPT' : outcome.toUpperCase()}`}
                  </button>
                </div>

                {!roleAuthorized && (
                  <div className="flex items-center gap-1.5 text-[11px] text-[#FF8A9B]">
                    <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
                    <span>
                      Rule R01: this play needs {requiredTier || 'a cost approver'} or above. Your role ({user.role})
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