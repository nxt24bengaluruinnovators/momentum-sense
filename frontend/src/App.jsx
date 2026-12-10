// src/App.jsx
import React, { useState, useEffect, useMemo, useRef } from 'react';
import { motion, AnimatePresence, animate } from 'framer-motion';
import {
  Flame,
  CalendarRange,
  BookOpen,
  FolderSearch,
  ScrollText,
  BadgeCheck,
  LogOut,
  MapPin,
  Users,
  ArrowUpRight,
  Clock,
  TrendingUp,
  CheckCircle2,
  RefreshCw,
  PlayCircle,
  AlertCircle,
  Radio,
  Camera,
  Newspaper,
} from 'lucide-react';
import {
  COMPETITOR_BRANDS,
  ROLES,
  STATUS_LABELS,
  isOpen,
  fetchRadar,
  submitRadarDecision,
  submitSignoff,
  startReplay,
  fetchLiveFeed,
  runAgentOnFeedItem,
  signOut,
  confidenceBadge,
} from './services/radarApi';
import LoginPage from './components/LoginPage';
import DecisionModal from './components/DecisionModal';
import { Tilt3DCard, FireHeatBadge } from './components/Tilt3D';

function RollingNumber({ value, prefix = '', suffix = '', decimals = 0 }) {
  const [display, setDisplay] = useState(value);
  const prevRef = useRef(value);
  useEffect(() => {
    const controls = animate(prevRef.current, value, {
      duration: 0.5,
      onUpdate: (v) => setDisplay(v),
    });
    prevRef.current = value;
    return () => controls.stop();
  }, [value]);
  return (
    <span>
      {prefix}
      {display.toFixed(decimals)}
      {suffix}
    </span>
  );
}

const TOP_HEADINGS = [
  { id: 'RADAR', label: 'Hot Radar', icon: Flame },
  { id: 'EVENTS', label: 'Our Live Ops', icon: CalendarRange },
  { id: 'PLAYBOOK', label: 'Playbook', icon: BookOpen },
  { id: 'ALL', label: 'All Signals', icon: FolderSearch },
  { id: 'FEED', label: 'Live Feed', icon: Radio },
  { id: 'LOG', label: 'Audit Log', icon: ScrollText },
];

export default function App() {
  const [user, setUser] = useState(null);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');

  const [activeHeading, setActiveHeading] = useState('RADAR');
  const [selectedBrandId, setSelectedBrandId] = useState(null);
  const [selectedOfferId, setSelectedOfferId] = useState(null);
  const [toast, setToast] = useState(null);

  // Filters for "All Signals" heading
  const [brandFilter, setBrandFilter] = useState('ALL');
  const [metroFilter, setMetroFilter] = useState('ALL');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [actionFilter, setActionFilter] = useState('');

  // Everything on the page is read from the inbox API; after any decision or sign-off it is read again, so the
  // budget, cooldowns and statuses shown are always the server's, never the browser's own arithmetic.
  const refresh = async () => {
    setLoading(true);
    try {
      setData(await fetchRadar());
      setLoadError('');
    } catch (e) {
      setLoadError(e.message || 'Could not reach the inbox API.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (user) refresh();
  }, [user]);

  // Live feed: read when its tab opens, then every minute while it stays open; every 3 seconds while the agent
  // is reading an item, so its decision appears on the row as soon as the server has it.
  const [feed, setFeed] = useState(null);
  const [feedError, setFeedError] = useState('');
  const [feedLoading, setFeedLoading] = useState(false);
  const [feedSource, setFeedSource] = useState('ALL');
  const [newFeedIds, setNewFeedIds] = useState(() => new Set());
  const [startingId, setStartingId] = useState(null);
  const seenFeedIds = useRef(null);
  const loadFeed = async (fresh = false) => {
    setFeedLoading(true);
    try {
      const f = await fetchLiveFeed(fresh);
      const ids = f.rows.map((r) => r.id);
      if (seenFeedIds.current) setNewFeedIds(new Set(ids.filter((id) => !seenFeedIds.current.has(id))));
      seenFeedIds.current = new Set(ids);
      setFeed(f);
      setFeedError('');
    } catch (e) {
      setFeedError(e.message || 'Could not read the live feed.');
    } finally {
      setFeedLoading(false);
    }
  };
  const agentBusy = !!startingId || !!feed?.agent_busy || (feed?.rows || []).some((r) => r.run === 'running');
  const feedDone = (feed?.rows || []).filter((r) => r.run === 'done').length;
  useEffect(() => {
    if (!user || activeHeading !== 'FEED') return undefined;
    loadFeed();
    const timer = setInterval(() => loadFeed(), agentBusy ? 3000 : 60000);
    return () => clearInterval(timer);
  }, [user, activeHeading, agentBusy]);
  useEffect(() => {
    if (user && feedDone) refresh(); // a new decision: the queue, the budget and the audit log now include it
  }, [user, feedDone]);
  const handleRunAgent = async (row) => {
    setStartingId(row.id);
    try {
      await runAgentOnFeedItem(row.id);
      await loadFeed();
    } catch (e) {
      showToast(e.message || 'Could not start the agent.');
    } finally {
      setStartingId(null);
    }
  };

  const decisions = useMemo(() => data?.decisions || [], [data]);
  const logs = data?.logs || [];
  const budgetRemaining = data?.budget_remaining_inr ?? 0;
  const metroOptions = useMemo(
    () => [...new Set(decisions.flatMap((d) => d.geo?.metros || []))].sort(),
    [decisions]
  );

  // Open offers, the server's highest confidence score first
  const hotQueue = useMemo(() => {
    return decisions
      .filter(isOpen)
      .filter((d) => (!selectedBrandId ? true : d.brand === selectedBrandId))
      .map((d) => ({ ...d, _heat: confidenceBadge(d) }))
      .sort((a, b) => (b._heat.score ?? -1) - (a._heat.score ?? -1));
  }, [decisions, selectedBrandId]);

  const directoryItems = useMemo(() => {
    return decisions.filter((d) => {
      if (brandFilter !== 'ALL' && d.brand !== brandFilter) return false;
      if (metroFilter !== 'ALL' && !(d.geo?.metros || []).includes(metroFilter)) return false;
      if (statusFilter !== 'ALL' && d.status !== statusFilter) return false;
      if (actionFilter && d.recommended_action_id !== actionFilter) return false;
      return true;
    });
  }, [decisions, brandFilter, metroFilter, statusFilter, actionFilter]);

  if (!user) {
    return <LoginPage onVerified={(u) => setUser(u)} />;
  }

  const showToast = (text) => {
    setToast(text);
    setTimeout(() => setToast(null), 3500);
  };
  const canRunAgent = ROLES.includes(user.role); // a cost approver; the server checks again
  const canReplay = ROLES.indexOf(user.role) >= 1; // Director of Marketing or above; the server checks again

  // A refusal (wrong role, missing sign-off, a rule) is thrown with the rule's text and shown in the modal.
  const handleDecisionSubmit = async ({ offer, outcome, reason, actionId, acknowledged }) => {
    const updated = await submitRadarDecision({ offer, outcome, reason, actionId, acknowledged });
    setSelectedOfferId(null);
    showToast(`${offer.offer_id} ${STATUS_LABELS[updated.status] || updated.status} & logged`);
    await refresh();
  };

  const handleSignoff = async (args) => {
    await submitSignoff(args);
    await refresh();
  };

  const handleReplay = async () => {
    try {
      const r = await startReplay();
      showToast(
        r.offers?.length
          ? `Replay started on ${r.offers.length} offer(s); refresh in a few minutes`
          : 'Replay started; nothing new to replay'
      );
    } catch (e) {
      showToast(`Replay did not start: ${e.message}`);
    }
  };

  const activeOffer = decisions.find((d) => d.offer_id === selectedOfferId) || null;

  return (
    <div className="min-h-screen pb-16">
      {/* Top Sticky War-Room Header with Horizontal View Headings */}
      <header className="sticky top-0 z-30 bg-[#120B09]/90 backdrop-blur-xl border-b border-white/10 px-6 py-3.5">
        <div className="max-w-6xl mx-auto flex flex-wrap items-center justify-between gap-4">
          {/* Brand Crest */}
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-2xl bg-gradient-to-br from-[#FF3B1D] to-[#FF8A00] flex items-center justify-center shadow-[0_0_24px_rgba(255,72,20,0.5)] overflow-hidden">
              <img
                src="/assets/roast-republic-logo.png"
                alt=""
                onError={(e) => (e.currentTarget.style.display = 'none')}
                className="w-full h-full object-cover"
              />
              <Flame className="w-5 h-5 text-white fill-yellow-200 animate-flame" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-black tracking-tight text-white">Rival Radar</span>
                <span className="text-[10px] font-black uppercase px-2 py-0.5 rounded-full bg-[#FF6B00]/20 text-[#FF9E44] border border-[#FF6B00]/40">
                  Roast Republic
                </span>
              </div>
              <div className="text-[11px] font-mono text-[#B8A394]">
                {data?.budget_month
                  ? new Date(`${data.budget_month}-01T00:00:00`).toLocaleDateString('en-GB', { month: 'short' })
                  : 'Budget'}{' '}
                Pool:{' '}
                <strong className="text-white">
                  <RollingNumber value={budgetRemaining / 100000} prefix="₹" suffix="L" decimals={2} />
                </strong>
              </div>
            </div>
          </div>

          {/* Top Headings to Switch Views (No Vertical Stacking!) */}
          <nav className="flex items-center gap-1 bg-black/50 border border-white/10 rounded-2xl p-1 overflow-x-auto">
            {TOP_HEADINGS.map((h) => {
              const Icon = h.icon;
              const active = activeHeading === h.id;
              return (
                <button
                  key={h.id}
                  onClick={() => setActiveHeading(h.id)}
                  className={`relative flex items-center gap-1.5 text-xs font-extrabold px-3.5 py-2 rounded-xl transition cursor-pointer shrink-0 ${
                    active ? 'text-white' : 'text-[#9C887B] hover:text-white'
                  }`}
                >
                  {active && (
                    <motion.div
                      layoutId="topViewHeading"
                      transition={{ type: 'spring', stiffness: 360, damping: 28 }}
                      className="absolute inset-0 bg-gradient-to-r from-[#FF3B1D] to-[#FF7A00] rounded-xl shadow-[0_4px_16px_rgba(255,72,20,0.45)]"
                    />
                  )}
                  <span className="relative z-10 flex items-center gap-1.5">
                    <Icon className="w-3.5 h-3.5" />
                    {h.label}
                  </span>
                </button>
              );
            })}
          </nav>

          {/* Verified User Pill */}
          <div className="flex items-center gap-2 bg-white/5 border border-white/10 rounded-xl px-3 py-1.5 text-xs">
            <BadgeCheck className="w-4 h-4 text-[#34D399]" />
            <div className="hidden sm:block leading-tight">
              <div className="font-bold text-white">{user.name}</div>
              <div className="text-[10px] text-[#9C887B]">{user.role}</div>
            </div>
            <button
              onClick={refresh}
              title="Refresh"
              aria-label="Refresh"
              className="text-[#9C887B] hover:text-white pl-1 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
            {canReplay && (
              <button
                onClick={handleReplay}
                title="Replay: run the agent on offers with no decision yet"
                aria-label="Replay new offers"
                className="text-[#9C887B] hover:text-[#FF9E44] cursor-pointer"
              >
                <PlayCircle className="w-3.5 h-3.5" />
              </button>
            )}
            <button
              onClick={() => {
                signOut();
                setData(null);
                setUser(null);
              }}
              title="Sign out"
              aria-label="Sign out"
              className="text-[#9C887B] hover:text-[#FF8A9B] pl-1 cursor-pointer"
            >
              <LogOut className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </header>

      {/* Single Focused Workspace Area */}
      <main className="max-w-6xl mx-auto px-6 pt-7">
        {loadError && (
          <div className="mb-5 flex items-center gap-2 text-xs text-[#FF8A9B] bg-[#FF1E42]/15 border border-[#FF1E42]/40 rounded-xl p-3">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{loadError}</span>
            <button onClick={refresh} className="ml-auto font-bold underline cursor-pointer">
              Retry
            </button>
          </div>
        )}
        {!data && loading && <p className="text-xs text-[#9C887B] text-center py-10">Loading signals…</p>}
        <AnimatePresence mode="wait">
          {/* VIEW 1: HOT RADAR (3D Competitor Logos + Blazing Priority Queue) */}
          {activeHeading === 'RADAR' && (
            <motion.div
              key="radar"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="space-y-7"
            >
              {/* 3D Competitor Brand Dock */}
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-3.5">
                {COMPETITOR_BRANDS.map((b) => {
                  const brandOffers = decisions.filter((d) => d.brand === b.id);
                  const pending = brandOffers.filter(isOpen).length;
                  const isSelected = selectedBrandId === b.id;
                  const logoSrc = b.logoPath;

                  return (
                    <Tilt3DCard
                      key={b.id}
                      heatLevel={pending > 0 ? 'WARM' : 'NONE'}
                      onClick={() => setSelectedBrandId(isSelected ? null : b.id)}
                      className={`p-4 cursor-pointer text-center ${
                        isSelected ? 'ring-2 ring-[#FF7A00]' : ''
                      }`}
                    >
                      {/* Top-Right Notification Badge */}
                      {brandOffers.length > 0 && (
                        <span
                          className={`absolute top-2.5 right-2.5 min-w-[22px] h-[22px] px-1.5 rounded-full text-[11px] font-black flex items-center justify-center ${
                            pending > 0
                              ? 'bg-gradient-to-r from-[#FF1E42] to-[#FF6B00] text-white shadow-[0_0_12px_rgba(255,56,30,0.8)]'
                              : 'bg-white/10 text-[#B8A394]'
                          }`}
                        >
                          {pending > 0 ? pending : brandOffers.length}
                        </span>
                      )}

                      {/* Brand logo, with the initials behind it in case the file is missing */}
                      <div className="relative w-12 h-12 mx-auto mb-2.5 rounded-2xl bg-black/50 border border-white/15 flex items-center justify-center overflow-hidden">
                        <span style={{ color: b.accent }} className="font-black text-sm">
                          {b.short}
                        </span>
                        {logoSrc && (
                          <img
                            src={logoSrc}
                            alt={b.name}
                            onError={(e) => (e.currentTarget.style.display = 'none')}
                            className="absolute inset-0 w-full h-full object-contain p-1 bg-white"
                          />
                        )}
                      </div>

                      <div className="text-xs font-extrabold text-white truncate">{b.name}</div>
                      <div className="text-[10px] text-[#9C887B] mt-0.5">
                        {pending > 0
                          ? `${pending} waiting`
                          : brandOffers.length > 0
                          ? `${brandOffers.length} closed`
                          : 'No offers'}
                      </div>
                    </Tilt3DCard>
                  );
                })}
              </div>

              {/* Blazing & Warm Priority Cards */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-xs font-black uppercase tracking-wider text-[#FF9E44] flex items-center gap-1.5">
                    <Flame className="w-4 h-4 fill-[#FF6B00] animate-flame" />
                    Waiting for a decision ({hotQueue.length})
                  </h2>
                  {selectedBrandId && (
                    <button
                      onClick={() => setSelectedBrandId(null)}
                      className="text-xs font-bold text-[#FF8A00] hover:underline cursor-pointer"
                    >
                      Show all brands
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {hotQueue.map((item) => (
                    <Tilt3DCard
                      key={item.offer_id}
                      heatLevel={item._heat.tier}
                      onClick={() => setSelectedOfferId(item.offer_id)}
                      className="p-5 cursor-pointer flex flex-col justify-between gap-4"
                    >
                      <div className="space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-xs font-black px-2 py-0.5 rounded-md bg-white/10 text-white">
                              {item.offer_id}
                            </span>
                            <span className="text-xs font-extrabold text-[#E6D7CB]">{item.brand}</span>
                          </div>
                          <FireHeatBadge heat={item._heat} />
                        </div>

                        <p className="text-sm font-bold text-white leading-snug">{item.summary}</p>

                        <div className="flex flex-wrap items-center gap-3 text-[11px] text-[#B8A394]">
                          <span className="inline-flex items-center gap-1">
                            <MapPin className="w-3.5 h-3.5 text-[#FF7A00]" />
                            {item.geo?.rr_stores_overlap || 0} RR stores
                          </span>
                          <span className="inline-flex items-center gap-1">
                            <Users className="w-3.5 h-3.5 text-[#34D399]" />
                            ~{(item.audience_capture?.est_participants_mid || 0).toLocaleString('en-IN')} captured
                          </span>
                        </div>
                      </div>

                      <div className="flex items-center justify-between pt-3 border-t border-white/10 text-xs">
                        <span className="font-bold text-[#FF9E44]">{item.recommended_action_name}</span>
                        <span className="font-mono font-black text-white inline-flex items-center gap-1">
                          ₹{item.cost_inr.toLocaleString('en-IN')}
                          <ArrowUpRight className="w-4 h-4 text-[#FF7A00]" />
                        </span>
                      </div>
                    </Tilt3DCard>
                  ))}
                </div>
                {data && hotQueue.length === 0 && (
                  <p className="text-xs text-[#9C887B] text-center py-8">
                    Nothing is waiting for a decision{selectedBrandId ? ` from ${selectedBrandId}` : ''}.
                  </p>
                )}
              </div>
            </motion.div>
          )}

          {/* VIEW 2: OUR LIVE OPS (Roast Republic Running & Scheduled Events) */}
          {activeHeading === 'EVENTS' && (
            <motion.div
              key="events"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="grid grid-cols-1 md:grid-cols-2 gap-4"
            >
              {(data?.rr_calendar || []).filter((ev) => ev.status !== 'Completed').map((ev) => (
                <Tilt3DCard
                  key={ev.campaign_id}
                  heatLevel={ev.status === 'Constraint' ? 'BLAZING' : 'WARM'}
                  className="p-5 space-y-2"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-bold text-[#FF9E44]">{ev.campaign_id}</span>
                    <span className="text-[10px] font-black uppercase px-2.5 py-0.5 rounded-full bg-white/10 text-white">
                      {ev.status}
                    </span>
                  </div>
                  <h3 className="text-base font-extrabold text-white">{ev.name}</h3>
                  <div className="text-xs text-[#FF8A00] font-semibold">
                    {ev.start} – {ev.end} • {ev.mechanic_or_type}
                  </div>
                  <p className="text-xs text-[#B8A394]">{ev.notes}</p>
                </Tilt3DCard>
              ))}
            </motion.div>
          )}

          {/* VIEW 3: PLAYBOOK (Action Library 3D Cards) */}
          {activeHeading === 'PLAYBOOK' && (
            <motion.div
              key="playbook"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="grid grid-cols-1 md:grid-cols-3 gap-4"
            >
              {(data?.action_library || []).map((act) => (
                <Tilt3DCard
                  key={act.action_id}
                  heatLevel="NONE"
                  onClick={() => {
                    setActionFilter(act.action_id);
                    setActiveHeading('ALL');
                  }}
                  className="p-5 cursor-pointer flex flex-col justify-between gap-3"
                >
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xs font-black px-2 py-0.5 rounded-md bg-[#FF6B00]/20 text-[#FF9E44]">
                        {act.action_id}
                      </span>
                      <span className="text-[10px] font-bold text-[#B8A394]">{act.category}</span>
                    </div>
                    <h3 className="text-sm font-extrabold text-white">{act.name}</h3>
                    <p className="text-xs text-[#B8A394] leading-relaxed">{act.description}</p>
                  </div>
                  <div className="flex items-center justify-between pt-3 border-t border-white/10 text-[11px]">
                    <span className="inline-flex items-center gap-1 text-[#9C887B]">
                      <Clock className="w-3 h-3" /> {act.min_lead_time_hours}h lead
                    </span>
                    {Number(act.lift_median_pct) > 0 && (
                      <span className="inline-flex items-center gap-1 text-[#34D399] font-bold">
                        <TrendingUp className="w-3 h-3" /> +{act.lift_median_pct}% lift
                      </span>
                    )}
                  </div>
                </Tilt3DCard>
              ))}
            </motion.div>
          )}

          {/* VIEW 4: ALL SIGNALS (Filterable Directory) */}
          {activeHeading === 'ALL' && (
            <motion.div
              key="all"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="space-y-4"
            >
              <div className="card-3d rounded-2xl p-4 flex flex-wrap gap-3">
                <select
                  value={brandFilter}
                  onChange={(e) => setBrandFilter(e.target.value)}
                  className="bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white"
                >
                  <option value="ALL">All Brands</option>
                  {COMPETITOR_BRANDS.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </select>
                <select
                  value={metroFilter}
                  onChange={(e) => setMetroFilter(e.target.value)}
                  className="bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white"
                >
                  <option value="ALL">All Metros (Geo)</option>
                  {metroOptions.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="bg-black/60 border border-white/15 rounded-xl px-3 py-2 text-xs text-white"
                >
                  <option value="ALL">All Statuses</option>
                  <option value="pending_approval">Pending Sign-Off</option>
                  <option value="needs_review">Needs Review</option>
                  <option value="approved">Approved</option>
                  <option value="rejected">Rejected</option>
                  <option value="logged">Auto-Logged (A00)</option>
                </select>
                {actionFilter && (
                  <button
                    onClick={() => setActionFilter('')}
                    className="text-xs font-bold text-[#FF9E44] border border-[#FF6B00]/40 rounded-xl px-3 py-2 cursor-pointer"
                  >
                    Play: {actionFilter} ✕
                  </button>
                )}
              </div>

              <div className="space-y-2.5">
                {directoryItems.map((item) => {
                  const heat = confidenceBadge(item);
                  return (
                    <Tilt3DCard
                      key={item.offer_id}
                      heatLevel={heat.tier === 'BLAZING' ? 'WARM' : 'NONE'}
                      onClick={() => setSelectedOfferId(item.offer_id)}
                      className="p-4 cursor-pointer flex items-center justify-between gap-4"
                    >
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-xs font-black text-[#FF8A00]">{item.offer_id}</span>
                          <span className="text-xs font-bold text-white">{item.brand}</span>
                          <FireHeatBadge heat={heat} />
                        </div>
                        <p className="text-xs text-[#D6C6B9]">{item.summary}</p>
                      </div>
                      <span className="font-mono text-xs font-black text-white shrink-0">
                        ₹{item.cost_inr.toLocaleString('en-IN')}
                      </span>
                    </Tilt3DCard>
                  );
                })}
              </div>
            </motion.div>
          )}

          {/* VIEW 5: LIVE FEED (raw competitor posts and headlines; none is an offer yet) */}
          {activeHeading === 'FEED' && (
            <motion.div
              key="feed"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="card-3d rounded-2xl p-6 space-y-3"
            >
              <div className="flex flex-wrap items-center gap-2 text-xs">
                {[
                  ['ALL', 'All'],
                  ['instagram', `Instagram${feed ? ` (${feed.counts.instagram})` : ''}`],
                  ['news', `News${feed ? ` (${feed.counts.news})` : ''}`],
                ].map(([id, label]) => (
                  <button
                    key={id}
                    onClick={() => setFeedSource(id)}
                    className={`px-3 py-1.5 rounded-lg font-bold cursor-pointer border ${
                      feedSource === id
                        ? 'bg-[#FF7A00] border-[#FF7A00] text-white'
                        : 'bg-white/5 border-white/10 text-[#9C887B] hover:text-white'
                    }`}
                  >
                    {label}
                  </button>
                ))}
                <span className="ml-auto text-[#9C887B]">
                  {feed ? `Fetched ${new Date(feed.fetched_at).toLocaleTimeString()}; checks every minute` : ''}
                </span>
                <button
                  onClick={() => loadFeed(true)}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold bg-white/5 border border-white/10 text-white hover:bg-white/10 cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${feedLoading ? 'animate-spin' : ''}`} />
                  Fetch now
                </button>
              </div>
              <p className="text-[11px] text-[#9C887B]">
                Raw input from the competitors&apos; Instagram accounts and Google News. Nothing is decided until you press
                Run agent on an item; it then goes through the same tools and rules as any other offer, and a play still
                needs a person&apos;s approval.
              </p>
              {[feedError, ...(feed?.errors || [])].filter(Boolean).map((msg) => (
                <div
                  key={msg}
                  className="flex items-center gap-2 text-xs text-[#FF8A9B] bg-[#FF1E42]/15 border border-[#FF1E42]/40 rounded-xl p-3"
                >
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>{msg}</span>
                </div>
              ))}
              {!feed && feedLoading && <p className="text-xs text-[#9C887B] text-center py-8">Reading the live feed…</p>}
              {feed && feed.rows.length === 0 && (
                <p className="text-xs text-[#9C887B] text-center py-8">No posts or headlines came back.</p>
              )}
              {(feed?.rows || [])
                .filter((r) => feedSource === 'ALL' || r.source === feedSource)
                .map((r) => {
                  const d = r.decision;
                  const acted = d && d.recommended_action_id !== 'A00';
                  const ret = d?.expected_return || {};
                  const inr = (n) => `₹${Math.round(n || 0).toLocaleString('en-IN')}`;
                  return (
                    <div
                      key={r.id}
                      className={`bg-black/40 border rounded-xl p-3.5 text-xs ${
                        newFeedIds.has(r.id) ? 'border-[#34D399]' : 'border-white/10'
                      }`}
                    >
                      <div className="flex flex-wrap items-center gap-2 mb-1.5">
                        {r.source === 'instagram' ? (
                          <Camera className="w-3.5 h-3.5 text-[#FF8A00]" />
                        ) : (
                          <Newspaper className="w-3.5 h-3.5 text-[#9C887B]" />
                        )}
                        <strong className="text-white">{r.brand}</strong>
                        <span className="text-[#9C887B]">{r.account}</span>
                        <span className="text-[#9C887B]">{r.source === 'instagram' ? 'Tier 1, own account' : 'Tier 2, news report'}</span>
                        {r.brand_named === false && (
                          <span
                            className="text-[#FBBF24]"
                            title="Google News returned this for the brand's name, but the headline does not mention the brand"
                          >
                            Brand not named in the headline
                          </span>
                        )}
                        {newFeedIds.has(r.id) && <span className="font-black text-[#34D399]">NEW</span>}
                        <span className="ml-auto text-[#9C887B]">{new Date(r.at).toLocaleString()}</span>
                      </div>
                      <p className="text-[#E8DCD3] whitespace-pre-line line-clamp-3">{r.text || '(no caption)'}</p>
                      <div className="mt-2 flex flex-wrap items-center gap-3">
                        {r.likes != null && (
                          <span className="text-[10px] text-[#9C887B]">
                            {r.likes.toLocaleString()} likes · {(r.comments ?? 0).toLocaleString()} comments
                          </span>
                        )}
                        {/^https:\/\//.test(r.url || '') && (
                          <a href={r.url} target="_blank" rel="noopener noreferrer" className="text-[#FF9E44] underline">
                            Open the source
                          </a>
                        )}
                        {canRunAgent && (!r.run || r.run === 'stalled') && (
                          <button
                            onClick={() => handleRunAgent(r)}
                            disabled={agentBusy}
                            title={agentBusy ? 'The agent is reading another item' : 'Ask the agent to read this item'}
                            className="ml-auto flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold text-white bg-gradient-to-r from-[#FF3B1D] to-[#FF7A00] cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                          >
                            <PlayCircle className="w-3.5 h-3.5" />
                            {startingId === r.id ? 'Starting…' : r.run === 'stalled' ? 'Run agent again' : 'Run agent'}
                          </button>
                        )}
                      </div>

                      {r.run === 'stalled' && (
                        <p className="mt-2 text-[#FF8A9B]">The agent did not finish reading this item. You can run it again.</p>
                      )}

                      {/* What the agent is doing: each tool call as it starts and finishes */}
                      {(r.steps.length > 0 || r.run === 'running') && (
                        <div className="mt-3 border-t border-white/10 pt-3 space-y-1.5">
                          <div className="text-[10px] font-bold uppercase text-[#9C887B]">
                            Agent steps{r.offer_id ? ` · ${r.offer_id}` : ''}
                          </div>
                          {r.steps.length === 0 && (
                            <div className="flex items-center gap-2 text-[#9C887B]">
                              <RefreshCw className="w-3 h-3 animate-spin" /> Starting the agent…
                            </div>
                          )}
                          {r.steps.map((st, i) => (
                            <div key={i} className="flex items-start gap-2">
                              {st.status === 'running' ? (
                                <RefreshCw className="w-3 h-3 mt-0.5 shrink-0 animate-spin text-[#FF9E44]" />
                              ) : st.status === 'refused' || st.status === 'failed' ? (
                                <AlertCircle className="w-3 h-3 mt-0.5 shrink-0 text-[#FB7185]" />
                              ) : (
                                <CheckCircle2 className="w-3 h-3 mt-0.5 shrink-0 text-[#34D399]" />
                              )}
                              <div className="min-w-0">
                                <span className="font-bold text-white">{st.label}</span>{' '}
                                <span className="font-mono text-[10px] text-[#9C887B]">
                                  {st.tool}
                                  {st.seconds != null ? ` · ${st.seconds}s` : ''}
                                </span>
                                {st.status === 'running' && <span className="text-[#FF9E44]"> working…</span>}
                                {st.result && (
                                  <div className={st.status === 'done' ? 'text-[#D6C6B9]' : 'text-[#FF8A9B]'}>
                                    {st.status === 'refused' ? `Refused by the tool: ${st.result}` : st.result}
                                  </div>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* The decision, with the arithmetic behind it */}
                      {d && (
                        <div
                          className={`mt-3 rounded-xl border p-3 space-y-2 ${
                            acted ? 'border-[#34D399]/50 bg-[#34D399]/10' : 'border-white/15 bg-white/5'
                          }`}
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className={`font-black uppercase ${acted ? 'text-[#34D399]' : 'text-[#D6C6B9]'}`}>
                              {acted ? 'Play recommended' : 'No action'}
                            </span>
                            <span className="font-bold text-white">
                              {d.recommended_action_id} {d.recommended_action_name}
                            </span>
                            <span className="text-[#9C887B]">
                              {d.trigger_id ? `${d.trigger_id} ${d.trigger_name}` : 'no trigger'} · {d.reason_code.replace(/_/g, ' ')}
                            </span>
                            <button
                              onClick={() => setSelectedOfferId(r.offer_id)}
                              className="ml-auto font-bold underline text-[#FF9E44] cursor-pointer"
                            >
                              {acted && isOpen(d) ? 'Open to approve' : 'Open the decision'}
                            </button>
                          </div>
                          <p className="text-[#E8DCD3]">{d.justification}</p>
                          {d.suggestion && (
                            <p className="text-[#E8DCD3]">
                              <span className="font-bold text-[#FF9E44]">Suggested next step</span>{' '}
                              <span className="text-[10px] text-[#9C887B]">(the model&apos;s advice; not a costed play)</span>
                              <br />
                              {d.suggestion}
                            </p>
                          )}
                          {acted && d.cost && (
                            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                              {[
                                ['Audience', (d.audience_size || 0).toLocaleString('en-IN')],
                                ['Cost', inr(d.cost.total_inr)],
                                ['Modelled revenue', inr(ret.incremental_revenue_inr)],
                                ['Modelled profit', inr(ret.net_profit_inr)],
                                ['Modelled ROI', ret.roi_pct != null ? `${ret.roi_pct}%` : 'not known'],
                              ].map(([label, value]) => (
                                <div key={label} className="bg-black/40 rounded-lg p-2">
                                  <div className="text-[10px] text-[#9C887B]">{label}</div>
                                  <div className="font-black text-white">{value}</div>
                                </div>
                              ))}
                            </div>
                          )}
                          {acted && d.cost && (
                            <p className="text-[10px] text-[#9C887B]">
                              Cost = {inr(d.cost.fixed_inr)} fixed + {inr(d.cost.sends_inr)} sends + {inr(d.cost.rewards_inr)} rewards
                              + {inr(d.cost.media_inr)} media.
                              {ret.revenue_per_cost_rupee != null &&
                                ` Revenue = cost × ₹${ret.revenue_per_cost_rupee} per rupee, from ${ret.based_on_plays} past plays.`}{' '}
                              Approver: {d.approval_tier}.
                            </p>
                          )}
                          {d.considered.length > 0 && (
                            <p className="text-[10px] text-[#9C887B]">
                              {acted ? 'Also costed: ' : 'Costed and not chosen: '}
                              {d.considered
                                .map(
                                  (c) =>
                                    `${c.action_id} ${c.name} ${inr(c.cost_inr)}` +
                                    (c.roi_pct != null ? `, modelled ROI ${c.roi_pct}%` : '') +
                                    (c.ok ? '' : ' (blocked)')
                                )
                                .join('; ')}
                              .
                            </p>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
            </motion.div>
          )}

          {/* VIEW 6: AUDIT LOG */}
          {activeHeading === 'LOG' && (
            <motion.div
              key="log"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="card-3d rounded-2xl p-6 space-y-3"
            >
              {logs.length === 0 ? (
                <p className="text-xs text-[#9C887B] text-center py-8">
                  Nothing logged yet.
                </p>
              ) : (
                logs.map((entry, idx) => (
                  <div
                    key={idx}
                    className="flex items-center justify-between gap-3 bg-black/40 border border-white/10 rounded-xl p-3.5 text-xs"
                  >
                    <div className="min-w-0">
                      <span className="font-mono font-black text-[#FF8A00] mr-2">{entry.offer_id}</span>
                      <strong className="uppercase text-white mr-2">
                        {entry.event}
                        {entry.outcome ? `: ${entry.outcome}` : ''}
                        {entry.result ? ` → ${STATUS_LABELS[entry.result] || entry.result}` : ''}
                      </strong>
                      <span className="text-[#B8A394]">
                        by {entry.approver || entry.signer || entry.by || 'agent'}
                        {entry.role ? ` (${entry.role})` : ''}
                      </span>
                      {(entry.reason || entry.note || entry.detail) && (
                        <div className="text-[11px] text-[#9C887B] mt-0.5">
                          “{[entry.reason || entry.note, entry.detail].filter(Boolean).join(' — ')}”
                        </div>
                      )}
                      <div className="text-[10px] font-mono text-[#7A685C] mt-0.5">
                        {(entry.at || '').replace('T', ' ').slice(0, 16)}
                      </div>
                    </div>
                    {entry.cost_inr != null && (
                      <span className="font-mono font-black text-white shrink-0">
                        ₹{Number(entry.cost_inr).toLocaleString('en-IN')}
                      </span>
                    )}
                  </div>
                ))
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </main>

      {/* 3D Decision Modal with Top Horizontal Tabs */}
      <DecisionModal
        offer={activeOffer}
        allDecisions={decisions}
        user={user}
        onSelectOffer={(o) => setSelectedOfferId(o.offer_id)}
        onClose={() => setSelectedOfferId(null)}
        onSubmitDecision={handleDecisionSubmit}
        onSignoff={handleSignoff}
      />

      <AnimatePresence>
        {toast && (
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
            className="fixed bottom-5 right-5 z-50 flex items-center gap-2 bg-gradient-to-r from-[#FF3B1D] to-[#FF7A00] text-white text-xs font-extrabold px-4 py-3 rounded-2xl shadow-lg"
          >
            <CheckCircle2 className="w-4 h-4" />
            <span>{toast}</span>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}