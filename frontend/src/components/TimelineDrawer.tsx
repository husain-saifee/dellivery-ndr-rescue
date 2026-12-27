import {
  Activity,
  CheckCircle2,
  Clock,
  ExternalLink,
  PhoneCall,
  RefreshCw,
  ShieldCheck,
  Volume2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { ConversationDetail } from "../types";
import {
  formatDateTime,
  formatInr,
  formatLanguageLabel,
  formatReasonCode,
} from "../utils";

interface TimelineDrawerProps {
  detail: ConversationDetail;
  onTriggerVoice?: () => void;
  onVoiceDtmf?: (callId: string | number, digit: "1" | "2" | "3") => void;
  triggeringVoice?: boolean;
  submittingDtmf?: boolean;
  onOpenInChat?: (awb: string) => void;
}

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
  const { shipment, conversation, timeline_events, tms_actions, voice_calls } =
    detail;

  const sortedEvents = [...timeline_events].sort((a, b) =>
    (a.created_at || "").localeCompare(b.created_at || "")
  );

  return (
    <aside className="flex h-full flex-col border-l border-border bg-card">
      {/* Shipment metadata snapshot (PII-free) */}
      <div className="border-b border-border bg-background/50 px-4 py-3.5">
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="font-mono text-xs font-semibold text-foreground">
              {shipment.awb}
            </div>
            <div className="mt-0.5 text-xs text-muted-foreground">
              {shipment.brand_name} · {formatInr(shipment.cod_amount)}{" "}
              {shipment.payment_mode ?? "COD"}
            </div>
          </div>
          {onOpenInChat && (
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={() => onOpenInChat(shipment.awb)}
              className="border-ops/25 text-ops hover:bg-ops-soft"
            >
              <ExternalLink className="h-3 w-3" />
              Open chat
            </Button>
          )}
        </div>

        <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
          <div>
            <dt className="text-muted-foreground">Reason</dt>
            <dd className="font-medium text-foreground">
              {formatReasonCode(shipment.reason_code)}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">TMS status</dt>
            <dd className="font-mono font-medium text-foreground">
              {shipment.status}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Location</dt>
            <dd className="text-foreground">
              {[shipment.city, shipment.original_pincode]
                .filter(Boolean)
                .join(" · ") || "—"}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Attempt</dt>
            <dd className="font-mono text-foreground">
              #{shipment.attempt_no ?? 1}
            </dd>
          </div>
          {shipment.next_attempt?.date && (
            <div className="col-span-2 rounded border border-rescue/25 bg-rescue-soft px-2 py-1 text-rescue">
              Next attempt:{" "}
              <span className="font-mono font-medium">
                {shipment.next_attempt.date}
              </span>{" "}
              ({shipment.next_attempt.slot})
            </div>
          )}
          {shipment.payment_link && (
            <div className="col-span-2 truncate rounded border border-ops/20 bg-ops-soft px-2 py-1 text-ops-dark">
              Payment link:{" "}
              <a
                href={shipment.payment_link}
                target="_blank"
                rel="noreferrer"
                className="underline"
              >
                {shipment.payment_link}
              </a>
            </div>
          )}
        </dl>
      </div>

      {/* Tabs */}
      <Tabs defaultValue="timeline" className="flex min-h-0 flex-1 flex-col gap-0">
        <TabsList
          variant="line"
          className="grid h-auto w-full grid-cols-3 rounded-none border-b border-border bg-card px-1 py-0"
        >
          <TabsTrigger value="timeline" className="min-w-0 justify-center gap-1 px-2 py-2.5 text-[11px]">
            <Clock className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">Timeline</span>
            <Badge
              variant="secondary"
              className="h-4 shrink-0 px-1 font-mono text-[10px]"
            >
              {sortedEvents.length}
            </Badge>
          </TabsTrigger>

          <TabsTrigger value="tms" className="min-w-0 justify-center gap-1 px-2 py-2.5 text-[11px]">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">TMS</span>
            <Badge
              variant="secondary"
              className="h-4 shrink-0 px-1 font-mono text-[10px]"
            >
              {tms_actions.length}
            </Badge>
          </TabsTrigger>

          <TabsTrigger value="voice" className="min-w-0 justify-center gap-1 px-2 py-2.5 text-[11px]">
            <PhoneCall className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">Voice</span>
            <Badge
              variant="secondary"
              className="h-4 shrink-0 px-1 font-mono text-[10px]"
            >
              {voice_calls.length}
            </Badge>
          </TabsTrigger>
        </TabsList>

        <ScrollArea className="min-h-0 flex-1">
          <div className="p-4">
            <TabsContent value="timeline" className="mt-0">
              {sortedEvents.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  No timeline events recorded.
                </p>
              ) : (
                <ol className="relative space-y-3 border-l border-border pl-4">
                  {sortedEvents.map((ev) => {
                    const isReconciled = ev.event_type.includes("RECONCILED");
                    const isOptOut = ev.event_type.includes("OPT_OUT");
                    const isVoice = ev.event_type.includes("VOICE");
                    return (
                      <li key={ev.id} className="relative">
                        <span
                          className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full border-2 border-card ${
                            isReconciled
                              ? "bg-rescue"
                              : isOptOut
                              ? "bg-crimson"
                              : isVoice
                              ? "bg-amberwarn"
                              : "bg-ops"
                          }`}
                        />
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-[11px] font-semibold text-foreground">
                            {ev.event_type}
                          </span>
                          <Badge
                            variant="secondary"
                            className="h-4 px-1.5 text-[10px] font-normal"
                          >
                            {ev.actor}
                          </Badge>
                        </div>
                        <div className="mt-0.5 font-mono text-[10px] text-muted-foreground">
                          {formatDateTime(ev.created_at)}
                        </div>
                        {ev.metadata_masked &&
                          Object.keys(ev.metadata_masked).length > 0 && (
                            <pre className="mt-1.5 overflow-x-auto rounded border border-border bg-background/70 p-2 font-mono text-[10px] leading-relaxed text-foreground">
                              {JSON.stringify(ev.metadata_masked, null, 2)}
                            </pre>
                          )}
                      </li>
                    );
                  })}
                </ol>
              )}
            </TabsContent>

            <TabsContent value="tms" className="mt-0 space-y-3">
              {tms_actions.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  No TMS write-back actions executed yet for this shipment.
                </p>
              ) : (
                tms_actions.map((act) => {
                  const ok =
                    act.status === "CONFIRMED" || act.status === "RECONCILED";
                  const failed = act.status === "FAILED";
                  return (
                    <Card
                      key={act.id}
                      className="gap-2 bg-background/40 p-3 shadow-none"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs font-semibold text-foreground">
                          {act.action_type}
                        </span>
                        <Badge
                          variant="outline"
                          className={`font-mono text-[10px] ${
                            ok
                              ? "border-rescue/30 bg-rescue-soft text-rescue"
                              : failed
                              ? "border-crimson/30 bg-crimson-soft text-crimson"
                              : "border-amberwarn/30 bg-amberwarn-soft text-amberwarn"
                          }`}
                        >
                          {ok ? (
                            <CheckCircle2 className="h-3 w-3" />
                          ) : (
                            <Activity className="h-3 w-3" />
                          )}
                          {act.status}
                        </Badge>
                      </div>

                      <div className="space-y-1 text-[11px]">
                        <div className="flex justify-between gap-2">
                          <span className="text-muted-foreground">
                            Idempotency key
                          </span>
                          <span className="truncate font-mono text-foreground">
                            {act.idempotency_key}
                          </span>
                        </div>
                        <div className="flex justify-between gap-2">
                          <span className="text-muted-foreground">Attempts</span>
                          <span className="font-mono text-foreground">
                            {act.attempts}
                            {act.http_status ? ` · HTTP ${act.http_status}` : ""}
                            {act.latency_ms != null ? ` · ${act.latency_ms}ms` : ""}
                          </span>
                        </div>
                        {act.reconciled_from_get && (
                          <div className="rounded bg-rescue-soft px-2 py-0.5 text-[10px] font-medium text-rescue">
                            Delta-reconciled via GET (0 duplicate POSTs)
                          </div>
                        )}
                        {act.last_error && (
                          <div className="rounded bg-crimson-soft px-2 py-1 text-[10px] text-crimson">
                            {act.last_error}
                          </div>
                        )}
                        {act.payload && Object.keys(act.payload).length > 0 && (
                          <pre className="mt-1 overflow-x-auto rounded border border-border bg-card p-2 font-mono text-[10px] text-foreground">
                            {JSON.stringify(act.payload, null, 2)}
                          </pre>
                        )}
                      </div>
                    </Card>
                  );
                })
              )}
            </TabsContent>

            <TabsContent value="voice" className="mt-0 space-y-3">
              <div className="flex items-center justify-between rounded-lg border border-border bg-background/50 px-3 py-2.5">
                <div>
                  <div className="text-xs font-medium text-foreground">
                    Voice fallback status
                  </div>
                  <div className="font-mono text-[11px] text-muted-foreground">
                    {conversation.voice_fallback_status || "NONE"}
                  </div>
                </div>
                {onTriggerVoice && (
                  <Button
                    type="button"
                    size="sm"
                    onClick={onTriggerVoice}
                    disabled={triggeringVoice || conversation.opted_out}
                    className="bg-ops text-white hover:bg-ops-dark"
                  >
                    {triggeringVoice ? (
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <PhoneCall className="h-3.5 w-3.5" />
                    )}
                    Trigger voice call
                  </Button>
                )}
              </div>

              {voice_calls.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  No outbound voice fallback calls triggered yet. Calls trigger
                  automatically after an unanswered reminder or manually from
                  Ops.
                </p>
              ) : (
                voice_calls.map((vc) => (
                  <Card key={vc.id} className="gap-2 p-3 shadow-none">
                    <div className="flex items-center justify-between gap-2">
                      <Badge
                        variant="secondary"
                        className="bg-ops-soft text-[11px] text-ops-dark"
                      >
                        {formatLanguageLabel(vc.language)}
                      </Badge>
                      <span className="font-mono text-[11px] font-semibold text-rescue">
                        {vc.status}
                      </span>
                    </div>
                    <div className="font-mono text-[10px] text-muted-foreground">
                      {vc.provider ?? "simulator"} ·{" "}
                      {formatDateTime(vc.created_at)}
                    </div>
                    <p className="rounded border border-border bg-background/50 p-2.5 text-xs leading-relaxed text-foreground">
                      {vc.script_text_masked}
                    </p>
                    <div className="flex flex-wrap items-center gap-1.5 pt-1">
                      <Button
                        type="button"
                        size="xs"
                        variant="outline"
                        onClick={() => speakIvrScript(vc.script_text_masked, vc.language)}
                      >
                        <Volume2 className="h-3 w-3" />
                        Play TTS
                      </Button>
                      {onVoiceDtmf && !conversation.opted_out && !vc.dtmf_digit && (
                        <>
                          <Button
                            type="button"
                            size="xs"
                            variant="outline"
                            disabled={submittingDtmf}
                            onClick={() => onVoiceDtmf(vc.id, "1")}
                          >
                            Press 1 · Re-attempt
                          </Button>
                          <Button
                            type="button"
                            size="xs"
                            variant="outline"
                            disabled={submittingDtmf}
                            onClick={() => onVoiceDtmf(vc.id, "2")}
                          >
                            Press 2 · Callback
                          </Button>
                          <Button
                            type="button"
                            size="xs"
                            variant="outline"
                            disabled={submittingDtmf}
                            onClick={() => onVoiceDtmf(vc.id, "3")}
                          >
                            Press 3 · RTO
                          </Button>
                        </>
                      )}
                      {vc.dtmf_outcome && (
                        <Badge
                          variant="outline"
                          className="border-rescue/30 bg-rescue-soft font-mono text-[10px] text-rescue"
                        >
                          DTMF {vc.dtmf_digit}: {vc.dtmf_outcome}
                        </Badge>
                      )}
                    </div>
                  </Card>
                ))
              )}
            </TabsContent>
          </div>
        </ScrollArea>
      </Tabs>
    </aside>
  );
}
