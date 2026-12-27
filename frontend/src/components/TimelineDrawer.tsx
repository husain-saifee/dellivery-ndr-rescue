import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ArrowUpRight, ChevronRight, Phone, Volume2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import type { ConversationDetail } from "../types";
import {
  formatDateTime,
  formatEventLabel,
  formatInr,
  formatLanguageLabel,
  formatReasonCode,
  getBrandAvatarColor,
  getBrandInitials,
  getRescueStep,
} from "../utils";

interface TimelineDrawerProps {
  detail: ConversationDetail;
  onTriggerVoice?: () => void;
  onVoiceDtmf?: (callId: string | number, digit: "1" | "2" | "3") => void;
  triggeringVoice?: boolean;
  submittingDtmf?: boolean;
  onOpenInChat?: (awb: string) => void;
}

type DrawerTab = "activity" | "tms" | "voice";

function speakIvrScript(text: string, lang: string): void {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = lang === "hi" ? "hi-IN" : lang === "ta" ? "ta-IN" : "en-IN";
    utter.rate = 0.95;
    window.speechSynthesis.speak(utter);
  } catch {
    // Ignore browser TTS unavailability
  }
}

export function TimelineDrawer({
  detail,
  onTriggerVoice,
  onVoiceDtmf,
  triggeringVoice = false,
  submittingDtmf = false,
  onOpenInChat,
}: TimelineDrawerProps) {
  const [tab, setTab] = useState<DrawerTab>("activity");
  const { shipment, conversation, timeline_events, tms_actions, voice_calls } =
    detail;

  const sortedEvents = [...timeline_events].sort((a, b) =>
    (a.created_at || "").localeCompare(b.created_at || "")
  );

  const locationText = [shipment.city, shipment.original_pincode]
    .filter(Boolean)
    .join(" · ");

  const rescue = getRescueStep(conversation.state);
  const dotColor = (active: boolean) => {
    if (!active) return "bg-white/25";
    if (rescue.tone === "rescue") return "bg-rescue-dot";
    if (rescue.tone === "amber") return "bg-marigold-bright";
    if (rescue.tone === "crimson") return "bg-crimson-dot";
    return "bg-white";
  };

  const tabs: { id: DrawerTab; label: string; count: number }[] = [
    { id: "activity", label: "Activity", count: sortedEvents.length },
    { id: "tms", label: "TMS", count: tms_actions.length },
    { id: "voice", label: "Voice", count: voice_calls.length },
  ];

  return (
    <aside className="liquid-glass flex h-full min-w-0 flex-col overflow-hidden rounded-2xl">
      {/* Velvety Canopy Shipment Header + Delivery Rescue Route Stepper */}
      <div className="bg-canopy px-4 py-4 text-white">
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2.5">
            <span
              aria-hidden="true"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-[11px] font-bold text-white ring-1 ring-white/25"
              style={{
                backgroundColor: getBrandAvatarColor(shipment.brand_name),
              }}
            >
              {getBrandInitials(shipment.brand_name)}
            </span>
            <div className="min-w-0">
              <h3 className="font-display truncate text-[15px] font-semibold text-white">
                {shipment.brand_name}
              </h3>
              <div className="num-id font-mono text-[11px] text-white/75">
                {shipment.awb}
              </div>
            </div>
          </div>
          {onOpenInChat && (
            <button
              type="button"
              onClick={() => onOpenInChat(shipment.awb)}
              className="press-tactile inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-lg bg-white/12 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-white/22 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold-bright"
            >
              Chat
              <ArrowUpRight className="h-3 w-3" strokeWidth={2} />
            </button>
          )}
        </div>

        <div className="mt-4">
          <div className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-marigold-bright ring-2 ring-white/25" />
            <span className="h-0.5 flex-1 rounded-full bg-white/40" />
            <span
              className={`h-2.5 w-2.5 shrink-0 rounded-full ring-2 ring-white/25 ${dotColor(
                rescue.step >= 2
              )}`}
            />
            <div className="h-0.5 flex-1 overflow-hidden rounded-full bg-white/20">
              <motion.div
                initial={{ scaleX: 0 }}
                animate={{ scaleX: rescue.step >= 3 ? 1 : 0 }}
                transition={{ type: "spring", stiffness: 280, damping: 30 }}
                style={{ transformOrigin: "left" }}
                className="h-full w-full bg-marigold-bright"
              />
            </div>
            <span
              className={`h-2.5 w-2.5 shrink-0 rounded-full ${
                rescue.step >= 3
                  ? `${dotColor(true)} ring-2 ring-white/25`
                  : "bg-white/25"
              }`}
            />
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[11px] text-white/75">
            <span>NDR</span>
            <span>Outreach</span>
            <span className={rescue.step >= 3 ? "font-semibold text-white" : ""}>
              {rescue.finalLabel}
            </span>
          </div>
        </div>
      </div>

      {/* Key facts below subtle perforated tear line */}
      <dl className="waybill-perf grid grid-cols-2 gap-x-4 gap-y-2.5 border-b border-canopy/10 px-4 py-3.5 text-xs">
        <div>
          <dt className="text-muted-foreground">COD value</dt>
          <dd className="font-display num-tab mt-0.5 text-[14px] font-bold text-canopy">
            {formatInr(shipment.cod_amount)}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Attempt</dt>
          <dd className="font-display num-tab mt-0.5 text-[14px] font-bold text-canopy">
            #{shipment.attempt_no ?? 1}
          </dd>
        </div>
        <div className="col-span-2">
          <dt className="text-muted-foreground">Reason</dt>
          <dd className="mt-0.5 font-medium text-canopy">
            {formatReasonCode(shipment.reason_code)}
          </dd>
        </div>
        <div className="col-span-2">
          <dt className="text-muted-foreground">Destination</dt>
          <dd className="mt-0.5 text-canopy">{locationText || "—"}</dd>
        </div>
        {shipment.next_attempt?.date && (
          <div className="col-span-2 rounded-xl border border-rescue-border bg-rescue-soft/90 px-3 py-2 text-xs text-rescue">
            <span className="font-semibold">Scheduled</span>{" "}
            <span className="num-tab">
              {shipment.next_attempt.date} ({shipment.next_attempt.slot})
            </span>
          </div>
        )}
        {shipment.payment_link && (
          <div className="col-span-2">
            <a
              href={shipment.payment_link}
              target="_blank"
              rel="noreferrer"
              className="block truncate rounded-xl bg-canopy-soft px-3 py-2 text-xs font-semibold text-canopy hover:underline"
            >
              Open prepaid link
            </a>
          </div>
        )}
      </dl>

      {/* Spring-sliding tab underline */}
      <div
        role="tablist"
        aria-label="Shipment logs"
        className="relative grid grid-cols-3 border-b border-canopy/10 px-2"
      >
        {tabs.map((t) => {
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(t.id)}
              className={`relative flex items-center justify-center gap-1.5 whitespace-nowrap py-2.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-marigold ${
                active ? "text-canopy" : "text-muted-foreground hover:text-canopy"
              }`}
            >
              <span>{t.label}</span>
              <span className="num-tab text-[11px] font-medium opacity-75">
                {t.count}
              </span>
              {active && (
                <motion.span
                  layoutId="drawer-tab-underline"
                  transition={{ type: "spring", stiffness: 460, damping: 34 }}
                  className="absolute inset-x-3 bottom-0 h-[2px] rounded-full bg-canopy"
                />
              )}
            </button>
          );
        })}
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="p-4">
          <AnimatePresence mode="wait">
            {tab === "activity" && (
              <motion.div
                key="activity"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
              >
                {sortedEvents.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground">
                    No activity recorded yet.
                  </p>
                ) : (
                  <ol className="relative space-y-4 border-l-2 border-canopy/12 pl-4">
                    {sortedEvents.map((ev) => {
                      const isReconciled = ev.event_type.includes("RECONCILED");
                      const isOptOut = ev.event_type.includes("OPT_OUT");
                      const isVoice = ev.event_type.includes("VOICE");
                      const hasPayload =
                        ev.metadata_masked &&
                        Object.keys(ev.metadata_masked).length > 0;
                      return (
                        <li key={ev.id} className="relative min-w-0">
                          <span
                            aria-hidden="true"
                            className={`absolute -left-[22px] top-1.5 h-2.5 w-2.5 rounded-full ring-4 ring-white/80 ${
                              isReconciled
                                ? "bg-rescue-dot"
                                : isOptOut
                                ? "bg-crimson-dot"
                                : isVoice
                                ? "bg-marigold-bright"
                                : "bg-canopy"
                            }`}
                          />
                          <div className="text-[13px] font-semibold text-canopy">
                            {formatEventLabel(ev.event_type)}
                          </div>
                          <div className="num-tab mt-0.5 text-xs text-muted-foreground">
                            {formatDateTime(ev.created_at)}
                          </div>
                          {hasPayload && (
                            <details className="group mt-1.5">
                              <summary className="inline-flex cursor-pointer list-none items-center gap-1 select-none text-xs font-medium text-ink-secondary hover:text-canopy [&::-webkit-details-marker]:hidden">
                                <ChevronRight
                                  className="h-3.5 w-3.5 transition-transform duration-150 group-open:rotate-90"
                                  strokeWidth={1.75}
                                />
                                View payload
                              </summary>
                              <pre className="mt-2 overflow-x-auto rounded-lg bg-white/80 p-2.5 font-mono text-[11px] leading-relaxed text-ink-secondary">
                                {JSON.stringify(ev.metadata_masked, null, 2)}
                              </pre>
                            </details>
                          )}
                        </li>
                      );
                    })}
                  </ol>
                )}
              </motion.div>
            )}

            {tab === "tms" && (
              <motion.div
                key="tms"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                className="space-y-3"
              >
                {tms_actions.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground">
                    No TMS updates executed yet.
                  </p>
                ) : (
                  tms_actions.map((act) => {
                    const ok =
                      act.status === "CONFIRMED" || act.status === "RECONCILED";
                    const failed = act.status === "FAILED";
                    return (
                      <div
                        key={act.id}
                        className="space-y-2 rounded-xl bg-white/75 p-3.5 shadow-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-[13px] font-semibold text-canopy">
                            {formatEventLabel(act.action_type)}
                          </span>
                          <span
                            className={`inline-flex shrink-0 items-center gap-1.5 text-xs font-semibold ${
                              ok
                                ? "text-rescue"
                                : failed
                                ? "text-crimson"
                                : "text-marigold-dark"
                            }`}
                          >
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${
                                ok
                                  ? "bg-rescue-dot"
                                  : failed
                                  ? "bg-crimson-dot"
                                  : "bg-marigold-bright"
                              }`}
                            />
                            {act.status.toLowerCase()}
                          </span>
                        </div>

                        <div className="space-y-1 text-xs text-muted-foreground">
                          <div className="flex justify-between gap-2">
                            <span>Key</span>
                            <span className="num-id truncate font-mono text-[11px] text-canopy">
                              {act.idempotency_key}
                            </span>
                          </div>
                          <div className="flex justify-between gap-2">
                            <span>Attempts</span>
                            <span className="num-tab text-canopy">
                              {act.attempts}
                              {act.latency_ms != null
                                ? ` · ${act.latency_ms}ms`
                                : ""}
                            </span>
                          </div>
                        </div>

                        {act.reconciled_from_get && (
                          <div className="rounded-lg bg-rescue-soft px-2.5 py-1.5 text-xs font-semibold text-rescue">
                            Duplicate POST prevented via GET check
                          </div>
                        )}
                        {act.last_error && (
                          <div className="rounded-lg bg-crimson-soft px-2.5 py-1.5 text-xs text-crimson">
                            {act.last_error}
                          </div>
                        )}
                        {act.payload && Object.keys(act.payload).length > 0 && (
                          <details className="group">
                            <summary className="inline-flex cursor-pointer list-none items-center gap-1 select-none text-xs font-medium text-ink-secondary hover:text-canopy [&::-webkit-details-marker]:hidden">
                              <ChevronRight
                                className="h-3.5 w-3.5 transition-transform duration-150 group-open:rotate-90"
                                strokeWidth={1.75}
                              />
                              View payload
                            </summary>
                            <pre className="mt-2 overflow-x-auto rounded-lg bg-secondary/70 p-2.5 font-mono text-[11px] leading-relaxed text-ink-secondary">
                              {JSON.stringify(act.payload, null, 2)}
                            </pre>
                          </details>
                        )}
                      </div>
                    );
                  })
                )}
              </motion.div>
            )}

            {tab === "voice" && (
              <motion.div
                key="voice"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                className="space-y-4"
              >
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-[13px] font-semibold text-canopy">
                      IVR fallback
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {conversation.voice_fallback_status &&
                      conversation.voice_fallback_status !== "NONE"
                        ? conversation.voice_fallback_status
                        : "Not triggered"}
                    </div>
                  </div>
                  {onTriggerVoice && (
                        <Button
                          type="button"
                          size="sm"
                          onClick={onTriggerVoice}
                          disabled={triggeringVoice || conversation.opted_out}
                          className="btn-sheen whitespace-nowrap bg-marigold-bright font-semibold text-canopy-ink hover:bg-[#f7bd5c]"
                        >
                      <Phone className="h-3.5 w-3.5" strokeWidth={1.85} />
                      {triggeringVoice ? "Calling…" : "Call now"}
                    </Button>
                  )}
                </div>

                {voice_calls.length === 0 ? (
                  <p className="text-[13px] leading-relaxed text-muted-foreground">
                    No calls placed yet. Unanswered reminders automatically
                    queue an outbound IVR call.
                  </p>
                ) : (
                  voice_calls.map((vc) => (
                    <div
                      key={vc.id}
                      className="space-y-3 rounded-xl bg-white/75 p-3.5 shadow-xs"
                    >
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-semibold text-canopy">
                          {formatLanguageLabel(vc.language)}
                        </span>
                        <span className="font-semibold text-rescue">
                          {vc.status}
                        </span>
                      </div>
                      <p className="text-[13px] leading-[1.55] text-canopy">
                        {vc.script_text_masked}
                      </p>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Button
                          type="button"
                          size="xs"
                          variant="outline"
                          className="whitespace-nowrap"
                          onClick={() =>
                            speakIvrScript(vc.script_text_masked, vc.language)
                          }
                        >
                          <Volume2 className="h-3 w-3" strokeWidth={1.75} />
                          Play audio
                        </Button>
                        {onVoiceDtmf &&
                          !conversation.opted_out &&
                          !vc.dtmf_digit && (
                            <>
                              <Button
                                type="button"
                                size="xs"
                                variant="outline"
                                disabled={submittingDtmf}
                                onClick={() => onVoiceDtmf(vc.id, "1")}
                              >
                                1 Retry
                              </Button>
                              <Button
                                type="button"
                                size="xs"
                                variant="outline"
                                disabled={submittingDtmf}
                                onClick={() => onVoiceDtmf(vc.id, "2")}
                              >
                                2 Callback
                              </Button>
                              <Button
                                type="button"
                                size="xs"
                                variant="outline"
                                disabled={submittingDtmf}
                                onClick={() => onVoiceDtmf(vc.id, "3")}
                              >
                                3 RTO
                              </Button>
                            </>
                          )}
                        {vc.dtmf_outcome && (
                          <span className="rounded-md bg-rescue-soft px-2 py-0.5 text-xs font-semibold text-rescue">
                            Key {vc.dtmf_digit}: {vc.dtmf_outcome}
                          </span>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </ScrollArea>
    </aside>
  );
}
