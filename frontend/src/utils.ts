export function formatInr(amount: number | undefined | null): string {
  const n = Number(amount ?? 0);
  if (!Number.isFinite(n)) return "₹0";
  return `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

export function formatDuration(seconds: number | undefined | null): string {
  const s = Math.max(0, Math.round(Number(seconds ?? 0)));
  if (s === 0) return "0s";
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m < 60) return rem > 0 ? `${m}m ${rem}s` : `${m}m`;
  const h = Math.floor(m / 60);
  const remM = m % 60;
  return remM > 0 ? `${h}h ${remM}m` : `${h}h`;
}

export function formatTimestamp(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString("en-IN", {
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

export function formatDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

export function formatReasonCode(code?: string | null): string {
  switch (code) {
    case "CUSTOMER_NOT_REACHABLE":
      return "Unreachable";
    case "ADDRESS_ISSUE":
      return "Address issue";
    case "FUTURE_DELIVERY_REQUESTED":
      return "Future date";
    case "CUSTOMER_REFUSED":
      return "Refused";
    case "COD_NOT_READY":
      return "COD not ready";
    default:
      return (code ?? "Unknown").replace(/_/g, " ").toLowerCase();
  }
}

export function formatLanguageLabel(lang?: string | null): string {
  switch (lang) {
    case "en":
      return "English";
    case "hi":
      return "हिंदी";
    case "hinglish":
      return "Hinglish";
    case "ta":
      return "தமிழ்";
    default:
      return (lang ?? "en").toUpperCase();
  }
}

export function formatEventLabel(eventType: string): string {
  const map: Record<string, string> = {
    OUTREACH_SENT: "Outreach sent",
    CUSTOMER_MESSAGE: "Customer replied",
    REMINDER_SENT: "Reminder sent",
    VOICE_FALLBACK_QUEUED: "Voice call queued",
    VOICE_FALLBACK_CALLED: "Voice call placed",
    VOICE_FALLBACK_TRIGGERED: "Voice call queued",
    VOICE_DTMF_RECEIVED: "IVR choice recorded",
    REATTEMPT_SCHEDULED: "Re-attempt scheduled",
    ADDRESS_UPDATED: "Address updated",
    PREPAID_LINK_SENT: "Prepaid link sent",
    RTO_CONFIRMED: "RTO confirmed",
    OPT_OUT_RECORDED: "Customer opted out",
    ABUSE_CLOSED: "Closed for abuse",
    HUMAN_TAKEOVER_ON: "Taken over by Ops",
    HUMAN_TAKEOVER_OFF: "Returned to AI",
    HUMAN_OPS_MESSAGE: "Ops reply sent",
    TMS_WRITE_RECONCILED: "Duplicate write prevented",
    TMS_WRITE_CONFIRMED: "TMS updated",
    TMS_WRITE_FAILED: "TMS write failed",
    ESCALATED_HUMAN: "Escalated to Ops",
  };
  if (map[eventType]) return map[eventType];
  const lower = eventType.replace(/_/g, " ").toLowerCase();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

const BRAND_AVATAR_SWATCHES = [
  "#134035",
  "#8f4f06",
  "#7b2833",
  "#235347",
  "#9c5b04",
  "#1b5e5a",
  "#385147",
  "#6e3b16",
];

export function getBrandInitials(name?: string | null): string {
  const words = (name ?? "DL").trim().split(/\s+/).filter(Boolean);
  if (words.length >= 2) {
    return `${words[0][0]}${words[1][0]}`.toUpperCase();
  }
  return (words[0] ?? "DL").slice(0, 2).toUpperCase();
}

export function getBrandAvatarColor(name?: string | null): string {
  const s = name ?? "Dellivery";
  let hash = 0;
  for (let i = 0; i < s.length; i++) {
    hash = (hash * 31 + s.charCodeAt(i)) >>> 0;
  }
  return BRAND_AVATAR_SWATCHES[hash % BRAND_AVATAR_SWATCHES.length];
}

export function getRescueStep(state?: string | null): {
  step: 1 | 2 | 3;
  finalLabel: string;
  tone: "ops" | "rescue" | "amber" | "crimson" | "neutral";
} {
  switch (state) {
    case "RESOLVED_RESCHEDULED":
      return { step: 3, finalLabel: "Scheduled", tone: "rescue" };
    case "RESOLVED_ADDRESS_UPDATED":
      return { step: 3, finalLabel: "Updated", tone: "rescue" };
    case "RESOLVED_PREPAID_SWITCH":
      return { step: 3, finalLabel: "Prepaid", tone: "rescue" };
    case "RESOLVED_RTO_CONFIRMED":
      return { step: 3, finalLabel: "RTO", tone: "neutral" };
    case "CLOSED_OPT_OUT":
      return { step: 3, finalLabel: "Opted out", tone: "crimson" };
    case "CLOSED_ABUSE":
      return { step: 3, finalLabel: "Closed", tone: "crimson" };
    case "ESCALATED_HUMAN":
      return { step: 2, finalLabel: "Ops review", tone: "amber" };
    case "AWAITING_CONFIRMATION":
      return { step: 2, finalLabel: "Confirming", tone: "amber" };
    default:
      return { step: 2, finalLabel: "Outcome", tone: "ops" };
  }
}

export function getStateMeta(state?: string | null): {
  label: string;
  dotClass: string;
  textClass: string;
  toneClass: string;
} {
  switch (state) {
    case "COLLECTING":
      return {
        label: "Active",
        dotClass: "bg-[#1a7f64]",
        textClass: "text-[#0f513f]",
        toneClass: "bg-[#e5f3ee] text-[#0f513f] border-[#a8d5c6]",
      };
    case "AWAITING_CONFIRMATION":
      return {
        label: "Confirming",
        dotClass: "bg-amberwarn-dot",
        textClass: "text-amberwarn",
        toneClass: "bg-amberwarn-soft text-amberwarn border-amberwarn-border",
      };
    case "RESOLVED_RESCHEDULED":
      return {
        label: "Rescheduled",
        dotClass: "bg-rescue-dot",
        textClass: "text-rescue",
        toneClass: "bg-rescue-soft text-rescue border-rescue-border",
      };
    case "RESOLVED_ADDRESS_UPDATED":
      return {
        label: "Address saved",
        dotClass: "bg-rescue-dot",
        textClass: "text-rescue",
        toneClass: "bg-rescue-soft text-rescue border-rescue-border",
      };
    case "RESOLVED_PREPAID_SWITCH":
      return {
        label: "Prepaid sent",
        dotClass: "bg-rescue-dot",
        textClass: "text-rescue",
        toneClass: "bg-rescue-soft text-rescue border-rescue-border",
      };
    case "RESOLVED_RTO_CONFIRMED":
      return {
        label: "RTO",
        dotClass: "bg-[#64748b]",
        textClass: "text-ink-secondary",
        toneClass: "bg-secondary text-ink-secondary border-border",
      };
    case "CLOSED_OPT_OUT":
      return {
        label: "Opted out",
        dotClass: "bg-crimson-dot",
        textClass: "text-crimson",
        toneClass: "bg-crimson-soft text-crimson border-crimson-border",
      };
    case "CLOSED_ABUSE":
      return {
        label: "Closed",
        dotClass: "bg-crimson-dot",
        textClass: "text-crimson",
        toneClass: "bg-crimson-soft text-crimson border-crimson-border",
      };
    case "ESCALATED_HUMAN":
      return {
        label: "Needs human",
        dotClass: "bg-amberwarn-dot",
        textClass: "text-amberwarn",
        toneClass: "bg-amberwarn-soft text-amberwarn border-amberwarn-border",
      };
    case "INIT":
      return {
        label: "New",
        dotClass: "bg-[#64748b]",
        textClass: "text-ink-secondary",
        toneClass: "bg-secondary text-ink-secondary border-border",
      };
    default:
      return {
        label: state ?? "Unknown",
        dotClass: "bg-[#64748b]",
        textClass: "text-ink-secondary",
        toneClass: "bg-secondary text-ink-secondary border-border",
      };
  }
}

export function isTerminalState(state?: string | null): boolean {
  return Boolean(
    state &&
      (state.startsWith("RESOLVED_") ||
        state === "CLOSED_OPT_OUT" ||
        state === "CLOSED_ABUSE")
  );
}
