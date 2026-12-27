import { Card } from "@/components/ui/card";
import type { OpsMetrics } from "../types";
import { formatDuration, formatInr } from "../utils";

interface KpiStripProps {
  metrics: OpsMetrics | null;
  loading?: boolean;
}

export function KpiStrip({ metrics, loading = false }: KpiStripProps) {
  const m: OpsMetrics = metrics ?? {
    contacted: 0,
    resolved: 0,
    rescued_count: 0,
    rescued_pct: 0,
    rto_count: 0,
    opted_out_count: 0,
    needs_human_count: 0,
    median_ttr_seconds: 0,
    avg_cost_per_rescue_inr: 0,
    total_cost_inr: 0,
  };

  return (
    <section
      aria-label="Operational metrics"
      className="border-b border-border bg-card"
    >
      <Card className="mx-auto grid max-w-[1640px] grid-cols-2 gap-0 divide-x divide-y divide-border rounded-none border-0 bg-transparent py-0 shadow-none ring-0 sm:grid-cols-3 lg:grid-cols-6 lg:divide-y-0">
        <div className="px-4 py-3 sm:px-5">
          <div className="text-xs font-medium text-muted-foreground">
            Contacted
          </div>
          <div className="mt-0.5 flex items-baseline gap-2">
            <span className="font-mono text-xl font-semibold tabular-nums text-foreground">
              {loading && !metrics ? "—" : m.contacted}
            </span>
            <span className="text-xs text-muted-foreground tabular-nums">
              {m.resolved} resolved
            </span>
          </div>
        </div>

        <div className="px-4 py-3 sm:px-5">
          <div className="text-xs font-medium text-muted-foreground">
            Rescued rate
          </div>
          <div className="mt-0.5 flex items-baseline gap-2">
            <span className="font-mono text-xl font-semibold tabular-nums text-rescue">
              {loading && !metrics ? "—" : `${m.rescued_pct.toFixed(1)}%`}
            </span>
            <span className="text-xs text-muted-foreground tabular-nums">
              {m.rescued_count} rescued
              {m.rto_freight_saved_low_inr
                ? ` · ₹${Math.round(m.rto_freight_saved_low_inr)}–${Math.round(m.rto_freight_saved_high_inr ?? 0)} saved`
                : ""}
            </span>
          </div>
        </div>

        <div className="px-4 py-3 sm:px-5">
          <div className="text-xs font-medium text-muted-foreground">
            Median TTR
          </div>
          <div className="mt-0.5 flex items-baseline gap-2">
            <span className="font-mono text-xl font-semibold tabular-nums text-foreground">
              {loading && !metrics ? "—" : formatDuration(m.median_ttr_seconds)}
            </span>
            <span className="text-xs text-muted-foreground">
              Target &lt; 2h
            </span>
          </div>
        </div>

        <div className="px-4 py-3 sm:px-5">
          <div className="text-xs font-medium text-muted-foreground">
            Cost per rescue
          </div>
          <div className="mt-0.5 flex items-baseline gap-2">
            <span className="font-mono text-xl font-semibold tabular-nums text-foreground">
              {loading && !metrics
                ? "—"
                : formatInr(m.avg_cost_per_rescue_inr)}
            </span>
            <span className="text-xs text-muted-foreground tabular-nums">
              Total {formatInr(m.total_cost_inr)}
            </span>
          </div>
        </div>

        <div className="px-4 py-3 sm:px-5">
          <div className="text-xs font-medium text-muted-foreground">
            Needs human
          </div>
          <div className="mt-0.5 flex items-baseline gap-2">
            <span
              className={`font-mono text-xl font-semibold tabular-nums ${
                m.needs_human_count > 0 ? "text-amberwarn" : "text-foreground"
              }`}
            >
              {loading && !metrics ? "—" : m.needs_human_count}
            </span>
            <span className="text-xs text-muted-foreground">
              Escalated queue
            </span>
          </div>
        </div>

        <div className="px-4 py-3 sm:px-5">
          <div className="text-xs font-medium text-muted-foreground">
            RTO &amp; opt-out
          </div>
          <div className="mt-0.5 flex items-baseline gap-3">
            <span className="font-mono text-xl font-semibold tabular-nums text-foreground">
              {loading && !metrics ? "—" : m.rto_count}
              <span className="ml-1 font-sans text-xs font-normal text-muted-foreground">
                RTO
              </span>
            </span>
            <span className="font-mono text-sm font-medium tabular-nums text-crimson">
              {m.opted_out_count}
              <span className="ml-1 font-sans text-xs font-normal text-muted-foreground">
                STOP
              </span>
            </span>
          </div>
        </div>
      </Card>
    </section>
  );
}
