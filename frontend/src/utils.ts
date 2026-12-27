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
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString("en-IN", {
    hour: "2-digit",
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
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function formatReasonCode(code?: string | null): string {
  switch (code) {
    case "CUSTOMER_NOT_REACHABLE":
      return "Customer unreachable";
    case "ADDRESS_ISSUE":
      return "Address issue";
    case "FUTURE_DELIVERY_REQUESTED":
      return "Future delivery";
    case "CUSTOMER_REFUSED":
      return "Customer refused";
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
      return "हिंदी (HI)";
    case "hinglish":
      return "Hinglish";
    case "ta":
      return "தமிழ் (TA)";
    default:
      return (lang ?? "en").toUpperCase();
  }
}

export function getStateMeta(state?: string | null): {
  label: string;
  toneClass: string;
} {
  switch (state) {
    case "COLLECTING":
      return {
        label: "Collecting",
        toneClass: "bg-ops-soft text-ops-dark border-ops/20",
      };
    case "AWAITING_CONFIRMATION":
      return {
        label: "Awaiting confirm",
        toneClass: "bg-amberwarn-soft text-amberwarn border-amberwarn/25",
      };
    case "RESOLVED_RESCHEDULED":
      return {
        label: "Rescheduled",
        toneClass: "bg-rescue-soft text-rescue border-rescue/25",
      };
    case "RESOLVED_ADDRESS_UPDATED":
      return {
        label: "Address updated",
        toneClass: "bg-rescue-soft text-rescue border-rescue/25",
      };
    case "RESOLVED_PREPAID_SWITCH":
      return {
        label: "Prepaid link sent",
        toneClass: "bg-rescue-soft text-rescue border-rescue/25",
      };
    case "RESOLVED_RTO_CONFIRMED":
      return {
        label: "RTO confirmed",
        toneClass: "bg-secondary text-foreground border-border",
      };
    case "CLOSED_OPT_OUT":
      return {
        label: "Opted out",
        toneClass: "bg-crimson-soft text-crimson border-crimson/25",
      };
    case "CLOSED_ABUSE":
      return {
        label: "Closed (abuse)",
        toneClass: "bg-crimson-soft text-crimson border-crimson/25",
      };
    case "ESCALATED_HUMAN":
      return {
        label: "Escalated to ops",
        toneClass: "bg-amberwarn-soft text-amberwarn border-amberwarn/30",
      };
    case "INIT":
      return {
        label: "Initialized",
        toneClass: "bg-secondary text-foreground border-border",
      };
    default:
      return {
        label: state ?? "Unknown",
        toneClass: "bg-secondary text-foreground border-border",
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
