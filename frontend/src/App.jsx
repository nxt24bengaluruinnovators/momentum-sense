// src/App.jsx
import { whatItIs } from './services/counterMoves';
import React, { useState, useEffect, useMemo, useRef } from 'react';
import { motion, AnimatePresence, animate } from 'framer-motion';
import {
  Inbox,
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
  { id: 'RADAR', label: 'Decisions', icon: Inbox },
  { id: 'FEED', label: 'Competitor feed', icon: Radio },
  { id: 'ALL', label: 'All offers', icon: FolderSearch },
  { id: 'EVENTS', label: 'Campaign calendar', icon: CalendarRange },
  { id: 'PLAYBOOK', label: 'Counter-moves', icon: BookOpen },
  { id: 'LOG', label: 'Audit and health', icon: ScrollText },
];

// ₹4,60,000 -> ₹4.60L; small amounts in full
const lakh = (n) =>
  Math.abs(n) >= 100000 ? `₹${(n / 100000).toFixed(2)}L` : `₹${Math.round(n || 0).toLocaleString('en-IN')}`;
// The modelled return of the counter-move a decision recommends
const chosenReturn = (d) =>
  (d.candidates || []).find((c) => c.action_id === d.recommended_action_id)?.expected_return || {};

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

  // Everything the brand, metro and counter-move filters let through; the status filter is applied on top, so the
  // status menu can show how many offers each status holds before one is picked.
  const directoryBase = useMemo(() => {
    return decisions.filter((d) => {
      if (brandFilter !== 'ALL' && d.brand !== brandFilter) return false;
      if (metroFilter !== 'ALL' && !(d.geo?.metros || []).includes(metroFilter)) return false;
      if (actionFilter && d.recommended_action_id !== actionFilter) return false;
      return true;
    });
  }, [decisions, brandFilter, metroFilter, actionFilter]);
  const directoryItems = useMemo(
    () => directoryBase.filter((d) => statusFilter === 'ALL' || d.status === statusFilter),
    [directoryBase, statusFilter]
  );
  const statusCount = (status) => directoryBase.filter((d) => d.status === status).length;
  const filtersOn = brandFilter !== 'ALL' || metroFilter !== 'ALL' || statusFilter !== 'ALL' || Boolean(actionFilter);
  const clearFilters = () => {
    setBrandFilter('ALL');
    setMetroFilter('ALL');
    setStatusFilter('ALL');
    setActionFilter('');
  };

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
  const waitingAll = decisions.filter(isOpen);
  const waitingCost = waitingAll.reduce((sum, d) => sum + (d.cost_inr || 0), 0);
  const waitingProfit = waitingAll.reduce((sum, d) => sum + (chosenReturn(d).net_profit_inr || 0), 0);
  const noActionCount = decisions.filter((d) => d.recommended_action_id === 'A00').length;
  const actingCount = decisions.length - noActionCount;
  const budgetMonthName = data?.budget_month
    ? new Date(`${data.budget_month}-01T00:00:00`).toLocaleDateString('en-GB', { month: 'long' })
    : '';

  return (
    <div className="min-h-screen pb-16">
      {/* Header: product name, the six views, who is signed in */}
      <header className="sticky top-0 z-30 bg-[#0B1220]/90 backdrop-blur-xl border-b border-white/10 px-6 py-3.5">
        <div className="max-w-6xl mx-auto flex flex-wrap items-center justify-between gap-4">
          {/* Product name */}
          <div className="flex items-center gap-3">
            <div className="relative w-10 h-10 rounded-xl bg-[#2563EB] flex items-center justify-center overflow-hidden">
              <span className="text-base font-black text-white">M</span>
              <img
                src="/assets/roast-republic-logo.png"
                alt=""
                onError={(e) => (e.currentTarget.style.display = 'none')}
                className="absolute inset-0 w-full h-full object-cover"
              />
            </div>
            <div>
              <div className="text-base font-black tracking-tight text-white">Momentum Sense</div>
              <div className="text-[11px] text-[#A7B4C6]">Roast Republic · Competitor response desk</div>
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
                    active ? 'text-white' : 'text-[#8A99AE] hover:text-white'
                  }`}
                >
                  {active && (
                    <motion.div
                      layoutId="topViewHeading"
                      transition={{ type: 'spring', stiffness: 360, damping: 28 }}
                      className="absolute inset-0 bg-[#2563EB] rounded-xl"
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
              <div className="text-[10px] text-[#8A99AE]">{user.role}</div>
            </div>
            <button
              onClick={refresh}
              title="Refresh"
              aria-label="Refresh"
              className="text-[#8A99AE] hover:text-white pl-1 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
            {canReplay && (
              <button
                onClick={handleReplay}
                title="Replay: run the agent on offers with no decision yet"
                aria-label="Replay new offers"
                className="text-[#8A99AE] hover:text-[#7DB0FF] cursor-pointer"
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
              className="text-[#8A99AE] hover:text-[#FF8A9B] pl-1 cursor-pointer"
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
        {!data && loading && <p className="text-xs text-[#8A99AE] text-center py-10">Loading…</p>}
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
              {/* What needs you, what it costs, and how much the agent handled alone */}
              {data && (
                <section className="card-3d rounded-2xl p-6 space-y-5">
                  <div>
                    <h1 className="text-xl font-black text-white">
                      {waitingAll.length > 0
                        ? `${waitingAll.length} competitor ${waitingAll.length === 1 ? 'move needs' : 'moves need'} your decision`
                        : 'Nothing needs your decision right now'}
                    </h1>
                    <p className="text-sm text-[#A7B4C6] mt-1 max-w-3xl">
                      Momentum Sense has read {decisions.length} competitor {decisions.length === 1 ? 'move' : 'moves'}. It
                      recommends a response to {actingCount} and no action on {noActionCount}. Every recommendation is
                      costed, checked against the rules and waits for a person to approve it.
                    </p>
                  </div>
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                    {[
                      {
                        label: 'Waiting for you',
                        value: String(waitingAll.length),
                        note: waitingAll.length ? `${lakh(waitingCost)} to approve` : 'You are up to date',
                      },
                      {
                        label: `Budget left${budgetMonthName ? ` in ${budgetMonthName}` : ''}`,
                        value: lakh(budgetRemaining),
                        note: waitingCost ? `${lakh(budgetRemaining - waitingCost)} left if you approve all` : 'Counter-move budget',
                      },
                      {
                        label: 'If you approve all',
                        value: waitingAll.length ? `${waitingProfit >= 0 ? '+' : '−'}${lakh(Math.abs(waitingProfit))}` : '—',
                        tone: !waitingAll.length ? '' : waitingProfit >= 0 ? 'text-[#34D399]' : 'text-[#FBBF24]',
                        note: 'Modelled profit, from past runs',
                      },
                      {
                        label: 'Needed no response',
                        value: `${noActionCount} of ${decisions.length}`,
                        note: 'The agent said no, each with a reason',
                      },
                    ].map((t) => (
                      <div key={t.label} className="bg-black/30 border border-white/10 rounded-xl p-4">
                        <div className="text-xs text-[#A7B4C6]">{t.label}</div>
                        <div className={`text-2xl font-black mt-1 ${t.tone || 'text-white'}`}>{t.value}</div>
                        <div className="text-xs text-[#8A99AE] mt-1">{t.note}</div>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {/* Competitors: what is waiting and what is settled, per brand */}
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-3.5">
                {COMPETITOR_BRANDS.map((b) => {
                  const brandOffers = decisions.filter((d) => d.brand === b.id);
                  const pending = brandOffers.filter(isOpen).length;
                  const isSelected = selectedBrandId === b.id;
                  const logoSrc = b.logoPath;
                  // What happened to the offers nobody has to decide on any more, in the words the pop-up uses
                  const count = (status) => brandOffers.filter((d) => d.status === status).length;
                  const settled = [
                    [count('approved'), 'approved'],
                    [count('rejected'), 'rejected'],
                    [count('logged'), 'no action'],
                  ]
                    .filter(([n]) => n > 0)
                    .map(([n, word]) => `${n} ${word}`)
                    .join(' · ');

                  return (
                    <Tilt3DCard
                      key={b.id}
                      heatLevel={pending > 0 ? 'WARM' : 'NONE'}
                      onClick={() => {
                        if (pending > 0) return setSelectedBrandId(isSelected ? null : b.id);
                        if (brandOffers.length === 0) return;
                        setBrandFilter(b.id); // nothing is waiting: show this brand's settled offers instead
                        setActiveHeading('ALL');
                      }}
                      className={`p-4 text-center ${brandOffers.length > 0 ? 'cursor-pointer' : ''} ${
                        isSelected ? 'ring-2 ring-[#3B82F6]' : ''
                      }`}
                    >
                      {/* Top-Right Notification Badge */}
                      {pending > 0 && (
                        <span className="absolute top-2.5 right-2.5 min-w-[22px] h-[22px] px-1.5 rounded-full text-[11px] font-black flex items-center justify-center bg-[#2563EB] text-white">
                          {pending}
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
                      <div className="text-[10px] text-[#8A99AE] mt-0.5">
                        {pending > 0 ? `${pending} waiting for you` : !settled && 'Nothing analysed yet'}
                        {settled && (
                          <button
                            type="button"
                            title={`Open ${b.name}'s settled offers in All Signals`}
                            onClick={(e) => {
                              e.stopPropagation(); // the card itself filters the queue below
                              setBrandFilter(b.id);
                              setMetroFilter('ALL');
                              setStatusFilter('ALL');
                              setActionFilter('');
                              setActiveHeading('ALL');
                            }}
                            className="block mx-auto underline decoration-dotted hover:text-[#7DB0FF] cursor-pointer"
                          >
                            {settled}
                          </button>
                        )}
                      </div>
                    </Tilt3DCard>
                  );
                })}
              </div>

              {/* The queue: one wide card per decision, surest first */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-black text-white">
                    Waiting for your decision · {selectedBrandId || 'all brands'} ({hotQueue.length})
                  </h2>
                  {selectedBrandId && (
                    <button
                      onClick={() => setSelectedBrandId(null)}
                      className="text-xs font-bold text-[#60A5FA] hover:underline cursor-pointer"
                    >
                      Show all brands
                    </button>
                  )}
                </div>

                {hotQueue.map((item) => {
                  const ret = chosenReturn(item);
                  const loss = ret.roi_pct != null && ret.roi_pct < 0;
                  const stats = [
                    ['Cost', lakh(item.cost_inr), 'text-white'],
                    [
                      'Modelled ROI',
                      ret.roi_pct != null ? `${ret.roi_pct > 0 ? '+' : ''}${ret.roi_pct}%` : 'Not known',
                      ret.roi_pct == null ? 'text-white' : loss ? 'text-[#FBBF24]' : 'text-[#34D399]',
                    ],
                    item.geo?.rr_stores_overlap > 0 && ['Our stores nearby', String(item.geo.rr_stores_overlap), 'text-white'],
                  ].filter(Boolean);
                  return (
                    <Tilt3DCard
                      key={item.offer_id}
                      heatLevel={item._heat.tier === 'BLAZING' ? 'WARM' : 'NONE'}
                      onClick={() => setSelectedOfferId(item.offer_id)}
                      className="p-5 cursor-pointer"
                    >
                      <div className="flex flex-wrap items-center gap-x-6 gap-y-4">
                        <div className="flex-1 min-w-[280px] space-y-2">
                          <div className="flex flex-wrap items-center gap-2 text-xs">
                            <span className="font-extrabold text-white">{item.brand}</span>
                            <FireHeatBadge heat={item._heat} />
                            {loss && (
                              <span className="text-[11px] font-bold px-2.5 py-0.5 rounded-full border bg-[#FBBF24]/15 text-[#FBBF24] border-[#FBBF24]/40">
                                Modelled to lose money
                              </span>
                            )}
                          </div>
                          <p className="text-base font-bold text-white leading-snug">{item.summary}</p>
                          <p className="text-sm text-[#CBD5E1]">
                            <span className="text-[#8A99AE]">Recommended response: </span>
                            <strong className="text-[#7DB0FF]">{item.recommended_action_name}</strong>
                          </p>
                        </div>
                        <div className="flex items-center gap-6">
                          {stats.map(([label, value, tone]) => (
                            <div key={label} className="text-right">
                              <div className="text-[11px] text-[#8A99AE]">{label}</div>
                              <div className={`text-lg font-black ${tone}`}>{value}</div>
                            </div>
                          ))}
                          <span className="inline-flex items-center gap-1 px-4 py-2 rounded-xl bg-[#2563EB] text-white text-xs font-extrabold">
                            Review <ArrowUpRight className="w-3.5 h-3.5" />
                          </span>
                        </div>
                      </div>
                    </Tilt3DCard>
                  );
                })}
                {data && hotQueue.length === 0 && (
                  <p className="text-sm text-[#8A99AE] text-center py-8">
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
              className="space-y-4"
            >
              <p className="text-xs text-[#A7B4C6]">
                Roast Republic&apos;s own campaign calendar, for reference. The agent reads it before recommending a counter-move: a campaign
                that already answers a competitor&apos;s offer means no new counter-move is needed, and a constraint limits what
                can be sent on those dates.
              </p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {(data?.rr_calendar || []).filter((ev) => ev.status !== 'Completed').map((ev) => {
                  // Competitor offers the agent set aside because this campaign already answers them
                  const answered = decisions.filter((d) => d.covered_by?.campaign_id === ev.campaign_id);
                  const constraint = ev.status === 'Constraint';
                  return (
                    <div
                      key={ev.campaign_id}
                      className={`card-3d rounded-2xl p-5 space-y-2 ${constraint ? 'border border-[#FBBF24]/50' : ''}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="text-base font-extrabold text-white">{ev.name}</h3>
                        <span
                          className={`shrink-0 text-[10px] font-black uppercase px-2.5 py-0.5 rounded-full ${
                            constraint ? 'bg-[#FBBF24]/20 text-[#FBBF24]' : 'bg-white/10 text-white'
                          }`}
                        >
                          {ev.status}
                        </span>
                      </div>
                      <div className="text-xs text-[#60A5FA] font-semibold">
                        {ev.start === ev.end ? ev.start : `${ev.start} – ${ev.end}`} • {ev.mechanic_or_type}
                      </div>
                      <p className="text-xs text-[#A7B4C6]">{ev.notes}</p>
                      {answered.length > 0 && (
                        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-white/10 text-xs text-[#A7B4C6]">
                          <span>Already answers:</span>
                          {answered.map((d) => (
                            <button
                              key={d.offer_id}
                              onClick={() => setSelectedOfferId(d.offer_id)}
                              title={d.summary}
                              className="font-bold underline text-[#7DB0FF] cursor-pointer"
                            >
                              {d.brand} ({d.offer_id})
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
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
              {(data?.action_library || []).map((act) => {
                // Only a counter-move the agent has actually recommended leads anywhere; the rest are plain reference.
                const used = decisions.filter((d) => d.recommended_action_id === act.action_id).length;
                const Card = used > 0 ? Tilt3DCard : 'div';
                const cardProps =
                  used > 0
                    ? {
                        heatLevel: 'NONE',
                        onClick: () => {
                          setBrandFilter('ALL');
                          setMetroFilter('ALL');
                          setStatusFilter('ALL');
                          setActionFilter(act.action_id);
                          setActiveHeading('ALL');
                        },
                        className: 'p-5 cursor-pointer flex flex-col justify-between gap-3',
                      }
                    : { className: 'card-3d rounded-2xl p-5 flex flex-col justify-between gap-3 opacity-70' };
                return (
                <Card key={act.action_id} {...cardProps}>
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xs font-black px-2 py-0.5 rounded-md bg-[#3B82F6]/20 text-[#7DB0FF]">
                        {act.action_id}
                      </span>
                      <span className="text-[10px] font-bold text-[#A7B4C6]">{act.category}</span>
                    </div>
                    <h3 className="text-sm font-extrabold text-white">{act.name}</h3>
                    <p className="text-[13px] text-[#A7B4C6] leading-relaxed">{whatItIs(act)}</p>
                  </div>
                  <div className="flex items-center justify-between pt-3 border-t border-white/10 text-[11px]">
                    <span className="inline-flex items-center gap-1 text-[#8A99AE]">
                      <Clock className="w-3 h-3" /> {act.min_lead_time_hours}h lead
                    </span>
                    {Number(act.lift_median_pct) > 0 && (
                      <span className="inline-flex items-center gap-1 text-[#34D399] font-bold">
                        <TrendingUp className="w-3 h-3" /> +{act.lift_median_pct}% lift
                      </span>
                    )}
                  </div>
                  <div className={`text-[11px] font-bold ${used > 0 ? 'text-[#7DB0FF] underline' : 'text-[#8A99AE]'}`}>
                    {used > 0 ? `Recommended for ${used} offer${used > 1 ? 's' : ''}: open` : 'Not recommended for any offer yet'}
                  </div>
                </Card>
                );
              })}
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
                  <option value="ALL">All brands</option>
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
                  <option value="ALL">All metros</option>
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
                  <option value="ALL">All statuses ({directoryBase.length})</option>
                  <option value="pending_approval">Waiting for approval ({statusCount('pending_approval')})</option>
                  <option value="needs_review">Needs review ({statusCount('needs_review')})</option>
                  <option value="approved">Approved ({statusCount('approved')})</option>
                  <option value="rejected">Rejected ({statusCount('rejected')})</option>
                  <option value="logged">No action taken ({statusCount('logged')})</option>
                </select>
                {actionFilter && (
                  <button
                    onClick={() => setActionFilter('')}
                    className="text-xs font-bold text-[#7DB0FF] border border-[#3B82F6]/40 rounded-xl px-3 py-2 cursor-pointer"
                  >
                    Counter-move: {(data?.action_library || []).find((a) => a.action_id === actionFilter)?.name || actionFilter} ✕
                  </button>
                )}
                {filtersOn && (
                  <button onClick={clearFilters} className="ml-auto text-xs font-bold text-[#7DB0FF] underline cursor-pointer">
                    Clear filters
                  </button>
                )}
              </div>

              {data && directoryItems.length === 0 && (
                <div className="card-3d rounded-2xl p-6 text-center text-xs text-[#A7B4C6] space-y-1.5">
                  <p className="text-sm font-bold text-white">
                    {decisions.length === 0 ? 'The agent has not analysed any offer yet.' : 'No offer matches these filters.'}
                  </p>
                  {statusFilter === 'approved' || statusFilter === 'rejected' ? (
                    <p>
                      An offer appears here once someone {statusFilter === 'approved' ? 'approves' : 'rejects'} it in the
                      decision pop-up.{statusCount(statusFilter) === 0 && metroFilter !== 'ALL' ? ` None in ${metroFilter} has been yet.` : ''}
                    </p>
                  ) : null}
                  {actionFilter && <p>The agent has not recommended this counter-move for any offer that matches.</p>}
                  {metroFilter !== 'ALL' && (
                    <p>Offers with no metro named, such as those from the live feed, do not match a metro filter.</p>
                  )}
                </div>
              )}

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
                          <span className="font-mono text-xs font-black text-[#60A5FA]">{item.offer_id}</span>
                          <span className="text-xs font-bold text-white">{item.brand}</span>
                          <FireHeatBadge heat={heat} />
                          {item.relevance_score != null && (
                            <span className="text-[11px] text-[#8A99AE]" title="How much this matters to our members, out of 100. Open the decision to see how it adds up.">
                              Relevance {item.relevance_score} of 100{item.relevance_level ? ` · ${item.relevance_level}` : ''}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-[#CBD5E1]">{item.summary}</p>
                        {/* What was decided, by whom and why: the same record the audit log keeps */}
                        {item.approval?.outcome && (
                          <p className={`text-[11px] ${item.status === 'rejected' ? 'text-[#FF8A9B]' : 'text-[#6EE7B7]'}`}>
                            {item.status === 'rejected' ? 'Rejected' : item.approval.outcome === 'edit' ? 'Changed and approved' : 'Approved'}{' '}
                            by {item.approval.approver}{item.approval.role && item.approval.role !== item.approval.approver ? ` (${item.approval.role})` : ''}
                            {item.approval.at ? ` on ${new Date(item.approval.at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}` : ''}
                            : “{item.approval.reason}”
                          </p>
                        )}
                      </div>
                      <div className="text-right shrink-0">
                        <div className="text-[11px] font-bold text-[#7DB0FF]">{item.recommended_action_name}</div>
                        {item.cost_inr > 0 && (
                          <div className="font-mono text-xs font-black text-white">₹{item.cost_inr.toLocaleString('en-IN')}</div>
                        )}
                      </div>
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
                        ? 'bg-[#3B82F6] border-[#3B82F6] text-white'
                        : 'bg-white/5 border-white/10 text-[#8A99AE] hover:text-white'
                    }`}
                  >
                    {label}
                  </button>
                ))}
                <span className="ml-auto text-[#8A99AE]">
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
              <p className="text-[11px] text-[#8A99AE]">
                Raw input from the competitors&apos; Instagram accounts and Google News. Nothing is decided until you press
                Run agent on an item; it then goes through the same tools and rules as any other offer, and a counter-move still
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
              {!feed && feedLoading && <p className="text-xs text-[#8A99AE] text-center py-8">Reading the live feed…</p>}
              {feed && feed.rows.length === 0 && (
                <p className="text-xs text-[#8A99AE] text-center py-8">No posts or headlines came back.</p>
              )}
              {(feed?.rows || [])
                .filter((r) => feedSource === 'ALL' || r.source === feedSource)
                .map((r) => {
                  const d = r.decision;
                  const acted = d && d.recommended_action_id !== 'A00';
                  const ret = d?.expected_return || {};
                  const lossMaking = acted && ret.roi_pct != null && ret.roi_pct < 0;
                  const playTone = lossMaking ? '#FBBF24' : '#34D399'; // amber when the counter-move is modelled to lose money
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
                          <Camera className="w-3.5 h-3.5 text-[#60A5FA]" />
                        ) : (
                          <Newspaper className="w-3.5 h-3.5 text-[#8A99AE]" />
                        )}
                        <strong className="text-white">{r.brand}</strong>
                        <span className="text-[#8A99AE]">{r.account}</span>
                        <span className="text-[#8A99AE]">{r.source === 'instagram' ? 'Tier 1, own account' : 'Tier 2, news report'}</span>
                        {newFeedIds.has(r.id) && <span className="font-black text-[#34D399]">NEW</span>}
                        <span className="ml-auto text-[#8A99AE]">{new Date(r.at).toLocaleString()}</span>
                      </div>
                      <p className="text-[#E2E8F0] whitespace-pre-line line-clamp-3">{r.text || '(no caption)'}</p>
                      <div className="mt-2 flex flex-wrap items-center gap-3">
                        {r.likes != null && (
                          <span className="text-[10px] text-[#8A99AE]">
                            {r.likes.toLocaleString()} likes · {(r.comments ?? 0).toLocaleString()} comments
                          </span>
                        )}
                        {/^https:\/\//.test(r.url || '') && (
                          <a href={r.url} target="_blank" rel="noopener noreferrer" className="text-[#7DB0FF] underline">
                            Open the source
                          </a>
                        )}
                        {canRunAgent && (!r.run || r.run === 'stalled') && (
                          <button
                            onClick={() => handleRunAgent(r)}
                            disabled={agentBusy}
                            title={agentBusy ? 'The agent is reading another item' : 'Ask the agent to read this item'}
                            className="ml-auto flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold text-white bg-[#2563EB] cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                          >
                            <PlayCircle className="w-3.5 h-3.5" />
                            {startingId === r.id ? 'Starting…' : r.run === 'stalled' ? 'Run agent again' : 'Run agent'}
                          </button>
                        )}
                      </div>

                      {r.run === 'stalled' && (
                        <p className="mt-2 text-[#FF8A9B]">The agent did not finish reading this item. You can run it again.</p>
                      )}

                      {/* What the agent is doing, only while it works: once the decision is in, the decision replaces it */}
                      {!d && (r.steps.length > 0 || r.run === 'running') && (
                        <div className="mt-3 border-t border-white/10 pt-3 space-y-1.5">
                          <div className="text-[10px] font-bold uppercase text-[#8A99AE]">
                            {r.run === 'stalled' ? 'Agent steps before it stopped' : 'Agent is working'}
                            {r.offer_id ? ` · ${r.offer_id}` : ''}
                          </div>
                          {r.steps.length === 0 && (
                            <div className="flex items-center gap-2 text-[#8A99AE]">
                              <RefreshCw className="w-3 h-3 animate-spin" /> Starting the agent…
                            </div>
                          )}
                          {r.steps.map((st, i) => (
                            <div key={i} className="flex items-start gap-2">
                              {st.status === 'running' ? (
                                <RefreshCw className="w-3 h-3 mt-0.5 shrink-0 animate-spin text-[#7DB0FF]" />
                              ) : st.status === 'refused' || st.status === 'failed' ? (
                                <AlertCircle className="w-3 h-3 mt-0.5 shrink-0 text-[#FB7185]" />
                              ) : (
                                <CheckCircle2 className="w-3 h-3 mt-0.5 shrink-0 text-[#34D399]" />
                              )}
                              <div className="min-w-0">
                                <span className="font-bold text-white">{st.label}</span>{' '}
                                <span className="font-mono text-[10px] text-[#8A99AE]">
                                  {st.tool}
                                  {st.seconds != null ? ` · ${st.seconds}s` : ''}
                                </span>
                                {st.status === 'running' && <span className="text-[#7DB0FF]"> working…</span>}
                                {st.result && (
                                  <div className={st.status === 'done' ? 'text-[#CBD5E1]' : 'text-[#FF8A9B]'}>
                                    {st.status === 'refused' ? `Refused by the tool: ${st.result}` : st.result}
                                  </div>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* The decision: verdict, what the competitor is doing and the numbers; the working is folded */}
                      {d && (
                        <div
                          className={`mt-3 rounded-xl border p-3 space-y-2 ${acted ? '' : 'border-white/15 bg-white/5'}`}
                          style={acted ? { borderColor: `${playTone}80`, backgroundColor: `${playTone}1A` } : undefined}
                        >
                          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                            <span
                              className={`font-black uppercase ${acted ? '' : 'text-[#CBD5E1]'}`}
                              style={acted ? { color: playTone } : undefined}
                            >
                              {!acted ? 'No action' : lossMaking ? 'Counter-move recommended · loss-making' : 'Counter-move recommended'}
                            </span>
                            <span className="text-sm font-black text-white">
                              {acted ? d.recommended_action_name : d.reason_code.replace(/_/g, ' ')}
                            </span>
                            {acted && d.confidence_score != null && (
                              <span className="text-[#8A99AE]">
                                Confidence {d.confidence_score} · {confidenceBadge({ ...d, status: 'pending_approval' }).level}
                              </span>
                            )}
                            {d.relevance_score != null && (
                              <span className="text-[#8A99AE]" title="How much this matters to our members, out of 100. Open the decision to see how it adds up.">
                                Relevance {d.relevance_score} of 100{d.relevance ? ` · ${d.relevance}` : ''}
                              </span>
                            )}
                            <button
                              onClick={() => setSelectedOfferId(r.offer_id)}
                              className="ml-auto px-3 py-1.5 rounded-lg font-bold text-white bg-white/10 border border-white/15 hover:bg-white/20 cursor-pointer"
                            >
                              {acted && isOpen(d) ? 'Open to approve' : 'Open the decision'}
                            </button>
                          </div>
                          {d.summary && <p className="text-sm text-[#E2E8F0]">{d.summary}</p>}
                          {/* A do-nothing is the whole answer, so its reason is shown, not folded away */}
                          {!acted && (
                            <p className="text-sm text-[#E2E8F0]">
                              <span className="font-bold text-[#7DB0FF]">Why: </span>
                              {d.reason_code === 'low_relevance' && d.relevance_reason
                                ? d.relevance_reason
                                : d.justification}{' '}
                              {d.reason_code === 'low_relevance' && (
                                <span className="text-[11px] text-[#8A99AE]">
                                  (the model&apos;s judgement from the source above; a person has not checked it)
                                </span>
                              )}
                            </p>
                          )}
                          {acted && d.cost && (
                            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                              {[
                                ['Cost', inr(d.cost.total_inr), `${d.approval_tier} approves`],
                                ['Modelled revenue', inr(ret.incremental_revenue_inr), null],
                                ['Modelled profit', inr(ret.net_profit_inr), null, lossMaking],
                                ['Modelled ROI', ret.roi_pct != null ? `${ret.roi_pct}%` : 'not known', null, lossMaking],
                              ].map(([label, value, note, warn]) => (
                                <div key={label} className="bg-black/40 rounded-lg p-2.5">
                                  <div className="text-[10px] text-[#8A99AE]">{label}</div>
                                  <div className={`text-base font-black ${warn ? 'text-[#FBBF24]' : 'text-white'}`}>{value}</div>
                                  {note && <div className="text-[10px] text-[#8A99AE]">{note}</div>}
                                </div>
                              ))}
                            </div>
                          )}
                          <details className="space-y-2">
                            <summary className="text-xs font-bold uppercase text-[#A7B4C6] cursor-pointer">
                              Why, and how it was worked out
                            </summary>
                            <p className="text-[13px] leading-relaxed text-[#E2E8F0]">{d.justification}</p>
                            {d.suggestion && (
                              <p className="text-[13px] leading-relaxed text-[#E2E8F0]">
                                <span className="font-bold text-[#7DB0FF]">Suggested next step</span>{' '}
                                <span className="text-[11px] text-[#8A99AE]">(the model&apos;s advice; not a costed counter-move)</span>
                                <br />
                                {d.suggestion}
                              </p>
                            )}
                            <p className="text-[13px] leading-relaxed text-[#CBD5E1]">
                              <span className="font-bold text-white">Trigger: </span>
                              {d.trigger_id ? d.trigger_name : 'none matched'}
                              {acted && (
                                <>
                                  <span className="font-bold text-white"> · Audience: </span>
                                  {(d.audience_size || 0).toLocaleString('en-IN')} members
                                </>
                              )}
                            </p>
                            {acted && d.cost && (
                              <p className="text-[13px] leading-relaxed text-[#CBD5E1]">
                                <span className="font-bold text-white">Cost: </span>
                                {[
                                  [d.cost.fixed_inr, 'fixed'],
                                  [d.cost.sends_inr, 'sends'],
                                  [d.cost.rewards_inr, 'rewards'],
                                  [d.cost.media_inr, 'media'],
                                ]
                                  .filter(([n]) => n > 0)
                                  .map(([n, word]) => `${inr(n)} ${word}`)
                                  .join(' + ')}
                                {ret.revenue_per_cost_rupee != null && (
                                  <>
                                    <span className="font-bold text-white"> · Revenue: </span>₹{ret.revenue_per_cost_rupee} back per
                                    rupee spent, from {ret.based_on_plays} past runs
                                  </>
                                )}
                              </p>
                            )}
                            {d.considered.length > 0 && (
                              <p className="text-[13px] leading-relaxed text-[#CBD5E1]">
                                <span className="font-bold text-white">{acted ? 'Also costed: ' : 'Costed and not chosen: '}</span>
                                {d.considered
                                  .map(
                                    (c) =>
                                      `${c.name} ${inr(c.cost_inr)}` +
                                      (c.roi_pct != null ? `, modelled ROI ${c.roi_pct}%` : '') +
                                      (c.ok ? '' : ' (blocked)')
                                  )
                                  .join('; ')}
                              </p>
                            )}
                          </details>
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
              {/* Agent health: is the model side working, and do people agree with it */}
              {data?.llm_ops &&
                (() => {
                  const { override: ov, model_calls: mc, understanding_eval: ev } = data.llm_ops;
                  const secs = (ms) => (ms != null ? (ms / 1000).toFixed(1) : '-');
                  const tiles = [
                    {
                      label: 'People overruled the agent',
                      value: ov.override_rate_pct != null ? `${ov.override_rate_pct}%` : 'No decisions yet',
                      note: `${ov.decided} decided: ${ov.accepted} accepted, ${ov.switched} switched, ${ov.rejected} rejected`,
                      title:
                        'Of the counter-moves a person decided on, the share they rejected or switched to another counter-move. Lower means the recommendations are being accepted.',
                    },
                    {
                      label: 'Model calls',
                      value: mc.calls ? `${mc.calls} calls, ${mc.failed} failed` : 'None recorded yet',
                      note: mc.calls
                        ? `Typical ${secs(mc.latency_ms_p50)}s, slow ${secs(mc.latency_ms_p95)}s` +
                          (mc.cost_usd_per_offer != null ? `, $${mc.cost_usd_per_offer} per offer` : '')
                        : 'Recorded from the next agent run',
                      title:
                        'Every call to a model is recorded with its model, prompt version, time taken, tokens and cost. Typical is the median; slow is the 95th percentile.',
                    },
                    {
                      label: 'Offer-reading check',
                      value: ev ? `${ev.decision_fields_correct_pct}% right on ${ev.cases} offers` : 'Not run yet',
                      note: ev
                        ? `${ev.passed ? 'Passed' : 'Failed'} · ${ev.meta.mode} · ${ev.meta.labels} labels · prompt ${ev.meta.prompt_version}`
                        : 'Run src/eval_understanding.py',
                      title:
                        'The reading of each sample offer scored against the expected reading: trigger, relevance, covering campaign and conflicts, which decide the outcome. Simulated labels are copied from earlier readings and have not been checked by a person.',
                    },
                  ];
                  return (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pb-3 border-b border-white/10">
                      {tiles.map((t) => (
                        <div key={t.label} title={t.title} className="bg-black/40 border border-white/10 rounded-xl p-3.5">
                          <div className="text-[11px] font-bold uppercase tracking-wider text-[#7DB0FF]">{t.label}</div>
                          <div className="text-base font-black text-white mt-1">{t.value}</div>
                          <div className="text-xs text-[#A7B4C6] mt-0.5">{t.note}</div>
                        </div>
                      ))}
                    </div>
                  );
                })()}
              {logs.length === 0 ? (
                <p className="text-xs text-[#8A99AE] text-center py-8">
                  Nothing logged yet.
                </p>
              ) : (
                logs.map((entry, idx) => (
                  <div
                    key={idx}
                    className="flex items-center justify-between gap-3 bg-black/40 border border-white/10 rounded-xl p-3.5 text-xs"
                  >
                    <div className="min-w-0">
                      <span className="font-mono font-black text-[#60A5FA] mr-2">{entry.offer_id}</span>
                      <strong className="uppercase text-white mr-2">
                        {entry.event}
                        {entry.outcome ? `: ${entry.outcome}` : ''}
                        {entry.result ? ` → ${STATUS_LABELS[entry.result] || entry.result}` : ''}
                      </strong>
                      <span className="text-[#A7B4C6]">
                        by {entry.approver || entry.signer || entry.by || 'agent'}
                        {entry.role ? ` (${entry.role})` : ''}
                      </span>
                      {(entry.reason || entry.note || entry.detail) && (
                        <div className="text-[11px] text-[#8A99AE] mt-0.5">
                          “{[entry.reason || entry.note, entry.detail].filter(Boolean).join(' — ')}”
                        </div>
                      )}
                      <div className="text-[10px] font-mono text-[#7A889B] mt-0.5">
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
        actions={data?.action_library || []}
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
            className="fixed bottom-5 right-5 z-50 flex items-center gap-2 bg-[#2563EB] text-white text-xs font-extrabold px-4 py-3 rounded-2xl shadow-lg"
          >
            <CheckCircle2 className="w-4 h-4" />
            <span>{toast}</span>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}