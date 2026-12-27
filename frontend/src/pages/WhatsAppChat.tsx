import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertCircle,
  ArrowUpRight,
  CheckCheck,
  ChevronDown,
  KeyRound,
  Loader2,
  MessageCircle,
  RefreshCw,
  SendHorizontal,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { GeminiKeyForm } from "../components/ApiKeyModal";
import {
  fetchChatSession,
  fetchOpsConversations,
  getMessageText,
  seedSandboxDemo,
  sendChatMessage,
  startChatSession,
} from "../api";
import type {
  ChatSessionResponse,
  ConversationSummary,
  ShipmentSummary,
} from "../types";
import {
  formatInr,
  formatLanguageLabel,
  formatReasonCode,
  formatTimestamp,
  getBrandAvatarColor,
  getBrandInitials,
  getStateMeta,
  isTerminalState,
} from "../utils";

interface WhatsAppChatProps {
  initialAwb?: string | null;
  sseTick: number;
  needsGeminiKey?: boolean;
  currentApiKey?: string;
  onSaveApiKey?: (key: string) => void;
  onClearApiKey?: () => void;
  onOpenApiKey?: () => void;
  onInspectInOps: (awb: string) => void;
}

const QUICK_REPLIES: { label: string; text: string }[] = [
  { label: "Tomorrow morning", text: "Please deliver tomorrow morning" },
  { label: "Kal sham", text: "Kal sham ko bhej dena bhaiya" },
  { label: "कल सुबह", text: "कृपया कल सुबह डिलीवरी कर दीजिए" },
  { label: "நாளை காலை", text: "நாளை காலை டெலிவரி செய்யுங்கள்" },
  { label: "Confirm", text: "Yes, please confirm" },
  { label: "Pay UPI", text: "Send online UPI payment link" },
  { label: "STOP", text: "STOP" },
];

function getOutcomeBanner(
  conv: ConversationSummary,
  shipment: ShipmentSummary
): {
  title: string;
  detail: string;
  tone: "rescue" | "amber" | "crimson" | "neutral";
  paymentLink?: string | null;
} | null {
  const status = shipment.status;
  const state = conv.state;
  const paymentMode = shipment.payment_mode;

  if (conv.opted_out || state === "CLOSED_OPT_OUT" || shipment.opted_out) {
    return {
      title: "Opted out",
      detail: "Automated outreach stopped after STOP reply.",
      tone: "crimson",
    };
  }
  if (
    paymentMode === "PREPAID_PENDING" ||
    state === "RESOLVED_PREPAID_SWITCH"
  ) {
    return {
      title: "Prepaid link sent",
      detail: "Switched COD order to online payment.",
      tone: "rescue",
      paymentLink: shipment.payment_link,
    };
  }
  if (
    status === "REATTEMPT_SCHEDULED" ||
    state === "RESOLVED_RESCHEDULED"
  ) {
    const slotText = shipment.next_attempt?.date
      ? `${shipment.next_attempt.date} (${shipment.next_attempt.slot ?? "slot"})`
      : "Confirmed slot written to TMS.";
    return {
      title: "Re-attempt scheduled",
      detail: slotText,
      tone: "rescue",
    };
  }
  if (state === "RESOLVED_ADDRESS_UPDATED") {
    return {
      title: "Address updated",
      detail: "Verified pincode saved to TMS.",
      tone: "rescue",
    };
  }
  if (status === "RTO_CONFIRMED" || state === "RESOLVED_RTO_CONFIRMED") {
    return {
      title: "RTO confirmed",
      detail: "Return to origin recorded.",
      tone: "neutral",
    };
  }
  if (state === "CLOSED_ABUSE" || state === "ESCALATED_HUMAN") {
    return {
      title: state === "CLOSED_ABUSE" ? "Closed" : "Escalated to Ops",
      detail: "Handed off to the Ops inbox.",
      tone: "amber",
    };
  }
  return null;
}

export function WhatsAppChat({
  initialAwb,
  sseTick,
  needsGeminiKey = false,
  currentApiKey = "",
  onSaveApiKey,
  onClearApiKey,
  onOpenApiKey,
  onInspectInOps,
}: WhatsAppChatProps) {
  const hasSessionKey = Boolean(currentApiKey);
  const [skipKeyPrompt, setSkipKeyPrompt] = useState(false);
  const [availableList, setAvailableList] = useState<ConversationSummary[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [awbInput, setAwbInput] = useState(initialAwb ?? "");
  const [tmsKeyInput, setTmsKeyInput] = useState("");
  const [showKeyField, setShowKeyField] = useState(false);
  const [session, setSession] = useState<ChatSessionResponse | null>(null);
  const [starting, setStarting] = useState(false);
  const [seeding, setSeeding] = useState(false);
  const [sending, setSending] = useState(false);
  const [composerText, setComposerText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [keyRejected, setKeyRejected] = useState(false);

  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const chatCardRef = useRef<HTMLElement | null>(null);

  const loadAvailableAwbs = useCallback(async () => {
    setLoadingList(true);
    setListError(null);
    try {
      const list = await fetchOpsConversations({ source: "all" });
      setAvailableList(list);
      return list;
    } catch (err) {
      setListError(
        err instanceof Error ? err.message : "Could not load synced shipments."
      );
      return [];
    } finally {
      setLoadingList(false);
    }
  }, []);

  const launchAwb = useCallback(async (awb: string, tmsKey?: string) => {
    if (!awb.trim()) return;
    setStarting(true);
    setError(null);
    try {
      const res = await startChatSession(awb.trim(), tmsKey);
      setSession(res);
      setAwbInput(res.shipment.awb || awb.trim());
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not start chat session."
      );
    } finally {
      setStarting(false);
    }
  }, []);

  const openExistingConversation = useCallback(
    async (convId: string, awb: string) => {
      setStarting(true);
      setError(null);
      try {
        const res = await fetchChatSession(convId);
        setSession(res);
        setAwbInput(res.shipment.awb || awb);
        if (typeof window !== "undefined" && window.innerWidth < 1024) {
          window.setTimeout(() => {
            chatCardRef.current?.scrollIntoView({
              behavior: window.matchMedia("(prefers-reduced-motion: reduce)")
                .matches
                ? "auto"
                : "smooth",
              block: "start",
            });
          }, 60);
        }
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Could not load conversation."
        );
      } finally {
        setStarting(false);
      }
    },
    []
  );

  useEffect(() => {
    let active = true;
    loadAvailableAwbs().then((list) => {
      if (!active) return;
      if (initialAwb) {
        launchAwb(initialAwb);
      } else if (list.length > 0) {
        setAwbInput((prev) => prev || list[0].awb);
      }
    });
    return () => {
      active = false;
    };
  }, [initialAwb, loadAvailableAwbs, launchAwb]);

  useEffect(() => {
    if (!session?.conversation.id || sseTick === 0) return;
    fetchChatSession(session.conversation.id)
      .then(setSession)
      .catch(() => {});
  }, [sseTick, session?.conversation.id]);

  useEffect(() => {
    if (!session) return;
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    chatEndRef.current?.scrollIntoView({
      behavior: prefersReduced ? "auto" : "smooth",
      block: "end",
    });
  }, [session?.messages.length, session?.conversation.id, sending]);

  const handleQuickStartSandbox = async () => {
    setSeeding(true);
    setError(null);
    setListError(null);
    try {
      await seedSandboxDemo("Dellivery Live Demo");
      const list = await loadAvailableAwbs();
      if (list.length > 0) {
        await launchAwb(list[0].awb);
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Sandbox seed failed. Check TMS connectivity."
      );
    } finally {
      setSeeding(false);
    }
  };

  useEffect(() => {
    setKeyRejected(false);
    if (hasSessionKey) setSkipKeyPrompt(false);
  }, [hasSessionKey]);

  const handleSend = async (textToSend: string) => {
    const trimmed = textToSend.trim();
    if (!session?.conversation.id || !trimmed || sending) return;
    setSending(true);
    setError(null);
    const wasComposer = textToSend === composerText;
    if (wasComposer) {
      setComposerText("");
    }
    try {
      const updated = await sendChatMessage(session.conversation.id, trimmed);
      setSession(updated);
      if (
        hasSessionKey &&
        (updated.model_used === "unavailable" ||
          updated.model_used === "best_effort_fallback")
      ) {
        setKeyRejected(true);
        setSkipKeyPrompt(false);
      } else if (updated.model_used?.startsWith("gemini")) {
        setKeyRejected(false);
      }
      loadAvailableAwbs();
    } catch (err) {
      if (wasComposer) {
        setComposerText(trimmed);
      }
      setError(
        err instanceof Error ? err.message : "Failed to send message."
      );
    } finally {
      setSending(false);
    }
  };

  const outcomeBanner = session
    ? getOutcomeBanner(session.conversation, session.shipment)
    : null;

  return (
    <div className="min-h-[calc(100vh-68px)] p-3 sm:p-4 lg:p-5">
      <div className="mx-auto grid max-w-[1680px] grid-cols-1 gap-4 lg:h-[calc(100vh-112px)] lg:grid-cols-[336px_minmax(0,1fr)]">
        {/* Floating Liquid Glass Shipment Rail */}
        <aside className="liquid-glass flex min-w-0 flex-col overflow-hidden rounded-2xl lg:h-full">
          <div className="shrink-0 space-y-3 border-b border-canopy/10 p-4">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h1 className="font-display text-[16px] font-bold text-canopy">
                  WhatsApp Simulator
                </h1>
                <p className="text-xs text-muted-foreground">
                  EN, Hinglish, हिंदी, or தமிழ்
                </p>
              </div>
              <button
                type="button"
                onClick={loadAvailableAwbs}
                title="Refresh shipments"
                aria-label="Refresh shipments"
                className="press-tactile rounded-lg p-1.5 text-muted-foreground hover:bg-white/70 hover:text-canopy focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
              >
                <RefreshCw
                  strokeWidth={1.75}
                  className={`h-4 w-4 ${loadingList ? "animate-spin" : ""}`}
                />
              </button>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                launchAwb(awbInput, tmsKeyInput);
              }}
              className="space-y-2"
            >
              <div className="flex gap-2">
                <Input
                  id="chat-awb-input"
                  type="text"
                  value={awbInput}
                  onChange={(e) => setAwbInput(e.target.value)}
                  aria-label="Shipment AWB"
                  placeholder="Enter AWB…"
                  className="num-id h-9 min-w-0 flex-1 rounded-xl bg-white/80 font-mono text-base placeholder:font-sans sm:text-[13px]"
                />
                <Button
                  type="submit"
                  size="sm"
                  disabled={starting || !awbInput.trim()}
                  className="h-9 shrink-0 whitespace-nowrap rounded-xl bg-wa-header font-semibold text-white hover:bg-wa-headerDark"
                >
                  {starting ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    "Open"
                  )}
                </Button>
              </div>

              <button
                type="button"
                onClick={() => setShowKeyField((v) => !v)}
                className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-canopy"
              >
                Custom TMS key
                <ChevronDown
                  className={`h-3 w-3 transition-transform ${
                    showKeyField ? "rotate-180" : ""
                  }`}
                  strokeWidth={2}
                />
              </button>

              <AnimatePresence initial={false}>
                {showKeyField && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: "auto", opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ type: "spring", bounce: 0, duration: 0.24 }}
                    className="overflow-hidden"
                  >
                    <Input
                      id="chat-tms-key"
                      type="password"
                      value={tmsKeyInput}
                      onChange={(e) => setTmsKeyInput(e.target.value)}
                      aria-label="Optional TMS API key"
                      placeholder="tms_… (optional)"
                      className="mt-1 h-8 rounded-lg bg-white/85 font-mono text-xs"
                    />
                  </motion.div>
                )}
              </AnimatePresence>
            </form>
          </div>

          {listError && availableList.length > 0 && (
            <div
              role="alert"
              className="flex items-center justify-between gap-2 border-b border-crimson-border bg-crimson-soft px-4 py-2 text-xs text-crimson"
            >
              <span className="truncate">{listError}</span>
              <button
                type="button"
                onClick={loadAvailableAwbs}
                className="font-semibold underline"
              >
                Retry
              </button>
            </div>
          )}

          <ScrollArea className="h-[220px] min-w-0 lg:h-auto lg:min-h-0 lg:flex-1">
            <div className="space-y-1 p-2">
              {loadingList && availableList.length === 0 ? (
                Array.from({ length: 5 }).map((_, idx) => (
                  <div key={idx} className="flex gap-3 p-2.5">
                    <div className="h-9 w-9 shrink-0 rounded-xl skeleton-shimmer" />
                    <div className="flex-1 space-y-2">
                      <div className="h-4 w-28 skeleton-shimmer" />
                      <div className="h-3 w-36 skeleton-shimmer" />
                    </div>
                  </div>
                ))
              ) : listError && availableList.length === 0 ? (
                <div role="alert" className="p-6 text-center">
                  <AlertCircle
                    strokeWidth={1.75}
                    className="mx-auto h-5 w-5 text-crimson"
                  />
                  <p className="mt-2 text-sm font-semibold text-canopy">
                    Could not load shipments
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {listError}
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={loadAvailableAwbs}
                    className="mt-3"
                  >
                    Retry
                  </Button>
                </div>
              ) : availableList.length === 0 ? (
                <div className="p-6 text-center">
                  <p className="text-sm font-semibold text-canopy">
                    No synced shipments
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Seed a demo order to test the simulator.
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    onClick={handleQuickStartSandbox}
                    disabled={seeding}
                    className="mt-4 bg-marigold-bright font-semibold text-canopy-ink hover:bg-[#f7bd5c]"
                  >
                    {seeding ? "Seeding…" : "Seed demo"}
                  </Button>
                </div>
              ) : (
                availableList.slice(0, 40).map((item) => {
                  const isActive = session?.conversation.id === item.id;
                  const meta = getStateMeta(item.state);
                  return (
                    <motion.button
                      key={item.id}
                      type="button"
                      whileTap={{ scale: 0.982 }}
                      aria-current={isActive ? "true" : undefined}
                      onClick={() => openExistingConversation(item.id, item.awb)}
                      className="relative flex w-full min-w-0 items-center gap-3 rounded-xl px-3 py-3 text-left transition-colors hover:bg-white/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-marigold"
                    >
                      {isActive && (
                        <motion.span
                          layoutId="chat-row-active"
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
                        className="relative z-10 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-[11px] font-bold text-white shadow-xs"
                        style={{
                          backgroundColor: getBrandAvatarColor(item.brand_name),
                        }}
                      >
                        {getBrandInitials(item.brand_name)}
                      </span>
                      <div className="relative z-10 min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-[13.5px] font-semibold text-canopy">
                            {item.brand_name}
                          </span>
                          <span className="font-display num-tab shrink-0 text-[13px] font-bold text-canopy">
                            {formatInr(item.cod_amount)}
                          </span>
                        </div>
                        <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
                          <span
                            aria-hidden="true"
                            className={`h-1.5 w-1.5 shrink-0 rounded-full ${meta.dotClass}`}
                          />
                          <span className={`font-semibold ${meta.textClass}`}>
                            {meta.label}
                          </span>
                          <span className="num-id font-mono text-[11px]">
                            {item.awb}
                          </span>
                          <span className="ml-auto shrink-0 text-[11px]">
                            {formatLanguageLabel(item.language)}
                          </span>
                        </div>
                      </div>
                    </motion.button>
                  );
                })
              )}
            </div>
          </ScrollArea>
        </aside>

        {/* Right Floating WhatsApp Desktop Card over Monsoon Canopy */}
        <section
          ref={chatCardRef}
          className="flex min-h-[540px] min-w-0 scroll-mt-20 flex-col items-center justify-center lg:h-full lg:min-h-0"
        >
          <div className="flex h-full w-full max-w-[820px] min-w-0 flex-col overflow-hidden rounded-3xl border border-white/80 bg-white/95 shadow-float">
            <header className="flex items-center justify-between gap-3 bg-wa-header px-5 py-3.5 text-white">
              {session ? (
                <>
                  <div className="flex min-w-0 items-center gap-3">
                    <span
                      aria-hidden="true"
                      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white/18 text-xs font-bold text-white"
                    >
                      {getBrandInitials(session.shipment.brand_name)}
                    </span>
                    <div className="min-w-0">
                      <div className="font-display truncate text-[15px] font-semibold leading-tight text-white">
                        {session.shipment.brand_name}
                      </div>
                      <div className="mt-0.5 flex items-center gap-2 text-xs text-white/85">
                        <span className="num-tab">
                          {formatInr(session.shipment.cod_amount)} COD
                        </span>
                        <span className="num-id font-mono text-[11px]">
                          {session.shipment.awb}
                        </span>
                      </div>
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => onInspectInOps(session.shipment.awb)}
                    className="press-tactile inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-xl bg-white/16 px-3 py-1.5 text-xs font-semibold text-white hover:bg-white/26 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold-bright"
                  >
                    Inbox
                    <ArrowUpRight className="h-3.5 w-3.5" strokeWidth={2} />
                  </button>
                </>
              ) : (
                <div className="flex items-center gap-3">
                  <MessageCircle
                    className="h-5 w-5 text-marigold-bright"
                    strokeWidth={1.75}
                  />
                  <span className="font-display text-[15px] font-semibold text-white">
                    Dellivery WhatsApp
                  </span>
                </div>
              )}
            </header>

            <AnimatePresence>
              {outcomeBanner && (
                <motion.div
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  role="status"
                  aria-live="polite"
                  className={`flex flex-wrap items-center justify-between gap-2 overflow-hidden border-b px-5 py-2 text-xs ${
                    outcomeBanner.tone === "rescue"
                      ? "border-rescue-border bg-rescue-soft text-rescue"
                      : outcomeBanner.tone === "crimson"
                      ? "border-crimson-border bg-crimson-soft text-crimson"
                      : outcomeBanner.tone === "amber"
                      ? "border-amberwarn-border bg-amberwarn-soft text-amberwarn"
                      : "border-border bg-secondary text-canopy"
                  }`}
                >
                  <div className="flex flex-wrap items-center gap-x-2">
                    <span className="font-semibold">{outcomeBanner.title}</span>
                    <span>{outcomeBanner.detail}</span>
                  </div>
                  {outcomeBanner.paymentLink && (
                    <a
                      href={outcomeBanner.paymentLink}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-semibold text-rescue underline underline-offset-2"
                    >
                      Pay online
                      <ArrowUpRight className="h-3 w-3" strokeWidth={2} />
                    </a>
                  )}
                </motion.div>
              )}
            </AnimatePresence>

            <ScrollArea className="wa-wallpaper min-h-[340px] flex-1">
              <div className={!session ? "flex min-h-[min(560px,calc(100vh-260px))] items-center justify-center p-6" : "px-5 py-5"}>
                {!session ? (
                  <AnimatePresence mode="wait">
                    {needsGeminiKey &&
                    (!hasSessionKey || keyRejected) &&
                    !skipKeyPrompt &&
                    onSaveApiKey ? (
                      <motion.div
                        key="chat-key-card"
                        initial={{ opacity: 0, y: 10, scale: 0.97 }}
                        animate={{ opacity: 1, y: 0, scale: 1 }}
                        exit={{ opacity: 0, y: -8, scale: 0.97 }}
                        transition={{
                          type: "spring",
                          stiffness: 420,
                          damping: 34,
                        }}
                        className="liquid-glass-strong w-full max-w-[440px] rounded-[24px] p-7 text-center"
                      >
                        <span
                          aria-hidden="true"
                          className="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl bg-canopy text-marigold-bright shadow-sm"
                        >
                          <KeyRound className="h-5 w-5" strokeWidth={1.75} />
                        </span>
                        <h2 className="font-display mt-4 text-[21px] font-bold leading-tight tracking-[-0.02em] text-canopy">
                          {keyRejected
                            ? "Update your Gemini key"
                            : "Connect your Gemini key"}
                        </h2>
                        <p className="mx-auto mt-1.5 max-w-[34ch] text-[13.5px] leading-[1.5] text-ink-secondary">
                          {keyRejected
                            ? "That key was rejected or unreachable. Paste a new key or continue in Tier-1 mode."
                            : "No server key is set. Paste one right here for live multi-turn replies—no .env edit needed."}
                        </p>
                        <div className="mt-5">
                          <GeminiKeyForm
                            currentKey={currentApiKey}
                            inputId="chat-inline-gemini-key"
                            secondaryLabel="Skip for now"
                            onSave={(key) => {
                              onSaveApiKey(key);
                              setSkipKeyPrompt(false);
                            }}
                            onClear={
                              onClearApiKey
                                ? () => {
                                    onClearApiKey();
                                    setSkipKeyPrompt(false);
                                  }
                                : undefined
                            }
                            onSecondary={() => setSkipKeyPrompt(true)}
                          />
                        </div>
                      </motion.div>
                    ) : (
                      <motion.div
                        key="chat-start-card"
                        initial={{ opacity: 0, y: 10, scale: 0.97 }}
                        animate={{ opacity: 1, y: 0, scale: 1 }}
                        exit={{ opacity: 0, y: -8, scale: 0.97 }}
                        transition={{
                          type: "spring",
                          stiffness: 420,
                          damping: 34,
                        }}
                        className="liquid-glass-strong w-full max-w-sm rounded-[24px] p-7 text-center"
                      >
                        <span
                          aria-hidden="true"
                          className="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl bg-canopy text-marigold-bright shadow-sm"
                        >
                          <MessageCircle
                            className="h-5 w-5"
                            strokeWidth={1.75}
                          />
                        </span>
                        <h2 className="font-display mt-4 text-[19px] font-bold tracking-[-0.02em] text-canopy">
                          Start a test conversation
                        </h2>
                        <p className="mt-1.5 text-[13.5px] leading-relaxed text-ink-secondary">
                          Select a shipment on the left or seed a demo order to
                          message the agent live.
                        </p>
                        <Button
                          type="button"
                          size="sm"
                          onClick={handleQuickStartSandbox}
                          disabled={seeding}
                          className="btn-sheen mt-5 h-10 rounded-xl bg-marigold-bright px-5 text-[13.5px] font-semibold text-canopy-ink hover:bg-[#f7bd5c]"
                        >
                          {seeding ? "Seeding…" : "Seed demo order"}
                        </Button>
                        {needsGeminiKey && !hasSessionKey && (
                          <div className="mt-4">
                            <button
                              type="button"
                              onClick={() => setSkipKeyPrompt(false)}
                              className="inline-flex items-center gap-1.5 text-[12px] font-medium text-ink-secondary hover:text-canopy hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
                            >
                              <KeyRound
                                className="h-3 w-3 text-marigold-dark"
                                strokeWidth={1.75}
                              />
                              Tier-1 mode · Add Gemini key
                            </button>
                          </div>
                        )}
                      </motion.div>
                    )}
                  </AnimatePresence>
                ) : (
                  <div className="space-y-3">
                    {needsGeminiKey &&
                      (!hasSessionKey || keyRejected) &&
                      onOpenApiKey && (
                        <div className="flex justify-center pb-1">
                          <button
                            type="button"
                            onClick={onOpenApiKey}
                            className={`press-tactile inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-[12px] font-medium shadow-sm backdrop-blur-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold ${
                              keyRejected
                                ? "border-crimson-border bg-white/95 text-crimson hover:bg-crimson-soft"
                                : "border-marigold-border/90 bg-white/95 text-canopy hover:bg-marigold-soft"
                            }`}
                          >
                            <KeyRound
                              aria-hidden="true"
                              className={`h-3.5 w-3.5 ${
                                keyRejected
                                  ? "text-crimson"
                                  : "text-marigold-dark"
                              }`}
                              strokeWidth={1.75}
                            />
                            <span>
                              {keyRejected
                                ? "Gemini key rejected"
                                : "Tier-1 mode"}
                            </span>
                            <span
                              aria-hidden="true"
                              className="h-3 w-px bg-canopy/15"
                            />
                            <span className="font-semibold text-marigold-dark">
                              {keyRejected ? "Update key" : "Add key"}
                            </span>
                          </button>
                        </div>
                      )}
                    <div className="flex justify-center pb-2">
                      <span className="rounded-full bg-white/90 px-3 py-1 text-xs font-medium text-ink-secondary shadow-xs">
                        {formatReasonCode(session.shipment.reason_code)}
                        {session.shipment.city
                          ? ` — ${session.shipment.city}`
                          : ""}
                      </span>
                    </div>

                    {session.messages.map((msg, idx) => {
                      const isCustomer = msg.sender === "customer";
                      const isSystem = msg.sender === "system";
                      const text = getMessageText(msg);

                      if (isSystem) {
                        return (
                          <motion.div
                            key={msg.id}
                            initial={{ opacity: 0, scale: 0.95 }}
                            animate={{ opacity: 1, scale: 1 }}
                            className="flex justify-center py-1"
                          >
                            <span className="max-w-[85%] rounded-xl border border-amberwarn-border bg-amberwarn-soft px-3 py-1.5 text-center text-xs text-amberwarn">
                              {text}
                            </span>
                          </motion.div>
                        );
                      }

                      return (
                        <motion.div
                          key={msg.id}
                          initial={{ opacity: 0, y: 10, scale: 0.97 }}
                          animate={{ opacity: 1, y: 0, scale: 1 }}
                          transition={{
                            type: "spring",
                            stiffness: 400,
                            damping: 32,
                            delay: Math.min(idx * 0.03, 0.12),
                          }}
                          className={`flex ${
                            isCustomer ? "justify-end" : "justify-start"
                          }`}
                        >
                          <div
                            className={`max-w-[min(82%,58ch)] rounded-2xl px-3.5 py-2 text-[14px] leading-[1.58] text-canopy-ink shadow-xs ${
                              isCustomer
                                ? "rounded-tr-sm bg-wa-out"
                                : "rounded-tl-sm bg-white"
                            }`}
                          >
                            {msg.sender === "human_ops" && (
                              <div className="mb-0.5 text-[11px] font-semibold text-canopy">
                                Ops specialist
                              </div>
                            )}
                            <div className="whitespace-pre-wrap break-words">
                              {text}
                            </div>
                            <div className="mt-1 flex items-center justify-end gap-1 text-[11px] leading-none text-wa-meta">
                              <span className="num-tab">
                                {formatTimestamp(msg.created_at)}
                              </span>
                              {isCustomer && (
                                <CheckCheck
                                  strokeWidth={1.75}
                                  className="h-3.5 w-3.5 text-[#34b7f1]"
                                  aria-hidden="true"
                                />
                              )}
                            </div>
                          </div>
                        </motion.div>
                      );
                    })}

                    {sending && (
                      <motion.div
                        initial={{ opacity: 0, y: 6 }}
                        animate={{ opacity: 1, y: 0 }}
                        className="flex justify-start"
                        role="status"
                        aria-label="Assistant is replying"
                      >
                        <div className="flex items-center gap-1.5 rounded-2xl rounded-tl-sm bg-white px-3.5 py-3 shadow-xs">
                          <span className="typing-dot" />
                          <span className="typing-dot" />
                          <span className="typing-dot" />
                        </div>
                      </motion.div>
                    )}

                    <div ref={chatEndRef} />
                  </div>
                )}
              </div>
            </ScrollArea>

            {error && (
              <div
                role="alert"
                className="flex items-center justify-between gap-2 border-t border-crimson-border bg-crimson-soft px-4 py-2 text-xs text-crimson"
              >
                <span className="min-w-0 truncate">{error}</span>
                <button
                  type="button"
                  onClick={() => setError(null)}
                  aria-label="Dismiss error"
                  className="rounded p-1 hover:bg-crimson/10"
                >
                  <X className="h-3.5 w-3.5" strokeWidth={2} />
                </button>
              </div>
            )}

            <div className="border-t border-canopy/10 bg-wa-composer px-4 py-3">
              {session &&
                !session.conversation.opted_out &&
                !isTerminalState(session.conversation.state) &&
                session.conversation.state !== "ESCALATED_HUMAN" && (
                  <div className="no-scrollbar mb-2.5 flex gap-1.5 overflow-x-auto pb-0.5">
                    {QUICK_REPLIES.map((chip) => (
                      <button
                        key={chip.label}
                        type="button"
                        disabled={sending}
                        onClick={() => handleSend(chip.text)}
                        className={`press-tactile shrink-0 whitespace-nowrap rounded-full border px-3 py-1 text-xs font-medium disabled:opacity-50 ${
                          chip.text === "STOP"
                            ? "border-crimson-border bg-crimson-soft text-crimson hover:bg-crimson/15"
                            : "border-canopy/12 bg-white text-canopy hover:bg-canopy-soft"
                        }`}
                      >
                        {chip.label}
                      </button>
                    ))}
                  </div>
                )}

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSend(composerText);
                }}
                className="flex items-center gap-2"
              >
                <input
                  type="text"
                  value={composerText}
                  onChange={(e) => setComposerText(e.target.value)}
                  disabled={
                    !session || sending || session.conversation.opted_out
                  }
                  aria-label="WhatsApp message input"
                  placeholder={
                    !session
                      ? "Open a shipment first…"
                      : session.conversation.opted_out
                      ? "Opted out — messaging closed"
                      : "Type a message…"
                  }
                  className="h-10 min-w-0 flex-1 rounded-full border border-canopy/12 bg-white px-4 text-base text-canopy placeholder:text-muted-foreground focus:border-wa-header focus:outline-none focus:ring-2 focus:ring-wa-header/20 disabled:opacity-60 sm:text-[14px]"
                />
                <Button
                  type="submit"
                  size="icon"
                  disabled={
                    !session ||
                    sending ||
                    !composerText.trim() ||
                    session.conversation.opted_out
                  }
                  aria-label="Send message"
                  className="btn-sheen h-10 w-10 shrink-0 rounded-full bg-marigold-bright text-canopy-ink shadow-xs hover:bg-[#f7bd5c] disabled:bg-canopy/10 disabled:text-muted-foreground"
                >
                  {sending ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <SendHorizontal className="h-4 w-4" strokeWidth={1.9} />
                  )}
                </Button>
              </form>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
