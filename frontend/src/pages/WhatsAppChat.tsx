import { useCallback, useEffect, useRef, useState } from "react";
import {
  CheckCheck,
  DatabaseZap,
  ExternalLink,
  Loader2,
  MessageCircle,
  Play,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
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
  getStateMeta,
  isTerminalState,
} from "../utils";

interface WhatsAppChatProps {
  initialAwb?: string | null;
  sseTick: number;
  onInspectInOps: (awb: string) => void;
}

const QUICK_REPLIES: { label: string; text: string; tag: string }[] = [
  { label: "Tomorrow morning", text: "Please deliver tomorrow morning", tag: "EN" },
  {
    label: "Kal sham (Hinglish)",
    text: "Kal sham ko bhej dena bhaiya",
    tag: "Hinglish",
  },
  {
    label: "कल सुबह (हिंदी)",
    text: "कृपया कल सुबह डिलीवरी कर दीजिए",
    tag: "हिंदी",
  },
  {
    label: "நாளை காலை (தமிழ்)",
    text: "நாளை காலை டெலிவரி செய்யுங்கள்",
    tag: "தமிழ்",
  },
  { label: "Yes, confirm", text: "Yes, please confirm", tag: "Confirm" },
  { label: "Pay online / UPI", text: "Send online UPI payment link", tag: "Prepaid" },
  { label: "STOP", text: "STOP", tag: "Opt-out" },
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
      title: "OPTED_OUT",
      detail: "Customer opted out via STOP. Automated outreach halted.",
      tone: "crimson",
    };
  }
  if (
    paymentMode === "PREPAID_PENDING" ||
    state === "RESOLVED_PREPAID_SWITCH"
  ) {
    return {
      title: "PREPAID_PENDING",
      detail: "Switched COD order to prepaid payment link.",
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
      : "Confirmed slot written to TMS";
    return {
      title: "REATTEMPT_SCHEDULED",
      detail: slotText,
      tone: "rescue",
    };
  }
  if (state === "RESOLVED_ADDRESS_UPDATED") {
    return {
      title: "ADDRESS_UPDATED",
      detail: "Verified pincode & updated delivery address in TMS.",
      tone: "rescue",
    };
  }
  if (status === "RTO_CONFIRMED" || state === "RESOLVED_RTO_CONFIRMED") {
    return {
      title: "RTO_CONFIRMED",
      detail: "Return to origin confirmed in TMS.",
      tone: "neutral",
    };
  }
  if (state === "CLOSED_ABUSE" || state === "ESCALATED_HUMAN") {
    return {
      title: state,
      detail: "Conversation escalated to Gurugram Ops desk.",
      tone: "amber",
    };
  }
  return null;
}

export function WhatsAppChat({
  initialAwb,
  sseTick,
  onInspectInOps,
}: WhatsAppChatProps) {
  const [availableList, setAvailableList] = useState<ConversationSummary[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [awbInput, setAwbInput] = useState(initialAwb ?? "");
  const [tmsKeyInput, setTmsKeyInput] = useState("");
  const [session, setSession] = useState<ChatSessionResponse | null>(null);
  const [starting, setStarting] = useState(false);
  const [seeding, setSeeding] = useState(false);
  const [sending, setSending] = useState(false);
  const [composerText, setComposerText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const loadAvailableAwbs = useCallback(async () => {
    setLoadingList(true);
    try {
      const list = await fetchOpsConversations({ source: "all" });
      setAvailableList(list);
      return list;
    } catch {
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

  const openExistingConversation = useCallback(async (convId: string, awb: string) => {
    setStarting(true);
    setError(null);
    try {
      const res = await fetchChatSession(convId);
      setSession(res);
      setAwbInput(res.shipment.awb || awb);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not load conversation."
      );
    } finally {
      setStarting(false);
    }
  }, []);

  useEffect(() => {
    loadAvailableAwbs().then((list) => {
      if (initialAwb) {
        launchAwb(initialAwb);
      } else if (list.length > 0 && !session) {
        setAwbInput(list[0].awb);
      }
    });
  }, [initialAwb]);

  // Refresh active chat session when SSE broadcasts updates (e.g., human_ops reply)
  useEffect(() => {
    if (!session?.conversation.id || sseTick === 0) return;
    fetchChatSession(session.conversation.id)
      .then(setSession)
      .catch(() => {
        // ignore transient refresh failure
      });
  }, [sseTick]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [session?.messages.length]);

  const handleQuickStartSandbox = async () => {
    setSeeding(true);
    setError(null);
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

  const handleSend = async (textToSend: string) => {
    const trimmed = textToSend.trim();
    if (!session?.conversation.id || !trimmed || sending) return;
    setSending(true);
    setError(null);
    if (textToSend === composerText) {
      setComposerText("");
    }
    try {
      const updated = await sendChatMessage(session.conversation.id, trimmed);
      setSession(updated);
      loadAvailableAwbs();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to deliver chat message."
      );
    } finally {
      setSending(false);
    }
  };

  const outcomeBanner = session
    ? getOutcomeBanner(session.conversation, session.shipment)
    : null;

  return (
    <div className="min-h-[calc(100vh-57px)] bg-[#0B141A] text-white">
      <div className="mx-auto grid max-w-[1440px] grid-cols-1 lg:grid-cols-[360px_1fr]">
        {/* Left Session Launcher Rail */}
        <aside className="flex flex-col border-b border-white/10 bg-wa-canvas p-4 lg:h-[calc(100vh-57px)] lg:border-r lg:border-b-0">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-sm font-semibold text-white">
                WhatsApp chat simulator
              </h1>
              <p className="text-xs text-slate-300">
                Test customer replies in EN, Hinglish, हिंदी, or தமிழ்.
              </p>
            </div>
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              onClick={loadAvailableAwbs}
              title="Refresh synced AWBs"
              aria-label="Refresh synced AWBs"
              className="border border-white/10 bg-white/5 text-slate-200 hover:bg-white/10 hover:text-white"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loadingList ? "animate-spin" : ""}`}
              />
            </Button>
          </div>

          <Card className="mt-4 gap-0 border-white/10 bg-wa-panel p-3 text-white shadow-none ring-0">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                launchAwb(awbInput, tmsKeyInput);
              }}
              className="space-y-2.5"
            >
              <div>
                <Label
                  htmlFor="chat-awb-input"
                  className="text-[11px] font-medium text-slate-200"
                >
                  Shipment AWB
                </Label>
                <Input
                  id="chat-awb-input"
                  type="text"
                  value={awbInput}
                  onChange={(e) => setAwbInput(e.target.value)}
                  placeholder="e.g. DLV100001"
                  className="mt-1 h-8 border-white/15 bg-wa-canvas font-mono text-xs text-white placeholder:text-slate-400 focus-visible:border-emerald-400 focus-visible:ring-emerald-400/30"
                />
              </div>

              <div>
                <Label
                  htmlFor="chat-tms-key"
                  className="text-[11px] font-medium text-slate-200"
                >
                  TMS API key (optional if synced)
                </Label>
                <Input
                  id="chat-tms-key"
                  type="password"
                  value={tmsKeyInput}
                  onChange={(e) => setTmsKeyInput(e.target.value)}
                  placeholder="tms_..."
                  className="mt-1 h-8 border-white/15 bg-wa-canvas font-mono text-xs text-white placeholder:text-slate-400 focus-visible:border-emerald-400 focus-visible:ring-emerald-400/30"
                />
              </div>

              <Button
                type="submit"
                size="sm"
                disabled={starting || !awbInput.trim()}
                className="w-full bg-wa-teal text-white hover:bg-emerald-600"
              >
                {starting ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )}
                {starting ? "Starting chat…" : "Start or resume session"}
              </Button>
            </form>
          </Card>

          <div className="mt-4 flex items-center justify-between">
            <span className="text-xs font-medium text-slate-200">
              Synced NDR shipments
            </span>
            <button
              type="button"
              onClick={handleQuickStartSandbox}
              disabled={seeding}
              className="inline-flex items-center gap-1 rounded px-1 py-0.5 text-[11px] font-medium text-emerald-300 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 disabled:opacity-50"
            >
              <DatabaseZap className="h-3 w-3" />
              {seeding ? "Seeding…" : "Quick Start Sandbox NDR"}
            </button>
          </div>

          <ScrollArea className="mt-2 min-h-0 flex-1 pr-1">
            <div className="space-y-1.5">
              {availableList.length === 0 && !loadingList ? (
                <div className="rounded-lg border border-dashed border-white/15 bg-white/5 p-4 text-center">
                  <p className="text-xs text-slate-200">
                    No synced AWBs available yet.
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    onClick={handleQuickStartSandbox}
                    disabled={seeding}
                    className="mt-3 bg-wa-teal text-white hover:bg-emerald-600"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    {seeding ? "Seeding sandbox…" : "Quick Start Sandbox NDR"}
                  </Button>
                </div>
              ) : (
                availableList.slice(0, 40).map((item) => {
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => openExistingConversation(item.id, item.awb)}
                      className={`w-full rounded-lg border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                        session?.conversation.id === item.id
                          ? "border-emerald-500/50 bg-[#2A3942]"
                          : "border-white/5 bg-wa-panel/60 hover:bg-wa-panel"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs font-semibold text-white">
                          {item.awb}
                        </span>
                        <span className="font-mono text-[11px] text-emerald-300">
                          {formatInr(item.cod_amount)}
                        </span>
                      </div>
                      <div className="mt-0.5 flex items-center justify-between gap-2 text-[11px] text-slate-300">
                        <span className="truncate">{item.brand_name}</span>
                        <span>{formatLanguageLabel(item.language)}</span>
                      </div>
                      <div className="mt-1 flex items-center justify-between text-[10px] text-slate-300">
                        <span>{formatReasonCode(item.reason_code)}</span>
                        <span className="font-mono text-slate-200">
                          {item.state}
                        </span>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </ScrollArea>
        </aside>

        {/* Right WhatsApp Mobile-Style Conversation Workspace */}
        <section className="flex flex-col bg-[#0B141A] p-3 sm:p-6 lg:h-[calc(100vh-57px)]">
          <div className="mx-auto flex h-full w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-white/10 shadow-2xl">
            {/* WhatsApp Header */}
            <header className="flex flex-wrap items-center justify-between gap-2 bg-wa-header px-4 py-3 text-white">
              {session ? (
                <>
                  <div className="flex items-center gap-3">
                    <div className="flex h-9 w-9 items-center justify-center rounded-full bg-white/15 text-sm font-semibold">
                      {session.shipment.brand_name.slice(0, 2).toUpperCase()}
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold">
                          {session.shipment.brand_name} Delivery Desk
                        </span>
                        <Badge className="bg-black/25 px-1.5 py-0.5 font-mono text-[10px] text-white">
                          {session.shipment.awb}
                        </Badge>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-emerald-100">
                        <span className="font-mono">
                          {formatInr(session.shipment.cod_amount)} COD
                        </span>
                        <span>·</span>
                        <span>
                          {formatLanguageLabel(session.conversation.language)}
                        </span>
                        <span>·</span>
                        <span>
                          {getStateMeta(session.conversation.state).label}
                        </span>
                      </div>
                    </div>
                  </div>

                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => onInspectInOps(session.shipment.awb)}
                    className="bg-white/15 text-white hover:bg-white/25 hover:text-white"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Inspect in Ops Console
                  </Button>
                </>
              ) : (
                <div className="flex items-center gap-2.5">
                  <MessageCircle className="h-5 w-5 text-emerald-200" />
                  <div>
                    <div className="text-sm font-semibold">
                      Dellivery WhatsApp NDR Assistant
                    </div>
                    <div className="text-[11px] text-emerald-100">
                      Select an AWB on the left or click Quick Start Sandbox NDR
                    </div>
                  </div>
                </div>
              )}
            </header>

            {/* Live Shipment Outcome Banner */}
            {outcomeBanner && (
              <div
                role="status"
                aria-live="polite"
                className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2 text-xs ${
                  outcomeBanner.tone === "rescue"
                    ? "border-rescue/30 bg-rescue-soft text-rescue"
                    : outcomeBanner.tone === "crimson"
                    ? "border-crimson/30 bg-crimson-soft text-crimson"
                    : outcomeBanner.tone === "amber"
                    ? "border-amberwarn/30 bg-amberwarn-soft text-amberwarn"
                    : "border-border bg-secondary text-foreground"
                }`}
              >
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 shrink-0" />
                  <span className="font-mono font-semibold">
                    {outcomeBanner.title}
                  </span>
                  <span>— {outcomeBanner.detail}</span>
                </div>
                {outcomeBanner.paymentLink && (
                  <Button
                    asChild
                    size="xs"
                    className="bg-rescue text-white hover:bg-rescue/90"
                  >
                    <a
                      href={outcomeBanner.paymentLink}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Pay online
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  </Button>
                )}
              </div>
            )}

            {/* Chat Wallpaper & Bubbles */}
            <ScrollArea className="wa-wallpaper min-h-[340px] flex-1">
              <div className="px-4 py-4">
                {!session ? (
                  <div className="flex min-h-[300px] flex-col items-center justify-center text-center">
                    <Card className="max-w-sm gap-2 bg-card/95 p-5 text-foreground shadow-sm">
                      <div className="text-sm font-semibold">
                        Ready to test live NDR rescue
                      </div>
                      <p className="text-xs text-muted-foreground">
                        Pick a synced shipment from the left rail or seed the
                        sandbox to open a WhatsApp conversation with an actual
                        TMS order.
                      </p>
                      <Button
                        type="button"
                        size="sm"
                        onClick={handleQuickStartSandbox}
                        disabled={seeding}
                        className="mt-2 bg-wa-header text-white hover:bg-wa-headerDark"
                      >
                        <DatabaseZap className="h-3.5 w-3.5" />
                        {seeding
                          ? "Seeding sandbox…"
                          : "Quick Start Sandbox NDR"}
                      </Button>
                    </Card>
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    <div className="flex justify-center pb-2">
                      <Badge
                        variant="secondary"
                        className="h-auto bg-card/95 px-3 py-1 text-[11px] font-normal text-foreground shadow-xs"
                      >
                        {formatReasonCode(session.shipment.reason_code)} ·{" "}
                        {session.shipment.city ?? "India"}{" "}
                        {session.shipment.original_pincode ?? ""}
                      </Badge>
                    </div>

                    {session.messages.map((msg) => {
                      const isCustomer = msg.sender === "customer";
                      const isSystem = msg.sender === "system";
                      const text = getMessageText(msg);

                      if (isSystem) {
                        return (
                          <div key={msg.id} className="flex justify-center py-1">
                            <Badge
                              variant="outline"
                              className="h-auto border-amberwarn/30 bg-amberwarn-soft px-3 py-1 text-[11px] font-normal text-amberwarn shadow-xs"
                            >
                              {text}
                            </Badge>
                          </div>
                        );
                      }

                      return (
                        <div
                          key={msg.id}
                          className={`flex ${
                            isCustomer ? "justify-end" : "justify-start"
                          }`}
                        >
                          <div
                            className={`relative max-w-[82%] rounded-xl px-3.5 py-2 text-[13px] leading-relaxed text-[#111B21] shadow-xs ${
                              isCustomer
                                ? "rounded-tr-none bg-wa-out"
                                : "rounded-tl-none bg-white"
                            }`}
                          >
                            {msg.sender === "human_ops" && (
                              <div className="mb-0.5 text-[10px] font-semibold text-ops">
                                Ops Specialist
                              </div>
                            )}
                            <div className="whitespace-pre-wrap break-words">
                              {text}
                            </div>
                            <div className="mt-1 flex items-center justify-end gap-1 text-[10px] text-[#54656F]">
                              <span>{formatTimestamp(msg.created_at)}</span>
                              {isCustomer && (
                                <CheckCheck className="h-3.5 w-3.5 text-[#027EB5]" />
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                    <div ref={chatEndRef} />
                  </div>
                )}
              </div>
            </ScrollArea>

            {error && (
              <div
                role="alert"
                className="border-t border-crimson/20 bg-crimson-soft px-4 py-2 text-xs text-crimson"
              >
                {error}
              </div>
            )}

            {/* Quick-Reply Chips & Composer */}
            <div className="border-t border-black/10 bg-[#F0F2F5] px-3 py-2.5 text-foreground">
              {session &&
                !session.conversation.opted_out &&
                !isTerminalState(session.conversation.state) &&
                session.conversation.state !== "ESCALATED_HUMAN" && (
                <div className="mb-2 flex flex-wrap gap-1.5">
                  {QUICK_REPLIES.map((chip) => (
                    <button
                      key={chip.label}
                      type="button"
                      disabled={sending}
                      onClick={() => handleSend(chip.text)}
                      className={`min-h-[28px] rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:opacity-50 ${
                        chip.text === "STOP"
                          ? "border-crimson/35 bg-crimson-soft text-crimson hover:bg-crimson/15"
                          : "border-black/15 bg-white text-[#111B21] hover:bg-emerald-50"
                      }`}
                    >
                      <span className="mr-1 text-[10px] text-muted-foreground">
                        {chip.tag}:
                      </span>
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
                <Input
                  type="text"
                  value={composerText}
                  onChange={(e) => setComposerText(e.target.value)}
                  disabled={
                    !session || sending || session.conversation.opted_out
                  }
                  aria-label="WhatsApp message input"
                  placeholder={
                    !session
                      ? "Start a shipment session on the left to reply…"
                      : session.conversation.opted_out
                      ? "Opted out via STOP — messaging closed"
                      : "Type a customer message in English, Hinglish, हिंदी, or தமிழ்…"
                  }
                  className="h-9 flex-1 rounded-full border-black/15 bg-white px-4 text-xs text-[#111B21] placeholder:text-slate-500 focus-visible:border-wa-teal focus-visible:ring-wa-teal/30"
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
                  className="h-9 w-9 rounded-full bg-wa-teal text-white hover:bg-wa-header"
                >
                  {sending ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Send className="h-4 w-4" />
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
