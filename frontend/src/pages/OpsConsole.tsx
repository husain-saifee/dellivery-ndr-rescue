import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Bell,
  Bot,
  DatabaseZap,
  Filter,
  Loader2,
  PhoneCall,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  UserCheck,
  UserCog,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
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
  formatReasonCode,
  formatTimestamp,
  getStateMeta,
  isTerminalState,
} from "../utils";

interface OpsConsoleProps {
  initialAwb?: string | null;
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

export function OpsConsole({
  initialAwb,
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
  const [showFilters, setShowFilters] = useState(true);

  const threadEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (initialAwb) {
      setFilters((prev) => ({ ...prev, q: initialAwb }));
    }
  }, [initialAwb]);

  useEffect(() => {
    fetchBrands()
      .then(setBrands)
      .catch(() => {
        // Fallback to KNOWN_BRANDS
      });
  }, [refreshNonce]);

  const loadMetricsAndList = useCallback(async () => {
    try {
      const [m, list] = await Promise.all([
        fetchOpsMetrics(filters.source),
        fetchOpsConversations(filters),
      ]);
      setMetrics(m);
      setConversations(list);
      setSelectedId((prev) => {
        if (prev && list.some((c) => c.id === prev)) return prev;
        return list.length > 0 ? list[0].id : null;
      });
    } catch {
      // Keep previous data if transient error occurs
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
    threadEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [detail?.messages.length]);

  const brandOptions = useMemo(() => {
    const set = new Set<string>(KNOWN_BRANDS);
    brands.forEach((b) => set.add(b.name));
    conversations.forEach((c) => {
      if (c.brand_name) set.add(c.brand_name);
    });
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [brands, conversations]);

  const activeConv = detail?.conversation ?? null;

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
        text: next
          ? "Human takeover active. Automated AI replies paused."
          : "Conversation handed back to automated agent.",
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
            ? "Sent 1 customer reminder."
            : "Reminder limit reached; escalated to ops and queued voice fallback.",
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
        text: "Outbound voice fallback call queued.",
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
        text: `IVR DTMF ${digit} executed (${String(res.outcome ?? "updated")}).`,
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

  const hasActiveFilters =
    filters.state !== "all" ||
    filters.reason_code !== "all" ||
    filters.language !== "all" ||
    filters.brand !== "all" ||
    filters.needs_human !== "all" ||
    filters.opted_out !== "all" ||
    filters.source !== "all" ||
    filters.q.trim() !== "";

  return (
    <div className="flex min-h-[calc(100vh-57px)] flex-col bg-background">
      <KpiStrip metrics={metrics} loading={metricsLoading} />

      {bannerFeedback && (
        <div
          role="status"
          aria-live="polite"
          className={`border-b px-6 py-2 text-xs font-medium ${
            bannerFeedback.type === "ok"
              ? "border-rescue/25 bg-rescue-soft text-rescue"
              : "border-crimson/25 bg-crimson-soft text-crimson"
          }`}
        >
          {bannerFeedback.text}
        </div>
      )}

      {/* Main 3-pane operational workbench */}
      <div className="mx-auto grid w-full max-w-[1640px] flex-1 grid-cols-1 lg:grid-cols-[360px_1fr_350px]">
        {/* LEFT PANE: Filterable Queue */}
        <section
          aria-label="NDR Shipment Queue"
          className="flex min-h-[420px] flex-col border-b border-border bg-card lg:h-[calc(100vh-134px)] lg:border-r lg:border-b-0"
        >
          <div className="border-b border-border p-3">
            <div className="flex items-center gap-2">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                <Input
                  type="text"
                  value={filters.q}
                  onChange={(e) =>
                    setFilters((f) => ({ ...f, q: e.target.value }))
                  }
                  aria-label="Search AWB"
                  placeholder="Search AWB (e.g. DLV...)"
                  className="h-8 bg-background pl-8 font-mono text-xs placeholder:font-sans"
                />
              </div>
              <Button
                type="button"
                size="sm"
                variant={showFilters || hasActiveFilters ? "secondary" : "outline"}
                onClick={() => setShowFilters((v) => !v)}
                aria-expanded={showFilters}
                className={
                  showFilters || hasActiveFilters
                    ? "border border-ops/30 bg-ops-soft text-ops-dark"
                    : ""
                }
              >
                <Filter className="h-3.5 w-3.5" />
                Filters
              </Button>
            </div>

            {showFilters && (
              <div className="mt-2.5 grid grid-cols-2 gap-1.5">
                <Select
                  value={filters.state}
                  onValueChange={(v) => setFilters((f) => ({ ...f, state: v }))}
                >
                  <SelectTrigger
                    size="sm"
                    aria-label="Filter by state"
                    className="w-full bg-background text-[11px]"
                  >
                    <SelectValue placeholder="All states" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All states</SelectItem>
                    <SelectItem value="COLLECTING">Collecting</SelectItem>
                    <SelectItem value="AWAITING_CONFIRMATION">
                      Awaiting confirm
                    </SelectItem>
                    <SelectItem value="RESOLVED_RESCHEDULED">
                      Rescheduled
                    </SelectItem>
                    <SelectItem value="RESOLVED_ADDRESS_UPDATED">
                      Address updated
                    </SelectItem>
                    <SelectItem value="RESOLVED_PREPAID_SWITCH">
                      Prepaid switch
                    </SelectItem>
                    <SelectItem value="RESOLVED_RTO_CONFIRMED">
                      RTO confirmed
                    </SelectItem>
                    <SelectItem value="ESCALATED_HUMAN">
                      Escalated human
                    </SelectItem>
                    <SelectItem value="CLOSED_OPT_OUT">
                      Opted out (STOP)
                    </SelectItem>
                    <SelectItem value="CLOSED_ABUSE">Closed (abuse)</SelectItem>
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
                    className="w-full bg-background text-[11px]"
                  >
                    <SelectValue placeholder="All reasons" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All reasons</SelectItem>
                    <SelectItem value="CUSTOMER_NOT_REACHABLE">
                      Unreachable
                    </SelectItem>
                    <SelectItem value="ADDRESS_ISSUE">Address issue</SelectItem>
                    <SelectItem value="FUTURE_DELIVERY_REQUESTED">
                      Future delivery
                    </SelectItem>
                    <SelectItem value="CUSTOMER_REFUSED">Refused</SelectItem>
                    <SelectItem value="COD_NOT_READY">COD not ready</SelectItem>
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
                    className="w-full bg-background text-[11px]"
                  >
                    <SelectValue placeholder="All languages" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All languages</SelectItem>
                    <SelectItem value="en">English</SelectItem>
                    <SelectItem value="hinglish">Hinglish</SelectItem>
                    <SelectItem value="hi">Hindi (Devanagari)</SelectItem>
                    <SelectItem value="ta">Tamil</SelectItem>
                  </SelectContent>
                </Select>

                <Select
                  value={filters.brand}
                  onValueChange={(v) => setFilters((f) => ({ ...f, brand: v }))}
                >
                  <SelectTrigger
                    size="sm"
                    aria-label="Filter by brand"
                    className="w-full bg-background text-[11px]"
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
                  value={filters.needs_human}
                  onValueChange={(v) =>
                    setFilters((f) => ({ ...f, needs_human: v }))
                  }
                >
                  <SelectTrigger
                    size="sm"
                    aria-label="Filter by needs human"
                    className="w-full bg-background text-[11px]"
                  >
                    <SelectValue placeholder="Human queue" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">Human queue: Any</SelectItem>
                    <SelectItem value="true">Needs human only</SelectItem>
                    <SelectItem value="false">Automated only</SelectItem>
                  </SelectContent>
                </Select>

                <Select
                  value={filters.opted_out}
                  onValueChange={(v) =>
                    setFilters((f) => ({ ...f, opted_out: v }))
                  }
                >
                  <SelectTrigger
                    size="sm"
                    aria-label="Filter by opt out"
                    className="w-full bg-background text-[11px]"
                  >
                    <SelectValue placeholder="Opt-out" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">Opt-out: Any</SelectItem>
                    <SelectItem value="true">Opted out (STOP)</SelectItem>
                    <SelectItem value="false">Active only</SelectItem>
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
                    className="col-span-2 w-full bg-background text-[11px]"
                  >
                    <SelectValue placeholder="Source" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">Source: Live + Eval</SelectItem>
                    <SelectItem value="live">Live Web Chat / Sync</SelectItem>
                    <SelectItem value="eval">Eval Harness</SelectItem>
                  </SelectContent>
                </Select>

                {hasActiveFilters && (
                  <Button
                    type="button"
                    size="xs"
                    variant="outline"
                    onClick={() => setFilters(DEFAULT_FILTERS)}
                    className="col-span-2 text-ops hover:bg-ops-soft"
                  >
                    Clear filters
                  </Button>
                )}
              </div>
            )}

            <div className="mt-2 flex items-center justify-between text-[11px] text-muted-foreground">
              <span>{conversations.length} conversations</span>
              <button
                type="button"
                onClick={loadMetricsAndList}
                className="inline-flex items-center gap-1 rounded px-1 py-0.5 text-ops hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <RefreshCw className="h-3 w-3" />
                Refresh
              </button>
            </div>
          </div>

          <ScrollArea className="min-h-0 flex-1">
            <div className="divide-y divide-border">
              {listLoading && conversations.length === 0 ? (
                <div className="flex h-48 items-center justify-center gap-2 text-xs text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Loading NDR queue…
                </div>
              ) : conversations.length === 0 ? (
                <div className="p-6 text-center">
                  <p className="text-xs font-medium text-foreground">
                    No NDR conversations match this view
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Seed a live sandbox tenant or sync open NDRs from the TMS to
                    begin rescuing shipments.
                  </p>
                  <div className="mt-4 flex flex-col gap-2">
                    <Button
                      type="button"
                      size="sm"
                      onClick={onSeedSandbox}
                      disabled={seeding}
                      className="bg-ops text-white hover:bg-ops-dark"
                    >
                      <DatabaseZap className="h-3.5 w-3.5" />
                      {seeding ? "Seeding sandbox…" : "Seed Sandbox Demo"}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={onSyncTms}
                      disabled={syncing}
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      {syncing ? "Syncing TMS…" : "Sync TMS"}
                    </Button>
                  </div>
                </div>
              ) : (
                conversations.map((c) => {
                  const selected = c.id === selectedId;
                  const stateMeta = getStateMeta(c.state);
                  return (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => setSelectedId(c.id)}
                      aria-current={selected ? "true" : undefined}
                      className={`w-full px-3.5 py-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring ${
                        selected
                          ? "bg-ops-soft/85 ring-1 ring-inset ring-ops/35"
                          : "hover:bg-background/80"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="flex items-center gap-1.5 font-mono text-xs font-semibold text-foreground">
                          {selected && (
                            <span
                              aria-hidden="true"
                              className="h-2 w-2 rounded-full bg-ops"
                            />
                          )}
                          {c.awb}
                        </span>
                        <Badge
                          variant="outline"
                          className={`h-5 px-2 text-[10px] font-medium ${stateMeta.toneClass}`}
                        >
                          {stateMeta.label}
                        </Badge>
                      </div>

                      <div className="mt-1 flex items-center justify-between gap-2 text-xs">
                        <span className="truncate font-medium text-foreground">
                          {c.brand_name}
                        </span>
                        <span className="font-mono text-[11px] text-foreground tabular-nums">
                          {formatInr(c.cod_amount)}
                        </span>
                      </div>

                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10px]">
                        <span className="rounded bg-background px-1.5 py-0.5 text-muted-foreground">
                          {formatReasonCode(c.reason_code)}
                        </span>
                        <span className="rounded border border-border bg-card px-1.5 py-0.5 text-foreground">
                          {formatLanguageLabel(c.language)}
                        </span>
                        {(c.attempt_no ?? c.shipment?.attempt_no ?? 1) >= 2 && (
                          <Badge
                            variant="outline"
                            className="h-4 border-amberwarn/35 bg-amberwarn-soft px-1.5 text-[10px] text-amberwarn"
                          >
                            Attempt #{c.attempt_no ?? c.shipment?.attempt_no}
                          </Badge>
                        )}
                        {c.cod_amount >= 1200 && (
                          <Badge
                            variant="outline"
                            className="h-4 border-ops/30 bg-ops-soft px-1.5 text-[10px] text-ops-dark"
                          >
                            High COD
                          </Badge>
                        )}
                        {c.cod_amount > 0 && c.cod_amount <= 250 && (
                          <Badge
                            variant="outline"
                            className="h-4 border-crimson/25 bg-crimson-soft px-1.5 text-[10px] text-crimson"
                          >
                            Low margin
                          </Badge>
                        )}
                        {c.human_takeover && (
                          <Badge className="h-4 bg-ops px-1.5 text-[10px] text-white">
                            Takeover
                          </Badge>
                        )}
                        {c.needs_human && !c.human_takeover && (
                          <Badge
                            variant="outline"
                            className="h-4 border-amberwarn/30 bg-amberwarn-soft px-1.5 text-[10px] text-amberwarn"
                          >
                            Needs human
                          </Badge>
                        )}
                        {c.voice_fallback_status &&
                          c.voice_fallback_status !== "NONE" && (
                            <span className="rounded bg-background px-1.5 py-0.5 font-mono text-foreground">
                              Voice: {c.voice_fallback_status}
                            </span>
                          )}
                      </div>

                      {c.last_message_preview && (
                        <p className="mt-1.5 line-clamp-1 text-[11px] text-muted-foreground">
                          {c.last_message_preview}
                        </p>
                      )}
                    </button>
                  );
                })
              )}
            </div>
          </ScrollArea>
        </section>

        {/* CENTER PANE: Active Conversation Thread & Human Takeover */}
        <section
          aria-label="Conversation thread"
          className="flex min-h-[500px] flex-col bg-background/40 lg:h-[calc(100vh-134px)]"
        >
          {!activeConv ? (
            <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
              <div className="max-w-sm">
                <h2 className="text-sm font-semibold text-foreground">
                  Select a shipment conversation
                </h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  Inspect multilingual chat messages, toggle human takeover,
                  send a single non-responder reminder, or verify TMS write-back
                  idempotency.
                </p>
              </div>
            </div>
          ) : (
            <>
              {/* Sticky conversation action bar */}
              <div className="border-b border-border bg-card px-4 py-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-semibold text-foreground">
                      {activeConv.awb}
                    </span>
                    <Badge
                      variant="outline"
                      className={`text-[11px] ${
                        getStateMeta(activeConv.state).toneClass
                      }`}
                    >
                      {getStateMeta(activeConv.state).label}
                    </Badge>
                    <Badge
                      variant="secondary"
                      className="border border-border bg-background text-[11px] font-normal text-foreground"
                    >
                      {formatLanguageLabel(activeConv.language)} ·{" "}
                      {activeConv.script ?? "latin"}
                    </Badge>
                    {activeConv.opted_out && (
                      <Badge
                        variant="outline"
                        className="border-crimson/30 bg-crimson-soft text-[11px] text-crimson"
                      >
                        <ShieldAlert className="h-3 w-3" />
                        STOP Opted Out
                      </Badge>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => setShowMasked((v) => !v)}
                      title="Toggle between masked log view and display view"
                    >
                      {showMasked ? "Showing PII-masked" : "Show PII-masked"}
                    </Button>

                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={handleRemind}
                      disabled={
                        reminding ||
                        activeConv.opted_out ||
                        activeConv.human_takeover ||
                        isTerminalState(activeConv.state)
                      }
                      title="Send at most 1 reminder; second trigger escalates to voice fallback"
                    >
                      <Bell className="h-3.5 w-3.5 text-amberwarn" />
                      {reminding
                        ? "Sending…"
                        : (activeConv.reminder_count ?? 0) === 0
                        ? "Send 1 Reminder"
                        : "Escalate reminder"}
                    </Button>

                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={handleVoiceFallback}
                      disabled={triggeringVoice || activeConv.opted_out}
                    >
                      <PhoneCall className="h-3.5 w-3.5 text-ops" />
                      {triggeringVoice ? "Calling…" : "Trigger Voice Fallback"}
                    </Button>

                    <Button
                      type="button"
                      size="sm"
                      onClick={handleTakeoverToggle}
                      disabled={togglingTakeover}
                      className={
                        activeConv.human_takeover
                          ? "bg-amberwarn text-white hover:bg-amberwarn/90"
                          : "bg-ops text-white hover:bg-ops-dark"
                      }
                    >
                      <UserCheck className="h-3.5 w-3.5" />
                      {activeConv.human_takeover
                        ? "Release takeover"
                        : "Human Takeover"}
                    </Button>
                  </div>
                </div>

                {actionAlert && (
                  <div
                    role="status"
                    aria-live="polite"
                    className={`mt-2.5 flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs ${
                      actionAlert.type === "ok"
                        ? "border-rescue/25 bg-rescue-soft text-rescue"
                        : "border-crimson/25 bg-crimson-soft text-crimson"
                    }`}
                  >
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span>{actionAlert.text}</span>
                  </div>
                )}
              </div>

              {/* Message Thread */}
              <ScrollArea className="min-h-0 flex-1">
                <div className="px-4 py-4 sm:px-6">
                  {detailLoading && !detail ? (
                    <div className="flex h-40 items-center justify-center gap-2 text-xs text-muted-foreground">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Loading thread…
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {detail?.messages.map((msg) => {
                        const isCustomer = msg.sender === "customer";
                        const isHumanOps = msg.sender === "human_ops";
                        const isSystem = msg.sender === "system";
                        const content = showMasked
                          ? msg.text_masked ?? getMessageText(msg)
                          : getMessageText(msg);

                        if (isSystem) {
                          return (
                            <div
                              key={msg.id}
                              className="flex justify-center py-1"
                            >
                              <Badge
                                variant="outline"
                                className="h-auto bg-card px-3 py-1 text-[11px] font-normal text-muted-foreground"
                              >
                                {content} · {formatTimestamp(msg.created_at)}
                              </Badge>
                            </div>
                          );
                        }

                        return (
                          <div
                            key={msg.id}
                            className={`flex flex-col ${
                              isCustomer ? "items-start" : "items-end"
                            }`}
                          >
                            <div className="mb-1 flex items-center gap-1.5 text-[10px] text-muted-foreground">
                              {isCustomer ? (
                                <span>Customer</span>
                              ) : isHumanOps ? (
                                <span className="inline-flex items-center gap-1 font-medium text-amberwarn">
                                  <UserCog className="h-3 w-3" />
                                  Human ops
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 font-medium text-ops">
                                  <Bot className="h-3 w-3" />
                                  AI agent
                                </span>
                              )}
                              {msg.language && (
                                <span className="rounded border border-border bg-card px-1.5 py-0.5">
                                  {msg.language}
                                  {msg.script ? `/${msg.script}` : ""}
                                </span>
                              )}
                              {msg.intent && (
                                <span className="rounded bg-ops-soft px-1.5 py-0.5 font-mono text-ops-dark">
                                  {msg.intent}
                                </span>
                              )}
                              <span className="font-mono">
                                {formatTimestamp(msg.created_at)}
                              </span>
                            </div>

                            <div
                              className={`max-w-[82%] rounded-xl border px-3.5 py-2.5 text-xs leading-relaxed whitespace-pre-wrap ${
                                isCustomer
                                  ? "border-border bg-card text-foreground"
                                  : isHumanOps
                                  ? "border-amberwarn/30 bg-amberwarn-soft text-foreground"
                                  : "border-ops/20 bg-ops text-white"
                              }`}
                            >
                              {content}
                            </div>
                          </div>
                        );
                      })}
                      <div ref={threadEndRef} />
                    </div>
                  )}
                </div>
              </ScrollArea>

              {/* Human Reply Composer */}
              <form
                onSubmit={handleSendHumanMessage}
                className="border-t border-border bg-card p-3"
              >
                {activeConv.opted_out ? (
                  <div className="rounded-md border border-crimson/25 bg-crimson-soft px-3 py-2 text-xs text-crimson">
                    Customer replied STOP and opted out. Automated and outbound
                    messaging is blocked.
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <Input
                      type="text"
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      aria-label="Human operator reply"
                      placeholder={
                        activeConv.human_takeover
                          ? "Reply as Human Ops agent…"
                          : "Send a direct Human Ops message (auto-pauses AI when takeover is enabled)…"
                      }
                      className="h-9 flex-1 bg-background text-xs"
                    />
                    <Button
                      type="submit"
                      size="sm"
                      disabled={sendingReply || !replyText.trim()}
                      className="h-9 bg-ops px-4 text-white hover:bg-ops-dark"
                    >
                      {sendingReply ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Send className="h-3.5 w-3.5" />
                      )}
                      Send reply
                    </Button>
                  </div>
                )}
              </form>
            </>
          )}
        </section>

        {/* RIGHT PANE: Per-Shipment Timeline, TMS Actions & Voice Panel */}
        <section
          aria-label="Shipment timeline and voice fallback"
          className="min-h-[380px] border-t border-border lg:h-[calc(100vh-134px)] lg:border-t-0"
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
            <div className="flex h-full items-center justify-center border-l border-border bg-card p-6 text-center text-xs text-muted-foreground">
              Select a conversation to inspect its chronological TMS timeline,
              idempotency ledger, and voice fallback calls.
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
