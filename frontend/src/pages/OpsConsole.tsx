import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertTriangle,
  ArrowLeft,
  Bell,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  PanelRight,
  Phone,
  RefreshCw,
  Search,
  SendHorizontal,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  fetchBrands,
  fetchOpsConversationDetail,
  fetchOpsConversations,
  fetchOpsMetrics,
  getMessageText,
  sendHumanOpsMessage,
  sendOneReminder,
  submitVoiceDtmf,
  toggleTakeover,
  triggerVoiceFallback,
} from "../api";
import { KpiStrip } from "../components/KpiStrip";
import { TimelineDrawer } from "../components/TimelineDrawer";
import type {
  BrandConfig,
  ConversationDetail,
  ConversationFilters,
  ConversationSummary,
  OpsMetrics,
} from "../types";
import {
  formatInr,
  formatLanguageLabel,
  formatTimestamp,
  getBrandAvatarColor,
  getBrandInitials,
  getStateMeta,
  isTerminalState,
} from "../utils";

interface OpsConsoleProps {
  initialAwb?: string | null;
  jumpConvId?: string | null;
  sseTick: number;
  refreshNonce: number;
  onSeedSandbox: () => void;
  onSyncTms: () => void;
  seeding: boolean;
  syncing: boolean;
  onOpenInChat: (awb: string) => void;
  bannerFeedback: { type: "ok" | "error"; text: string } | null;
}

const DEFAULT_FILTERS: ConversationFilters = {
  state: "all",
  reason_code: "all",
  language: "all",
  brand: "all",
  needs_human: "all",
  opted_out: "all",
  q: "",
  source: "all",
};

const KNOWN_BRANDS = [
  "Bewakoof",
  "Bombay Shaving Co",
  "Lenskart Lite",
  "Mamaearth",
  "Plum",
  "Snitch",
  "Sugar Cosmetics",
  "The Souled Store",
  "Wakefit",
  "boAt",
];

type QuickTab = "all" | "human" | "active";

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

export function OpsConsole({
  initialAwb,
  jumpConvId,
  sseTick,
  refreshNonce,
  onSeedSandbox,
  onSyncTms,
  seeding,
  syncing,
  onOpenInChat,
  bannerFeedback,
}: OpsConsoleProps) {
  const [metrics, setMetrics] = useState<OpsMetrics | null>(null);
  const [metricsLoading, setMetricsLoading] = useState(true);
  const [filters, setFilters] = useState<ConversationFilters>(() => ({
    ...DEFAULT_FILTERS,
    q: initialAwb ?? "",
  }));
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ConversationDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [brands, setBrands] = useState<BrandConfig[]>([]);

  const [replyText, setReplyText] = useState("");
  const [sendingReply, setSendingReply] = useState(false);
  const [togglingTakeover, setTogglingTakeover] = useState(false);
  const [reminding, setReminding] = useState(false);
  const [triggeringVoice, setTriggeringVoice] = useState(false);
  const [submittingDtmf, setSubmittingDtmf] = useState(false);
  const [actionAlert, setActionAlert] = useState<{
    type: "ok" | "error";
    text: string;
  } | null>(null);
  const [showMasked, setShowMasked] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [showDetails, setShowDetails] = useState(true);
  const [quickTab, setQuickTab] = useState<QuickTab>("all");

  const threadEndRef = useRef<HTMLDivElement | null>(null);
  const queueRef = useRef<HTMLElement | null>(null);
  const threadPanelRef = useRef<HTMLElement | null>(null);

  const handleSelectConversation = (id: string) => {
    setSelectedId(id);
    if (typeof window !== "undefined" && window.innerWidth < 1024) {
      window.setTimeout(() => {
        threadPanelRef.current?.scrollIntoView({
          behavior: prefersReducedMotion() ? "auto" : "smooth",
          block: "start",
        });
      }, 60);
    }
  };

  useEffect(() => {
    if (initialAwb) {
      setFilters((prev) => ({ ...prev, q: initialAwb }));
    }
  }, [initialAwb]);

  useEffect(() => {
    if (jumpConvId) {
      setSelectedId(jumpConvId);
    }
  }, [jumpConvId]);

  useEffect(() => {
    fetchBrands()
      .then(setBrands)
      .catch(() => {});
  }, [refreshNonce]);

  const loadMetricsAndList = useCallback(async () => {
    try {
      const [m, list] = await Promise.all([
        fetchOpsMetrics(filters.source),
        fetchOpsConversations(filters),
      ]);
      setMetrics(m);
      setConversations(list);
      setListError(null);
      setSelectedId((prev) => {
        if (prev && list.some((c) => c.id === prev)) return prev;
        return list.length > 0 ? list[0].id : null;
      });
    } catch (err) {
      setListError(
        err instanceof Error
          ? err.message
          : "Unable to load NDR metrics and queue from the server."
      );
    } finally {
      setMetricsLoading(false);
      setListLoading(false);
    }
  }, [filters]);

  const loadDetail = useCallback(async (id: string) => {
    setDetailLoading(true);
    try {
      const d = await fetchOpsConversationDetail(id);
      setDetail(d);
    } catch (err) {
      setActionAlert({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : "Could not load conversation details.",
      });
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      loadMetricsAndList();
    }, 150);
    return () => window.clearTimeout(timer);
  }, [loadMetricsAndList, sseTick, refreshNonce]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    loadDetail(selectedId);
  }, [selectedId, loadDetail, sseTick, refreshNonce]);

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({
      behavior: prefersReducedMotion() ? "auto" : "smooth",
    });
  }, [detail?.messages.length]);

  const visibleConversations = useMemo(() => {
    if (quickTab === "human") {
      return conversations.filter((c) => c.needs_human || c.human_takeover);
    }
    if (quickTab === "active") {
      return conversations.filter(
        (c) => !isTerminalState(c.state) && !c.opted_out
      );
    }
    return conversations;
  }, [conversations, quickTab]);

  const humanCount = useMemo(
    () =>
      conversations.filter((c) => c.needs_human || c.human_takeover).length,
    [conversations]
  );

  const brandOptions = useMemo(() => {
    const set = new Set<string>(KNOWN_BRANDS);
    brands.forEach((b) => set.add(b.name));
    conversations.forEach((c) => {
      if (c.brand_name) set.add(c.brand_name);
    });
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [brands, conversations]);

  const activeConv = detail?.conversation ?? null;
  const activeShipment = detail?.shipment ?? null;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable);
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "d") {
        setShowDetails((v) => !v);
      } else if (k === "j" && visibleConversations.length > 0) {
        const idx = visibleConversations.findIndex((c) => c.id === selectedId);
        const next = visibleConversations[(idx + 1) % visibleConversations.length];
        if (next) setSelectedId(next.id);
      } else if (k === "k" && visibleConversations.length > 0) {
        const idx = visibleConversations.findIndex((c) => c.id === selectedId);
        const prev =
          visibleConversations[
            (idx - 1 + visibleConversations.length) % visibleConversations.length
          ];
        if (prev) setSelectedId(prev.id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [visibleConversations, selectedId]);

  const activeFilterCount = [
    filters.state !== "all",
    filters.reason_code !== "all",
    filters.language !== "all",
    filters.brand !== "all",
    filters.needs_human !== "all",
    filters.opted_out !== "all",
    filters.source !== "all",
  ].filter(Boolean).length;

  const handleTakeoverToggle = async () => {
    if (!activeConv) return;
    setTogglingTakeover(true);
    setActionAlert(null);
    const next = !activeConv.human_takeover;
    try {
      await toggleTakeover(activeConv.id, next);
      await Promise.all([loadDetail(activeConv.id), loadMetricsAndList()]);
      setActionAlert({
        type: "ok",
        text: next ? "Taken over. AI replies paused." : "Returned to AI agent.",
      });
    } catch (err) {
      setActionAlert({
        type: "error",
        text:
          err instanceof Error ? err.message : "Failed to toggle takeover.",
      });
    } finally {
      setTogglingTakeover(false);
    }
  };

  const handleSendHumanMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeConv || !replyText.trim()) return;
    setSendingReply(true);
    setActionAlert(null);
    try {
      await sendHumanOpsMessage(activeConv.id, replyText.trim());
      setReplyText("");
      await Promise.all([loadDetail(activeConv.id), loadMetricsAndList()]);
    } catch (err) {
      setActionAlert({
        type: "error",
        text:
          err instanceof Error ? err.message : "Failed to send operator reply.",
      });
    } finally {
      setSendingReply(false);
    }
  };

  const handleRemind = async () => {
    if (!activeConv) return;
    setReminding(true);
    setActionAlert(null);
    try {
      await sendOneReminder(activeConv.id);
      await Promise.all([loadDetail(activeConv.id), loadMetricsAndList()]);
      setActionAlert({
        type: "ok",
        text:
          (activeConv.reminder_count ?? 0) === 0
            ? "Sent 1 reminder."
            : "Escalated to Ops and queued voice fallback.",
      });
    } catch (err) {
      setActionAlert({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : "Cannot send reminder for this conversation.",
      });
    } finally {
      setReminding(false);
    }
  };

  const handleVoiceFallback = async () => {
    if (!activeConv) return;
    setTriggeringVoice(true);
    setActionAlert(null);
    try {
      await triggerVoiceFallback(activeConv.id);
      await Promise.all([loadDetail(activeConv.id), loadMetricsAndList()]);
      setActionAlert({
        type: "ok",
        text: "Voice fallback call queued.",
      });
    } catch (err) {
      setActionAlert({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : "Failed to trigger voice fallback.",
      });
    } finally {
      setTriggeringVoice(false);
    }
  };

  const handleVoiceDtmf = async (
    callId: string | number,
    digit: "1" | "2" | "3"
  ) => {
    if (!activeConv) return;
    setSubmittingDtmf(true);
    setActionAlert(null);
    try {
      const res = await submitVoiceDtmf(callId, digit);
      await Promise.all([loadDetail(activeConv.id), loadMetricsAndList()]);
      setActionAlert({
        type: "ok",
        text: `Key ${digit} recorded (${String(res.outcome ?? "updated")}).`,
      });
    } catch (err) {
      setActionAlert({
        type: "error",
        text: err instanceof Error ? err.message : "DTMF action failed.",
      });
    } finally {
      setSubmittingDtmf(false);
    }
  };

  const activeMeta = activeConv ? getStateMeta(activeConv.state) : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <KpiStrip metrics={metrics} loading={metricsLoading} />

      <AnimatePresence>
        {bannerFeedback && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ type: "spring", bounce: 0, duration: 0.25 }}
            role="status"
            aria-live="polite"
            className="mx-auto w-full max-w-[1680px] shrink-0 px-3 pb-2.5 sm:px-5"
          >
            <div
              className={`rounded-xl border px-4 py-2 text-xs font-semibold shadow-xs ${
                bannerFeedback.type === "ok"
                  ? "border-rescue-border bg-rescue-soft/95 text-rescue"
                  : "border-crimson-border bg-crimson-soft/95 text-crimson"
              }`}
            >
              {bannerFeedback.text}
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {listError && (
        <div
          role="alert"
          className="mx-auto w-full max-w-[1680px] shrink-0 px-3 pb-2.5 sm:px-5"
        >
          <div className="flex items-center justify-between gap-3 rounded-xl border border-crimson-border bg-crimson-soft/95 px-4 py-2 text-xs text-crimson shadow-xs">
            <span className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={1.75} />
              {listError}
            </span>
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={loadMetricsAndList}
              className="whitespace-nowrap border-crimson/30 bg-white text-crimson hover:bg-crimson-soft"
            >
              Retry
            </Button>
          </div>
        </div>
      )}

      {/* Floating Apple Liquid Glass Workbench */}
      <div
        className={`mx-auto grid w-full max-w-[1680px] min-h-0 min-w-0 flex-1 grid-cols-1 gap-3 px-3 pb-3 sm:px-5 sm:pb-4 ${
          showDetails
            ? "lg:grid-cols-[336px_minmax(0,1fr)_308px]"
            : "lg:grid-cols-[336px_minmax(0,1fr)]"
        }`}
      >
        {/* LEFT PANEL: Floating Glass Queue */}
        <section
          ref={queueRef}
          aria-label="NDR Shipment Queue"
          className="liquid-glass flex min-h-[380px] min-w-0 flex-col overflow-hidden rounded-2xl lg:min-h-0"
        >
          <div className="shrink-0 space-y-2.5 border-b border-canopy/10 p-3">
            <div className="flex items-center gap-2">
              <div className="relative min-w-0 flex-1">
                <Search
                  className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                  strokeWidth={1.75}
                />
                <Input
                  type="text"
                  value={filters.q}
                  onChange={(e) =>
                    setFilters((f) => ({ ...f, q: e.target.value }))
                  }
                  aria-label="Search AWB"
                  placeholder="Search AWB…"
                  className="h-9 rounded-xl border-canopy/10 bg-white/75 pl-9 text-base placeholder:text-muted-foreground focus-visible:border-canopy focus-visible:bg-white sm:text-[13px]"
                />
              </div>

              <button
                type="button"
                onClick={() => setShowFilters((v) => !v)}
                aria-expanded={showFilters}
                aria-label="Toggle filters"
                title="Filters"
                className={`press-tactile relative inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold ${
                  showFilters || activeFilterCount > 0
                    ? "border-canopy bg-canopy text-white"
                    : "border-canopy/12 bg-white/75 text-ink-secondary hover:bg-white hover:text-canopy"
                }`}
              >
                <SlidersHorizontal className="h-4 w-4" strokeWidth={1.75} />
                {activeFilterCount > 0 && (
                  <span className="num-tab absolute -top-1.5 -right-1.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-marigold-bright px-1 text-[11px] font-bold text-canopy-ink">
                    {activeFilterCount}
                  </span>
                )}
              </button>
            </div>

            <AnimatePresence initial={false}>
              {showFilters && (
                <motion.div
                  key="queue-filters"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{ type: "spring", bounce: 0, duration: 0.28 }}
                  className="overflow-hidden"
                >
                  <div className="grid grid-cols-2 gap-2 pt-1 pb-1.5">
                    <Select
                      value={filters.state}
                      onValueChange={(v) =>
                        setFilters((f) => ({ ...f, state: v }))
                      }
                    >
                      <SelectTrigger
                        size="sm"
                        aria-label="Filter by state"
                        className="w-full min-w-0 bg-white/85 text-xs"
                      >
                        <SelectValue placeholder="All states" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">All states</SelectItem>
                        <SelectItem value="COLLECTING">Active</SelectItem>
                        <SelectItem value="AWAITING_CONFIRMATION">
                          Confirming
                        </SelectItem>
                        <SelectItem value="RESOLVED_RESCHEDULED">
                          Rescheduled
                        </SelectItem>
                        <SelectItem value="RESOLVED_ADDRESS_UPDATED">
                          Address saved
                        </SelectItem>
                        <SelectItem value="RESOLVED_PREPAID_SWITCH">
                          Prepaid sent
                        </SelectItem>
                        <SelectItem value="RESOLVED_RTO_CONFIRMED">
                          RTO
                        </SelectItem>
                        <SelectItem value="ESCALATED_HUMAN">
                          Needs human
                        </SelectItem>
                        <SelectItem value="CLOSED_OPT_OUT">
                          Opted out
                        </SelectItem>
                        <SelectItem value="CLOSED_ABUSE">Closed</SelectItem>
                      </SelectContent>
                    </Select>

                    <Select
                      value={filters.reason_code}
                      onValueChange={(v) =>
                        setFilters((f) => ({ ...f, reason_code: v }))
                      }
                    >
                      <SelectTrigger
                        size="sm"
                        aria-label="Filter by failure reason"
                        className="w-full min-w-0 bg-white/85 text-xs"
                      >
                        <SelectValue placeholder="All reasons" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">All reasons</SelectItem>
                        <SelectItem value="CUSTOMER_NOT_REACHABLE">
                          Unreachable
                        </SelectItem>
                        <SelectItem value="ADDRESS_ISSUE">
                          Address issue
                        </SelectItem>
                        <SelectItem value="FUTURE_DELIVERY_REQUESTED">
                          Future date
                        </SelectItem>
                        <SelectItem value="CUSTOMER_REFUSED">
                          Refused
                        </SelectItem>
                        <SelectItem value="COD_NOT_READY">
                          COD not ready
                        </SelectItem>
                      </SelectContent>
                    </Select>

                    <Select
                      value={filters.language}
                      onValueChange={(v) =>
                        setFilters((f) => ({ ...f, language: v }))
                      }
                    >
                      <SelectTrigger
                        size="sm"
                        aria-label="Filter by language"
                        className="w-full min-w-0 bg-white/85 text-xs"
                      >
                        <SelectValue placeholder="All languages" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">All languages</SelectItem>
                        <SelectItem value="en">English</SelectItem>
                        <SelectItem value="hinglish">Hinglish</SelectItem>
                        <SelectItem value="hi">Hindi</SelectItem>
                        <SelectItem value="ta">Tamil</SelectItem>
                      </SelectContent>
                    </Select>

                    <Select
                      value={filters.brand}
                      onValueChange={(v) =>
                        setFilters((f) => ({ ...f, brand: v }))
                      }
                    >
                      <SelectTrigger
                        size="sm"
                        aria-label="Filter by brand"
                        className="w-full min-w-0 bg-white/85 text-xs"
                      >
                        <SelectValue placeholder="All brands" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">All brands</SelectItem>
                        {brandOptions.map((b) => (
                          <SelectItem key={b} value={b}>
                            {b}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>

                    <Select
                      value={filters.source}
                      onValueChange={(v) =>
                        setFilters((f) => ({ ...f, source: v }))
                      }
                    >
                      <SelectTrigger
                        size="sm"
                        aria-label="Filter by source"
                        className="col-span-2 w-full min-w-0 bg-white/85 text-xs"
                      >
                        <SelectValue placeholder="Source" />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">All sources</SelectItem>
                        <SelectItem value="live">
                          Live chat &amp; sync
                        </SelectItem>
                        <SelectItem value="eval">Eval harness</SelectItem>
                      </SelectContent>
                    </Select>

                    {activeFilterCount > 0 && (
                      <button
                        type="button"
                        onClick={() =>
                          setFilters({ ...DEFAULT_FILTERS, q: filters.q })
                        }
                        className="col-span-2 inline-flex items-center justify-center gap-1 rounded-lg py-1 text-xs font-semibold text-marigold-dark hover:bg-marigold-soft"
                      >
                        <X className="h-3 w-3" strokeWidth={2} />
                        Reset filters
                      </button>
                    )}
                  </div>
                </motion.div>
              )}
            </AnimatePresence>

            {/* Sliding spring triage tabs */}
            <div className="flex items-center justify-between gap-2">
              <div className="relative flex items-center gap-0.5 rounded-xl bg-canopy/8 p-1">
                {(
                  [
                    { id: "all", label: "All" },
                    { id: "human", label: "Urgent", count: humanCount },
                    { id: "active", label: "Active" },
                  ] as { id: QuickTab; label: string; count?: number }[]
                ).map((t) => {
                  const active = quickTab === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setQuickTab(t.id)}
                      className={`relative z-10 whitespace-nowrap rounded-lg px-2.5 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold ${
                        active
                          ? "text-white"
                          : "text-ink-secondary hover:text-canopy"
                      }`}
                    >
                      {active && (
                        <motion.span
                          layoutId="queue-tab-pill"
                          transition={{
                            type: "spring",
                            stiffness: 460,
                            damping: 34,
                          }}
                          className="absolute inset-0 -z-10 rounded-lg bg-canopy shadow-xs"
                        />
                      )}
                      {t.label}
                      {typeof t.count === "number" && t.count > 0 && (
                        <span
                          className={`num-tab ml-1.5 rounded-full px-1.5 py-0.5 text-[11px] ${
                            active
                              ? "bg-marigold-bright text-canopy-ink"
                              : "bg-marigold-soft text-marigold-dark"
                          }`}
                        >
                          {t.count}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>

              <button
                type="button"
                onClick={loadMetricsAndList}
                aria-label="Refresh queue"
                title="Refresh"
                className="press-tactile rounded-lg p-1.5 text-muted-foreground hover:bg-white/70 hover:text-canopy focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
              >
                <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} />
              </button>
            </div>
          </div>

          <ScrollArea className="min-h-0 flex-1">
            <div className="space-y-1 p-2">
              {listLoading && conversations.length === 0 ? (
                <div className="space-y-2 p-2">
                  {Array.from({ length: 6 }).map((_, idx) => (
                    <div key={idx} className="flex gap-3 py-2.5">
                      <div className="h-9 w-9 shrink-0 rounded-xl skeleton-shimmer" />
                      <div className="flex-1 space-y-2">
                        <div className="h-4 w-28 skeleton-shimmer" />
                        <div className="h-3 w-40 skeleton-shimmer" />
                      </div>
                    </div>
                  ))}
                </div>
              ) : visibleConversations.length === 0 && !listError ? (
                <div className="p-8 text-center">
                  <p className="font-display text-sm font-semibold text-canopy">
                    No shipments here
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                    {quickTab !== "all" || activeFilterCount > 0 || filters.q
                      ? "Clear your search or switch tabs."
                      : "Seed demo orders or sync from TMS."}
                  </p>
                  {quickTab === "all" &&
                    activeFilterCount === 0 &&
                    !filters.q && (
                      <div className="mt-4 flex justify-center gap-2">
                        <Button
                          type="button"
                          size="sm"
                          onClick={onSeedSandbox}
                          disabled={seeding}
                          className="bg-marigold-bright font-semibold text-canopy-ink hover:bg-[#f7bd5c]"
                        >
                          {seeding ? "Seeding…" : "Seed demo"}
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={onSyncTms}
                          disabled={syncing}
                        >
                          Sync
                        </Button>
                      </div>
                    )}
                </div>
              ) : (
                visibleConversations.map((c) => {
                  const selected = c.id === selectedId;
                  const meta = getStateMeta(c.state);
                  const attemptNo = c.attempt_no ?? c.shipment?.attempt_no ?? 1;
                  return (
                    <motion.button
                      key={c.id}
                      type="button"
                      whileTap={{ scale: 0.982 }}
                      transition={{ type: "spring", stiffness: 520, damping: 32 }}
                      onClick={() => handleSelectConversation(c.id)}
                      aria-current={selected ? "true" : undefined}
                      className="relative flex w-full min-w-0 items-start gap-3 rounded-xl px-3 py-3 text-left transition-colors hover:bg-white/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-marigold"
                    >
                      {selected && (
                        <motion.span
                          layoutId="queue-row-active"
                          transition={{
                            type: "spring",
                            stiffness: 420,
                            damping: 34,
                          }}
                          className="pointer-events-none absolute inset-0 rounded-xl bg-white shadow-sm ring-1 ring-canopy/10"
                        />
                      )}

                      <span
                        aria-hidden="true"
                        className="relative z-10 mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-[11px] font-bold text-white shadow-xs"
                        style={{
                          backgroundColor: getBrandAvatarColor(c.brand_name),
                        }}
                      >
                        {getBrandInitials(c.brand_name)}
                      </span>

                      <div className="relative z-10 min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-[13.5px] font-semibold text-canopy">
                            {c.brand_name}
                          </span>
                          <span className="font-display num-tab shrink-0 text-[13px] font-bold text-canopy">
                            {formatInr(c.cod_amount)}
                          </span>
                        </div>

                        <div className="mt-1 flex items-center gap-1.5 text-xs">
                          <span
                            aria-hidden="true"
                            className={`h-1.5 w-1.5 shrink-0 rounded-full ${meta.dotClass}`}
                          />
                          <span className={`font-semibold ${meta.textClass}`}>
                            {c.human_takeover ? "Takeover" : meta.label}
                          </span>
                          <span className="num-id truncate font-mono text-[11px] text-muted-foreground">
                            {c.awb}
                          </span>
                          {attemptNo >= 2 && (
                            <span className="num-tab ml-auto shrink-0 text-[11px] font-semibold text-marigold-dark">
                              A{attemptNo}
                            </span>
                          )}
                        </div>

                        {c.last_message_preview && (
                          <p className="mt-1 line-clamp-1 text-xs text-muted-foreground">
                            {c.last_message_preview}
                          </p>
                        )}
                      </div>
                    </motion.button>
                  );
                })
              )}
            </div>
          </ScrollArea>

          <div className="hidden shrink-0 items-center justify-between border-t border-canopy/10 px-3.5 py-2 text-[11px] text-muted-foreground lg:flex">
            <span className="inline-flex items-center gap-1">
              <kbd className="rounded border border-canopy/15 bg-white/75 px-1 font-mono text-[11px] leading-tight">
                J
              </kbd>
              <kbd className="rounded border border-canopy/15 bg-white/75 px-1 font-mono text-[11px] leading-tight">
                K
              </kbd>
              <span className="ml-0.5">Move</span>
            </span>
            <span className="inline-flex items-center gap-1">
              <kbd className="rounded border border-canopy/15 bg-white/75 px-1 font-mono text-[11px] leading-tight">
                D
              </kbd>
              <span className="ml-0.5">Details</span>
            </span>
            <span className="inline-flex items-center gap-1">
              <kbd className="rounded border border-canopy/15 bg-white/75 px-1 font-mono text-[11px] leading-tight">
                ⌘K
              </kbd>
              <span className="ml-0.5">Jump</span>
            </span>
          </div>
        </section>

        {/* CENTER PANEL: Solid Cotton-Paper Waybill Thread (material contrast vs frosted side glass!) */}
        <section
          ref={threadPanelRef}
          aria-label="Conversation thread"
          className="paper-thread flex min-h-[520px] min-w-0 scroll-mt-20 flex-col overflow-hidden rounded-2xl lg:min-h-0"
        >
          <AnimatePresence mode="wait">
            {!activeConv || !activeShipment ? (
              <motion.div
                key="empty-thread"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="flex flex-1 items-center justify-center p-10 text-center"
              >
                <div className="max-w-xs">
                  <h2 className="font-display text-base font-semibold text-canopy">
                    Pick a shipment
                  </h2>
                  <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
                    Review the conversation, step in if needed, or inspect TMS
                    write-back status.
                  </p>
                </div>
              </motion.div>
            ) : (
              <motion.div
                key={activeConv.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -5 }}
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                className="flex min-h-0 flex-1 flex-col"
              >
                {/* Thread Header */}
                <div className="shrink-0 border-b border-canopy/10 bg-white/60 px-4 py-3 sm:px-5">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
                      <button
                        type="button"
                        onClick={() =>
                          queueRef.current?.scrollIntoView({
                            behavior: prefersReducedMotion() ? "auto" : "smooth",
                            block: "start",
                          })
                        }
                        aria-label="Back to queue"
                        className="press-tactile inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-ink-secondary hover:bg-canopy/8 hover:text-canopy lg:hidden"
                      >
                        <ArrowLeft className="h-4 w-4" strokeWidth={1.75} />
                      </button>

                      <span
                        aria-hidden="true"
                        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-xs font-bold text-white shadow-xs"
                        style={{
                          backgroundColor: getBrandAvatarColor(
                            activeShipment.brand_name
                          ),
                        }}
                      >
                        {getBrandInitials(activeShipment.brand_name)}
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2.5">
                          <h2 className="font-display truncate text-[16px] font-bold text-canopy">
                            {activeShipment.brand_name}
                          </h2>
                          {activeMeta &&
                            (isTerminalState(activeConv.state) ? (
                              <motion.span
                                key={`stamp-${activeConv.id}-${activeConv.state}`}
                                initial={{ scale: 1.24, opacity: 0, rotate: -6 }}
                                animate={{ scale: 1, opacity: 1, rotate: -2.5 }}
                                transition={{
                                  type: "spring",
                                  stiffness: 420,
                                  damping: 26,
                                }}
                                className={`dispatch-stamp inline-flex shrink-0 items-center rounded-sm px-2 py-0.5 text-[11px] font-semibold leading-none ${activeMeta.textClass}`}
                              >
                                {activeMeta.label}
                              </motion.span>
                            ) : (
                              <span
                                className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${activeMeta.toneClass}`}
                              >
                                <span
                                  className={`h-1.5 w-1.5 rounded-full ${activeMeta.dotClass}`}
                                />
                                {activeConv.human_takeover
                                  ? "Takeover"
                                  : activeMeta.label}
                              </span>
                            ))}
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-2.5 text-xs text-muted-foreground">
                          <span className="num-id font-mono text-[11px] text-ink-secondary">
                            {activeConv.awb}
                          </span>
                          <span className="num-tab">
                            {formatInr(activeShipment.cod_amount)} COD
                          </span>
                          <span>{formatLanguageLabel(activeConv.language)}</span>
                          {activeShipment.city && (
                            <span>{activeShipment.city}</span>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5">
                      <Button
                        type="button"
                        size="icon-sm"
                        variant="ghost"
                        aria-pressed={showMasked}
                        onClick={() => setShowMasked((v) => !v)}
                        title={showMasked ? "Show full text" : "Mask PII"}
                        aria-label={showMasked ? "Show full text" : "Mask PII"}
                        className={
                          showMasked
                            ? "bg-canopy-soft text-canopy"
                            : "text-ink-secondary hover:bg-canopy/8 hover:text-canopy"
                        }
                      >
                        {showMasked ? (
                          <EyeOff className="h-4 w-4" strokeWidth={1.75} />
                        ) : (
                          <Eye className="h-4 w-4" strokeWidth={1.75} />
                        )}
                      </Button>

                      <Button
                        type="button"
                        size="icon-sm"
                        variant="ghost"
                        onClick={handleRemind}
                        disabled={
                          reminding ||
                          activeConv.opted_out ||
                          activeConv.human_takeover ||
                          isTerminalState(activeConv.state)
                        }
                        title={
                          (activeConv.reminder_count ?? 0) === 0
                            ? "Send reminder"
                            : "Escalate reminder to voice"
                        }
                        aria-label="Send reminder"
                        className="text-ink-secondary hover:bg-canopy/8 hover:text-canopy"
                      >
                        <Bell className="h-4 w-4" strokeWidth={1.75} />
                      </Button>

                      <Button
                        type="button"
                        size="icon-sm"
                        variant="ghost"
                        onClick={handleVoiceFallback}
                        disabled={triggeringVoice || activeConv.opted_out}
                        title="Trigger voice call"
                        aria-label="Trigger voice call"
                        className="text-ink-secondary hover:bg-canopy/8 hover:text-canopy"
                      >
                        <Phone className="h-4 w-4" strokeWidth={1.75} />
                      </Button>

                      <Button
                        type="button"
                        size="icon-sm"
                        variant="ghost"
                        aria-pressed={showDetails}
                        onClick={() => setShowDetails((v) => !v)}
                        title={showDetails ? "Hide details" : "Show details"}
                        aria-label={
                          showDetails ? "Hide details" : "Show details"
                        }
                        className={
                          showDetails
                            ? "hidden bg-canopy/10 text-canopy lg:inline-flex"
                            : "hidden text-ink-secondary hover:bg-canopy/8 hover:text-canopy lg:inline-flex"
                        }
                      >
                        <PanelRight className="h-4 w-4" strokeWidth={1.75} />
                      </Button>

                      <Button
                        type="button"
                        size="sm"
                        onClick={handleTakeoverToggle}
                        disabled={togglingTakeover}
                        className={
                          activeConv.human_takeover
                            ? "ml-1 whitespace-nowrap bg-marigold-bright font-semibold text-canopy-ink hover:bg-[#f7bd5c]"
                            : "ml-1 whitespace-nowrap bg-canopy font-semibold text-white hover:bg-canopy-hover"
                        }
                      >
                        {activeConv.human_takeover ? "Release" : "Take over"}
                      </Button>
                    </div>
                  </div>

                  <AnimatePresence>
                    {actionAlert && (
                      <motion.div
                        initial={{ opacity: 0, y: -4 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -4 }}
                        role="status"
                        aria-live="polite"
                        className={`mt-2.5 flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-medium ${
                          actionAlert.type === "ok"
                            ? "border-rescue-border bg-rescue-soft text-rescue"
                            : "border-crimson-border bg-crimson-soft text-crimson"
                        }`}
                      >
                        {actionAlert.type === "ok" ? (
                          <CheckCircle2
                            className="h-3.5 w-3.5 shrink-0"
                            strokeWidth={2}
                          />
                        ) : (
                          <AlertTriangle
                            className="h-3.5 w-3.5 shrink-0"
                            strokeWidth={2}
                          />
                        )}
                        <span>{actionAlert.text}</span>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>

                {/* Soft luminous message well */}
                <ScrollArea className="liquid-well min-h-0 flex-1">
                  <div className="mx-auto max-w-[740px] px-4 py-6 sm:px-7">
                    {detailLoading && !detail ? (
                      <div className="space-y-5">
                        <div className="flex justify-end">
                          <div className="h-12 w-64 max-w-[75%] rounded-2xl skeleton-shimmer" />
                        </div>
                        <div className="flex justify-start">
                          <div className="h-12 w-56 max-w-[75%] rounded-2xl skeleton-shimmer" />
                        </div>
                      </div>
                    ) : (
                      <div className="space-y-4">
                        {detail?.messages.map((msg, idx) => {
                          const isCustomer = msg.sender === "customer";
                          const isHumanOps = msg.sender === "human_ops";
                          const isSystem = msg.sender === "system";
                          const content = showMasked
                            ? msg.text_masked ?? getMessageText(msg)
                            : getMessageText(msg);

                          if (isSystem) {
                            return (
                              <motion.div
                                key={msg.id}
                                initial={{ opacity: 0, scale: 0.96 }}
                                animate={{ opacity: 1, scale: 1 }}
                                transition={{
                                  type: "spring",
                                  stiffness: 380,
                                  damping: 30,
                                }}
                                className="flex justify-center py-1"
                              >
                                <span className="rounded-full bg-white/85 px-3 py-1 text-xs text-muted-foreground shadow-xs">
                                  {content}
                                </span>
                              </motion.div>
                            );
                          }

                          const senderLabel = isCustomer
                            ? "Customer"
                            : isHumanOps
                            ? "Ops"
                            : "AI agent";

                          return (
                            <motion.div
                              key={msg.id}
                              initial={{ opacity: 0, y: 8, scale: 0.975 }}
                              animate={{ opacity: 1, y: 0, scale: 1 }}
                              transition={{
                                type: "spring",
                                stiffness: 380,
                                damping: 32,
                                delay: Math.min(idx * 0.03, 0.12),
                              }}
                              className={`flex flex-col ${
                                isCustomer ? "items-start" : "items-end"
                              }`}
                            >
                              <div
                                className={`max-w-[min(82%,58ch)] rounded-2xl px-4 py-2.5 text-[14px] leading-[1.58] shadow-xs whitespace-pre-wrap break-words ${
                                  isCustomer
                                    ? "rounded-tl-sm border border-white/90 bg-white text-canopy"
                                    : isHumanOps
                                    ? "rounded-tr-sm border border-marigold-border bg-marigold-soft text-canopy"
                                    : "rounded-tr-sm bg-canopy text-white"
                                }`}
                              >
                                {content}
                              </div>
                              <div className="mt-1 flex items-center gap-2 px-1 text-[11px] text-muted-foreground">
                                <span className="font-medium">
                                  {senderLabel}
                                </span>
                                <span className="num-tab">
                                  {formatTimestamp(msg.created_at)}
                                </span>
                              </div>
                            </motion.div>
                          );
                        })}
                        <div ref={threadEndRef} />
                      </div>
                    )}
                  </div>
                </ScrollArea>

                {/* Composer */}
                <form
                  onSubmit={handleSendHumanMessage}
                  className="shrink-0 border-t border-canopy/10 bg-white/65 px-4 py-3 sm:px-6"
                >
                  <div className="mx-auto max-w-[740px]">
                    {activeConv.opted_out ? (
                      <div className="rounded-xl border border-crimson-border bg-crimson-soft px-3.5 py-2.5 text-[13px] font-medium text-crimson">
                        Customer opted out. Outbound messages are blocked.
                      </div>
                    ) : (
                      <div className="flex items-center gap-2 rounded-2xl border border-canopy/12 bg-white/90 p-1.5 pl-4 shadow-xs focus-within:border-canopy focus-within:bg-white focus-within:ring-2 focus-within:ring-canopy/12">
                        <input
                          type="text"
                          value={replyText}
                          onChange={(e) => setReplyText(e.target.value)}
                          aria-label="Human operator reply"
                          placeholder={
                            activeConv.human_takeover
                              ? "Reply as Ops…"
                              : "Message customer directly…"
                          }
                          className="h-9 min-w-0 flex-1 bg-transparent text-base text-canopy placeholder:text-muted-foreground focus:outline-none sm:text-[14px]"
                        />
                        <Button
                          type="submit"
                          size="sm"
                          disabled={sendingReply || !replyText.trim()}
                          className="btn-sheen h-9 shrink-0 rounded-xl bg-marigold-bright px-4 font-semibold text-canopy-ink shadow-xs hover:bg-[#f7bd5c] disabled:bg-canopy/10 disabled:text-muted-foreground"
                        >
                          {sendingReply ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : (
                            <SendHorizontal
                              className="h-4 w-4"
                              strokeWidth={1.9}
                            />
                          )}
                          <span className="hidden sm:inline">Send</span>
                        </Button>
                      </div>
                    )}
                  </div>
                </form>
              </motion.div>
            )}
          </AnimatePresence>
        </section>

        {/* RIGHT PANEL: Spring-animated Shipment Route Card */}
        <AnimatePresence initial={false}>
          {showDetails && (
            <motion.section
              key="details-pane"
              initial={{ opacity: 0, x: 16 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: 16 }}
              transition={{ type: "spring", bounce: 0, duration: 0.3 }}
              aria-label="Shipment details and activity"
              className="min-h-[380px] min-w-0 lg:min-h-0"
            >
              {detail ? (
                <TimelineDrawer
                  detail={detail}
                  onTriggerVoice={handleVoiceFallback}
                  onVoiceDtmf={handleVoiceDtmf}
                  triggeringVoice={triggeringVoice}
                  submittingDtmf={submittingDtmf}
                  onOpenInChat={onOpenInChat}
                />
              ) : (
                <div className="liquid-glass flex h-full items-center justify-center rounded-2xl p-6 text-center text-xs text-muted-foreground">
                  Shipment details appear here once you select a conversation.
                </div>
              )}
            </motion.section>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
