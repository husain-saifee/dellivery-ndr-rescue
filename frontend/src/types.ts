export type ConversationState =
  | "INIT"
  | "COLLECTING"
  | "AWAITING_CONFIRMATION"
  | "RESOLVED_RESCHEDULED"
  | "RESOLVED_ADDRESS_UPDATED"
  | "RESOLVED_PREPAID_SWITCH"
  | "RESOLVED_RTO_CONFIRMED"
  | "CLOSED_OPT_OUT"
  | "CLOSED_ABUSE"
  | "ESCALATED_HUMAN"
  | string;

export type BrandTone = "friendly" | "formal" | "concise";
export type AllowedAction = "reattempt" | "address_update" | "prepaid" | "rto";
export type LanguageCode = "en" | "hi" | "hinglish" | "ta";

export interface OpsMetrics {
  contacted: number;
  resolved: number;
  rescued_count: number;
  rescued_pct: number;
  rto_count: number;
  opted_out_count: number;
  needs_human_count: number;
  median_ttr_seconds: number;
  avg_cost_per_rescue_inr: number;
  total_cost_inr: number;
  rto_freight_saved_low_inr?: number;
  rto_freight_saved_high_inr?: number;
  cod_at_risk_inr?: number;
  cod_rescued_inr?: number;
  duplicate_writes_prevented?: number;
  by_reason?: Record<
    string,
    {
      total: number;
      rescued: number;
      rto: number;
      opted_out: number;
      needs_human: number;
      rescued_pct: number;
    }
  >;
}

export interface ShipmentSummary {
  awb: string;
  ndr_id?: string | null;
  brand_id?: string;
  brand_name: string;
  reason_code: string;
  courier_remark?: string | null;
  attempt_no?: number;
  cod_amount: number;
  payment_mode?: string;
  payment_link?: string | null;
  city?: string | null;
  original_pincode?: string | null;
  preferred_language?: string | null;
  status: string;
  opted_out?: boolean;
  next_attempt?: { date?: string; slot?: string } | null;
  tms_snapshot?: Record<string, unknown> | null;
}

export interface ConversationSummary {
  id: string;
  awb: string;
  source?: string;
  state: ConversationState;
  language: LanguageCode | string;
  script?: string;
  outcome?: string | null;
  pending_action?: Record<string, unknown> | null;
  human_takeover: boolean;
  needs_human: boolean;
  opted_out: boolean;
  off_topic_count?: number;
  reminder_count?: number;
  voice_fallback_status: string;
  token_cost_inr?: number;
  created_at?: string | null;
  last_message_at?: string | null;
  resolved_at?: string | null;
  brand_name: string;
  brand_id?: string;
  reason_code: string;
  attempt_no?: number;
  cod_amount: number;
  city?: string | null;
  original_pincode?: string | null;
  shipment_status?: string;
  last_message_preview?: string | null;
  shipment?: ShipmentSummary;
}

export interface ChatMessage {
  id: string | number;
  conversation_id?: string;
  sender: "customer" | "agent" | "human_ops" | "system" | string;
  text_masked?: string;
  text_display?: string;
  text?: string;
  intent?: string | null;
  language?: string | null;
  script?: string | null;
  created_at?: string | null;
}

export interface TimelineEvent {
  id: string | number;
  awb?: string;
  conversation_id?: string | null;
  event_type: string;
  actor: string;
  metadata_masked?: Record<string, unknown> | null;
  created_at: string;
}

export interface TmsAction {
  id: string | number;
  conversation_id?: string;
  awb: string;
  action_type: string;
  idempotency_key: string;
  payload?: Record<string, unknown> | null;
  status: string;
  attempts: number;
  http_status?: number | null;
  latency_ms?: number | null;
  reconciled_from_get?: boolean;
  last_error?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface VoiceCallRecord {
  id: string | number;
  conversation_id?: string;
  awb: string;
  language: string;
  script_text_masked: string;
  status: string;
  provider?: string;
  dtmf_digit?: string | null;
  dtmf_outcome?: string | null;
  created_at?: string | null;
}

export interface ConversationDetail {
  conversation: ConversationSummary;
  shipment: ShipmentSummary;
  messages: ChatMessage[];
  timeline_events: TimelineEvent[];
  tms_actions: TmsAction[];
  voice_calls: VoiceCallRecord[];
}

export interface BrandConfig {
  brand_id: string;
  name: string;
  tone: BrandTone;
  allowed_actions: AllowedAction[];
  languages: LanguageCode[];
  max_reschedule_days: number;
  allow_prepaid_switch: boolean;
  voice_fallback_enabled: boolean;
  updated_at?: string | null;
}

export interface ConversationFilters {
  state: string;
  reason_code: string;
  language: string;
  brand: string;
  needs_human: string;
  opted_out: string;
  q: string;
  source: string;
}

export interface HealthInfo {
  status: string;
  eval_hooks_enabled?: boolean;
  llm_provider?: string;
}

export interface ChatSessionResponse {
  conversation: ConversationSummary;
  shipment: ShipmentSummary;
  messages: ChatMessage[];
  timeline_events?: TimelineEvent[];
  tms_actions?: TmsAction[];
  model_used?: string;
}
