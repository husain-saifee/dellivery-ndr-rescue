import type {
  BrandConfig,
  ChatMessage,
  ChatSessionResponse,
  ConversationDetail,
  ConversationFilters,
  ConversationSummary,
  HealthInfo,
  OpsMetrics,
  ShipmentSummary,
  TimelineEvent,
  TmsAction,
  VoiceCallRecord,
} from "./types";

const GEMINI_KEY_STORAGE = "ndr_gemini_session_key";

export function getSessionGeminiKey(): string {
  try {
    return window.sessionStorage.getItem(GEMINI_KEY_STORAGE)?.trim() ?? "";
  } catch {
    return "";
  }
}

export function setSessionGeminiKey(key: string): void {
  try {
    const clean = key.trim();
    if (clean) {
      window.sessionStorage.setItem(GEMINI_KEY_STORAGE, clean);
    } else {
      window.sessionStorage.removeItem(GEMINI_KEY_STORAGE);
    }
  } catch {
    // Ignore storage restriction errors in private browsing sandboxes.
  }
}

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const { headers: initHeaders, ...rest } = init ?? {};
  const res = await fetch(url, {
    ...rest,
    headers: {
      "Content-Type": "application/json",
      ...(initHeaders as Record<string, string> | undefined),
    },
  });

  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { detail: text };
    }
  }

  if (!res.ok) {
    const errObj = parsed as Record<string, unknown> | null;
    const detail =
      (typeof errObj?.detail === "string" && errObj.detail) ||
      (typeof errObj?.message === "string" && errObj.message) ||
      `Request failed with status ${res.status}`;
    throw new ApiError(res.status, detail);
  }

  return parsed as T;
}

function asRecord(val: unknown): Record<string, unknown> {
  return val && typeof val === "object" && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : {};
}

function str(val: unknown, fallback = ""): string {
  return typeof val === "string" ? val : val == null ? fallback : String(val);
}

function num(val: unknown, fallback = 0): number {
  const n = Number(val);
  return Number.isFinite(n) ? n : fallback;
}

function bool(val: unknown, fallback = false): boolean {
  return typeof val === "boolean" ? val : fallback;
}

export function normalizeShipment(raw: unknown, convRaw?: unknown): ShipmentSummary {
  const s = asRecord(raw);
  const c = asRecord(convRaw);
  const snap = asRecord(s.tms_snapshot);
  const nextAttemptRaw = s.next_attempt ?? snap.next_attempt;
  const nextAttempt =
    nextAttemptRaw && typeof nextAttemptRaw === "object"
      ? (nextAttemptRaw as { date?: string; slot?: string })
      : null;

  return {
    awb: str(s.awb || c.awb),
    ndr_id: (s.ndr_id as string | null) ?? null,
    brand_id: str(s.brand_id || c.brand_id),
    brand_name: str(s.brand_name || s.brand || c.brand_name || c.brand, "Unknown Brand"),
    reason_code: str(s.reason_code || c.reason_code, "CUSTOMER_NOT_REACHABLE"),
    courier_remark: (s.courier_remark as string | null) ?? null,
    attempt_no: s.attempt_no != null ? num(s.attempt_no, 1) : undefined,
    cod_amount: num(s.cod_amount ?? c.cod_amount ?? snap.cod_amount, 0),
    payment_mode: str(s.payment_mode ?? snap.payment_mode, "COD"),
    payment_link:
      (typeof s.payment_link === "string" && s.payment_link) ||
      (typeof snap.payment_link === "string" && snap.payment_link) ||
      null,
    city: (s.city as string | null) ?? (c.city as string | null) ?? null,
    original_pincode:
      (s.original_pincode as string | null) ??
      (c.original_pincode as string | null) ??
      null,
    preferred_language: (s.preferred_language as string | null) ?? null,
    status: str(s.status ?? snap.status ?? c.shipment_status, "NDR"),
    opted_out: bool(s.opted_out ?? c.opted_out, false),
    next_attempt: nextAttempt,
    tms_snapshot: Object.keys(snap).length > 0 ? snap : null,
  };
}

export function normalizeConversationSummary(raw: unknown): ConversationSummary {
  const r = asRecord(raw);
  const s = asRecord(r.shipment);
  const lastMsg = asRecord(r.last_message);
  const shipment = normalizeShipment(s, r);

  return {
    id: str(r.id || r.conversation_id),
    awb: str(r.awb || shipment.awb),
    source: str(r.source, "live"),
    state: str(r.state, "COLLECTING"),
    language: str(r.language, "en"),
    script: str(r.script, "latin"),
    outcome: (r.outcome as string | null) ?? null,
    pending_action: (r.pending_action as Record<string, unknown> | null) ?? null,
    human_takeover: bool(r.human_takeover, false),
    needs_human: bool(r.needs_human, false),
    opted_out: bool(r.opted_out, false),
    off_topic_count: num(r.off_topic_count, 0),
    reminder_count: num(r.reminder_count, 0),
    voice_fallback_status: str(r.voice_fallback_status, "NONE"),
    token_cost_inr: num(r.token_cost_inr, 0),
    created_at: (r.created_at as string | null) ?? null,
    last_message_at: (r.last_message_at as string | null) ?? null,
    resolved_at: (r.resolved_at as string | null) ?? null,
    brand_name: shipment.brand_name,
    brand_id: shipment.brand_id,
    reason_code: shipment.reason_code,
    attempt_no: shipment.attempt_no ?? (r.attempt_no != null ? num(r.attempt_no, 1) : 1),
    cod_amount: shipment.cod_amount,
    city: shipment.city,
    original_pincode: shipment.original_pincode,
    shipment_status: shipment.status,
    last_message_preview:
      (typeof r.last_message_preview === "string" && r.last_message_preview) ||
      (typeof r.last_message === "string" && r.last_message) ||
      (typeof lastMsg.text_display === "string" && lastMsg.text_display) ||
      (typeof lastMsg.text_masked === "string" && lastMsg.text_masked) ||
      null,
    shipment,
  };
}

export function normalizeMessage(raw: unknown): ChatMessage {
  const m = asRecord(raw);
  return {
    id: (m.id as string | number) ?? `${m.created_at ?? ""}-${Math.random()}`,
    conversation_id: m.conversation_id ? str(m.conversation_id) : undefined,
    sender: str(m.sender, "agent"),
    text_masked: typeof m.text_masked === "string" ? m.text_masked : undefined,
    text_display: typeof m.text_display === "string" ? m.text_display : undefined,
    text: typeof m.text === "string" ? m.text : undefined,
    intent: (m.intent as string | null) ?? null,
    language: (m.language as string | null) ?? null,
    script: (m.script as string | null) ?? null,
    created_at: (m.created_at as string | null) ?? null,
  };
}

export function getMessageText(m: ChatMessage): string {
  return m.text_display ?? m.text ?? m.text_masked ?? "";
}

export async function fetchHealth(): Promise<HealthInfo> {
  return requestJson<HealthInfo>("/api/health");
}

export async function fetchOpsMetrics(source?: string): Promise<OpsMetrics> {
  const qs =
    source && source !== "all" ? `?source=${encodeURIComponent(source)}` : "";
  const r = await requestJson<Record<string, unknown>>(`/api/ops/metrics${qs}`);
  return {
    contacted: num(r.contacted, 0),
    resolved: num(r.resolved, 0),
    rescued_count: num(r.rescued_count, 0),
    rescued_pct: num(r.rescued_pct, 0),
    rto_count: num(r.rto_count, 0),
    opted_out_count: num(r.opted_out_count, 0),
    needs_human_count: num(r.needs_human_count, 0),
    median_ttr_seconds: num(r.median_ttr_seconds, 0),
    avg_cost_per_rescue_inr: num(r.avg_cost_per_rescue_inr, 0),
    total_cost_inr: num(r.total_cost_inr, 0),
    rto_freight_saved_low_inr: num(r.rto_freight_saved_low_inr, 0),
    rto_freight_saved_high_inr: num(r.rto_freight_saved_high_inr, 0),
    cod_at_risk_inr: num(r.cod_at_risk_inr, 0),
    cod_rescued_inr: num(r.cod_rescued_inr, 0),
    duplicate_writes_prevented: num(r.duplicate_writes_prevented, 0),
    by_reason:
      r.by_reason && typeof r.by_reason === "object" && !Array.isArray(r.by_reason)
        ? (r.by_reason as OpsMetrics["by_reason"])
        : undefined,
  };
}

export async function fetchOpsConversations(
  filters?: Partial<ConversationFilters>
): Promise<ConversationSummary[]> {
  const params = new URLSearchParams();
  if (filters) {
    (Object.entries(filters) as [string, string][]).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "" && v !== "all") {
        params.set(k, v);
      }
    });
  }
  const qs = params.toString();
  const data = await requestJson<unknown>(
    `/api/ops/conversations${qs ? `?${qs}` : ""}`
  );
  const rawList = Array.isArray(data)
    ? data
    : ((asRecord(data).items ??
        asRecord(data).conversations ??
        asRecord(data).data ??
        []) as unknown[]);
  return rawList.map(normalizeConversationSummary);
}

export async function fetchOpsConversationDetail(
  id: string
): Promise<ConversationDetail> {
  const raw = await requestJson<Record<string, unknown>>(
    `/api/ops/conversations/${encodeURIComponent(id)}`
  );
  const convSource = raw.conversation ?? raw;
  const conversation = normalizeConversationSummary(convSource);
  const shipment = normalizeShipment(raw.shipment ?? conversation.shipment, convSource);
  const messages = Array.isArray(raw.messages)
    ? raw.messages.map(normalizeMessage)
    : [];
  const timeline_events = Array.isArray(raw.timeline_events)
    ? (raw.timeline_events as TimelineEvent[])
    : [];
  const tms_actions = Array.isArray(raw.tms_actions)
    ? (raw.tms_actions as TmsAction[])
    : [];
  const voice_calls = Array.isArray(raw.voice_calls)
    ? (raw.voice_calls as VoiceCallRecord[])
    : [];

  return {
    conversation,
    shipment,
    messages,
    timeline_events,
    tms_actions,
    voice_calls,
  };
}

export async function toggleTakeover(
  id: string,
  takeover: boolean
): Promise<Record<string, unknown>> {
  return requestJson(`/api/ops/conversations/${encodeURIComponent(id)}/takeover`, {
    method: "POST",
    body: JSON.stringify({ takeover }),
  });
}

export async function sendHumanOpsMessage(
  id: string,
  text: string
): Promise<Record<string, unknown>> {
  return requestJson(`/api/ops/conversations/${encodeURIComponent(id)}/messages`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export async function sendOneReminder(
  id: string
): Promise<Record<string, unknown>> {
  return requestJson(`/api/ops/conversations/${encodeURIComponent(id)}/remind`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export async function triggerVoiceFallback(
  id: string
): Promise<Record<string, unknown>> {
  return requestJson(
    `/api/ops/conversations/${encodeURIComponent(id)}/voice-fallback`,
    {
      method: "POST",
      body: JSON.stringify({}),
    }
  );
}

export async function submitVoiceDtmf(
  callId: string | number,
  digit: "1" | "2" | "3"
): Promise<Record<string, unknown>> {
  return requestJson(`/api/voice/${encodeURIComponent(String(callId))}/dtmf`, {
    method: "POST",
    body: JSON.stringify({ digit }),
  });
}

export async function syncTms(
  maxPages = 5,
  tmsApiKey?: string
): Promise<Record<string, unknown>> {
  const payload: Record<string, unknown> = { max_pages: maxPages };
  if (tmsApiKey && tmsApiKey.trim()) {
    payload.tms_api_key = tmsApiKey.trim();
  }
  return requestJson("/api/ops/sync", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function seedSandboxDemo(
  tenantName?: string
): Promise<Record<string, unknown>> {
  const payload: Record<string, unknown> = {};
  if (tenantName && tenantName.trim()) {
    payload.tenant_name = tenantName.trim();
  }
  return requestJson("/api/ops/sandbox/seed", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchBrands(): Promise<BrandConfig[]> {
  const raw = await requestJson<unknown>("/api/ops/brands");
  const arr = Array.isArray(raw)
    ? raw
    : ((asRecord(raw).brands ?? asRecord(raw).items ?? []) as unknown[]);
  return arr as BrandConfig[];
}

export async function updateBrandConfig(
  brandId: string,
  payload: Partial<BrandConfig>
): Promise<BrandConfig> {
  const raw = await requestJson<unknown>(
    `/api/ops/brands/${encodeURIComponent(brandId)}`,
    {
      method: "PUT",
      body: JSON.stringify(payload),
    }
  );
  const rec = asRecord(raw);
  return (rec.brand ?? rec) as BrandConfig;
}

export async function startChatSession(
  awb: string,
  tmsApiKey?: string
): Promise<ChatSessionResponse> {
  const body: Record<string, unknown> = { awb: awb.trim() };
  if (tmsApiKey && tmsApiKey.trim()) {
    body.tms_api_key = tmsApiKey.trim();
  }
  const raw = await requestJson<Record<string, unknown>>("/api/chat/sessions", {
    method: "POST",
    body: JSON.stringify(body),
  });
  const convSource = raw.conversation ?? raw;
  const conversation = normalizeConversationSummary(convSource);
  const shipment = normalizeShipment(raw.shipment ?? conversation.shipment, convSource);
  const messages = Array.isArray(raw.messages)
    ? raw.messages.map(normalizeMessage)
    : [];
  return {
    conversation,
    shipment,
    messages,
    timeline_events: Array.isArray(raw.timeline_events)
      ? (raw.timeline_events as TimelineEvent[])
      : undefined,
    tms_actions: Array.isArray(raw.tms_actions)
      ? (raw.tms_actions as TmsAction[])
      : undefined,
  };
}

export async function fetchChatSession(
  id: string
): Promise<ChatSessionResponse> {
  const raw = await requestJson<Record<string, unknown>>(
    `/api/chat/sessions/${encodeURIComponent(id)}`
  );
  const convSource = raw.conversation ?? raw;
  const conversation = normalizeConversationSummary(convSource);
  const shipment = normalizeShipment(raw.shipment ?? conversation.shipment, convSource);
  const messages = Array.isArray(raw.messages)
    ? raw.messages.map(normalizeMessage)
    : [];
  return {
    conversation,
    shipment,
    messages,
    timeline_events: Array.isArray(raw.timeline_events)
      ? (raw.timeline_events as TimelineEvent[])
      : undefined,
    tms_actions: Array.isArray(raw.tms_actions)
      ? (raw.tms_actions as TmsAction[])
      : undefined,
  };
}

export async function sendChatMessage(
  id: string,
  text: string
): Promise<ChatSessionResponse> {
  const sessionKey = getSessionGeminiKey();
  const headers: Record<string, string> = {};
  if (sessionKey) {
    headers["X-Gemini-Api-Key"] = sessionKey;
  }
  const raw = await requestJson<Record<string, unknown>>(
    `/api/chat/sessions/${encodeURIComponent(id)}/messages`,
    {
      method: "POST",
      headers,
      body: JSON.stringify({ text }),
    }
  );
  const convSource = raw.conversation ?? raw;
  const conversation = normalizeConversationSummary(convSource);
  const shipment = normalizeShipment(raw.shipment ?? conversation.shipment, convSource);
  const messages = Array.isArray(raw.messages)
    ? raw.messages.map(normalizeMessage)
    : [];
  return {
    conversation,
    shipment,
    messages,
    timeline_events: Array.isArray(raw.timeline_events)
      ? (raw.timeline_events as TimelineEvent[])
      : undefined,
    tms_actions: Array.isArray(raw.tms_actions)
      ? (raw.tms_actions as TmsAction[])
      : undefined,
    model_used: typeof raw.model_used === "string" ? raw.model_used : undefined,
  };
}
