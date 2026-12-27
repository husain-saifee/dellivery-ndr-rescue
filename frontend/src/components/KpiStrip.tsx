import { useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ChevronDown } from "lucide-react";
import type { OpsMetrics } from "../types";
import { formatDuration, formatInr } from "../utils";
import { RollingNumber } from "./RollingNumber";

interface KpiStripProps {
  metrics: OpsMetrics | null;
  loading?: boolean;
}

function formatShortReason(reason: string): string {
  const cleaned = reason
    .replace("CUSTOMER_", "")
    .replace("_REQUESTED", "")
    .replace("_ISSUE", "")
    .replace(/_/g, " ")
    .toLowerCase();
  const titled = cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
  return titled.replace(/\bcod\b/gi, "COD").replace(/\brto\b/gi, "RTO");
}

const fmtPct = (n: number) => `${n.toFixed(1)}%`;
const fmtRs = (n: number) => formatInr(Math.round(n));
const fmtInt = (n: number) => String(Math.round(n));
const fmtDur = (n: number) => formatDuration(n);

export function KpiStrip({ metrics, loading = false }: KpiStripProps) {
  const [expanded, setExpanded] = useState(false);
  const glintRef = useRef<HTMLSpanElement | null>(null);

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = glintRef.current;
    if (!el) return;
    const rect = e.currentTarget.getBoundingClientRect();
    el.style.setProperty("--mx", `${e.clientX - rect.left}px`);
    el.style.setProperty("--my", `${e.clientY - rect.top}px`);
  };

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

  const isLoading = loading && !metrics;
  const reasonEntries = m.by_reason ? Object.entries(m.by_reason) : [];
  const totalCount = Math.max(1, m.contacted);
  const rescuedShare = (m.rescued_count / totalCount) * 100;
  const urgentShare = (m.needs_human_count / totalCount) * 100;
  const rtoShare = (m.rto_count / totalCount) * 100;
  const stopShare = (m.opted_out_count / totalCount) * 100;

  return (
    <section
      aria-label="Operational metrics"
      className="shrink-0 px-3 pt-2.5 pb-2.5 sm:px-5"
    >
      <div
        onPointerMove={handlePointerMove}
        className="specular-host liquid-glass relative mx-auto max-w-[1680px] overflow-hidden rounded-2xl"
      >
        <span
          ref={glintRef}
          aria-hidden="true"
          className="specular-layer-light"
        />

        <div className="relative z-10 flex flex-col gap-4 px-5 py-3.5 lg:flex-row lg:items-center lg:justify-between lg:gap-8">
          {/* Focal hero metric + proportional recovery bar */}
          <div className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:items-center sm:gap-6">
            <div className="flex shrink-0 items-baseline gap-2.5">
              {isLoading ? (
                <div className="h-9 w-24 skeleton-shimmer" />
              ) : (
                <>
                  <RollingNumber
                    value={m.rescued_pct}
                    format={fmtPct}
                    className="font-display num-tab text-[34px] leading-none font-bold tracking-[-0.035em] text-canopy"
                  />
                  <div className="flex flex-col leading-tight">
                    <span className="text-xs font-semibold text-canopy">
                      Rescued
                    </span>
                    <span className="num-tab text-[11px] text-muted-foreground">
                      {m.rescued_count} of {m.contacted} orders
                    </span>
                  </div>
                </>
              )}
            </div>

            <div className="min-w-0 flex-1 sm:max-w-[300px]">
              <div
                aria-hidden="true"
                className="flex h-2.5 w-full overflow-hidden rounded-full bg-canopy/10"
              >
                <motion.div
                  initial={{ width: 0 }}
                  animate={{ width: `${rescuedShare}%` }}
                  transition={{ type: "spring", stiffness: 210, damping: 26 }}
                  className="h-full bg-rescue-dot"
                />
                <motion.div
                  initial={{ width: 0 }}
                  animate={{ width: `${urgentShare}%` }}
                  transition={{
                    type: "spring",
                    stiffness: 210,
                    damping: 26,
                    delay: 0.05,
                  }}
                  className="h-full bg-marigold-bright"
                />
                <motion.div
                  initial={{ width: 0 }}
                  animate={{ width: `${rtoShare}%` }}
                  transition={{
                    type: "spring",
                    stiffness: 210,
                    damping: 26,
                    delay: 0.1,
                  }}
                  className="h-full bg-sage-deep/60"
                />
                <motion.div
                  initial={{ width: 0 }}
                  animate={{ width: `${stopShare}%` }}
                  transition={{
                    type: "spring",
                    stiffness: 210,
                    damping: 26,
                    delay: 0.14,
                  }}
                  className="h-full bg-crimson-dot"
                />
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-rescue-dot" />
                  Rescued
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-marigold-bright" />
                  Urgent
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-crimson-dot" />
                  STOP
                </span>
              </div>
            </div>
          </div>

          {/* Perforated waybill divider + rolling supporting metrics */}
          <div className="flex flex-wrap items-center justify-between gap-x-7 gap-y-2.5 lg:justify-end lg:waybill-perf-light lg:pl-7">
            <div className="flex flex-wrap items-center gap-x-7 gap-y-2">
              <div>
                <div className="text-[11px] font-medium text-muted-foreground">
                  COD saved
                </div>
                {isLoading ? (
                  <div className="mt-1 h-5 w-20 skeleton-shimmer" />
                ) : (
                  <div className="flex items-baseline gap-1.5">
                    <RollingNumber
                      value={m.cod_rescued_inr ?? 0}
                      format={fmtRs}
                      className="font-display num-tab text-[19px] font-bold tracking-[-0.02em] text-canopy"
                    />
                    <span className="num-tab text-[11px] text-muted-foreground">
                      / {formatInr(m.cod_at_risk_inr ?? 0)}
                    </span>
                  </div>
                )}
              </div>

              <div>
                <div className="text-[11px] font-medium text-muted-foreground">
                  Needs human
                </div>
                {isLoading ? (
                  <div className="mt-1 h-5 w-10 skeleton-shimmer" />
                ) : (
                  <div className="flex items-center gap-1.5">
                    <RollingNumber
                      value={m.needs_human_count}
                      format={fmtInt}
                      className={`font-display num-tab text-[19px] font-bold tracking-[-0.02em] ${
                        m.needs_human_count > 0
                          ? "text-marigold-dark"
                          : "text-canopy"
                      }`}
                    />
                    {m.needs_human_count > 0 && (
                      <span className="rounded-full bg-marigold-soft px-2 py-0.5 text-[11px] font-semibold text-marigold-dark">
                        Queue
                      </span>
                    )}
                  </div>
                )}
              </div>

              <div>
                <div className="text-[11px] font-medium text-muted-foreground">
                  Response time
                </div>
                {isLoading ? (
                  <div className="mt-1 h-5 w-16 skeleton-shimmer" />
                ) : (
                  <div className="flex items-baseline gap-1.5">
                    <RollingNumber
                      value={m.median_ttr_seconds}
                      format={fmtDur}
                      className="font-display num-tab text-[19px] font-bold tracking-[-0.02em] text-canopy"
                    />
                    <span className="num-tab text-[11px] text-muted-foreground">
                      {formatInr(m.avg_cost_per_rescue_inr)}/ea
                    </span>
                  </div>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              aria-expanded={expanded}
              className="press-tactile inline-flex h-8 shrink-0 items-center gap-1.5 rounded-xl border border-canopy/14 bg-white/75 px-3 text-xs font-semibold text-canopy hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
            >
              Details
              <motion.span
                animate={{ rotate: expanded ? 180 : 0 }}
                transition={{ type: "spring", stiffness: 420, damping: 30 }}
                className="inline-flex"
              >
                <ChevronDown className="h-3.5 w-3.5" strokeWidth={1.9} />
              </motion.span>
            </button>
          </div>
        </div>

        <AnimatePresence initial={false}>
          {expanded && (
            <motion.div
              key="kpi-breakdown"
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              transition={{ type: "spring", bounce: 0, duration: 0.34 }}
              className="relative z-10 overflow-hidden border-t border-canopy/10"
            >
              <div className="grid grid-cols-1 gap-6 bg-white/45 px-5 py-4 md:grid-cols-[auto_1fr] md:gap-10">
                <div className="flex flex-wrap gap-x-7 gap-y-3 text-xs">
                  <div>
                    <div className="text-muted-foreground">RTO confirmed</div>
                    <div className="font-display num-tab mt-0.5 text-[15px] font-bold text-canopy">
                      {m.rto_count}
                    </div>
                  </div>
                  <div>
                    <div className="text-muted-foreground">Opted out</div>
                    <div className="font-display num-tab mt-0.5 text-[15px] font-bold text-crimson">
                      {m.opted_out_count}
                    </div>
                  </div>
                  <div>
                    <div className="text-muted-foreground">Total AI cost</div>
                    <div className="font-display num-tab mt-0.5 text-[15px] font-bold text-canopy">
                      {formatInr(m.total_cost_inr)}
                    </div>
                  </div>
                  <div>
                    <div className="text-muted-foreground">Freight saved</div>
                    <div className="font-display num-tab mt-0.5 text-[15px] font-bold text-rescue">
                      {formatInr(Math.round(m.rto_freight_saved_low_inr ?? 0))}–
                      {formatInr(Math.round(m.rto_freight_saved_high_inr ?? 0))}
                    </div>
                  </div>
                  <div>
                    <div className="text-muted-foreground">
                      Duplicates blocked
                    </div>
                    <div className="font-display num-tab mt-0.5 text-[15px] font-bold text-canopy">
                      {m.duplicate_writes_prevented ?? 0}
                    </div>
                  </div>
                </div>

                {reasonEntries.length > 0 && (
                  <div className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-4">
                    {reasonEntries.map(([reason, stats], i) => (
                      <div key={reason} className="min-w-0">
                        <div className="flex items-baseline justify-between gap-2 text-xs">
                          <span className="truncate font-semibold text-canopy">
                            {formatShortReason(reason)}
                          </span>
                          <span className="num-tab shrink-0 text-muted-foreground">
                            {stats.rescued}/{stats.total} (
                            {stats.rescued_pct.toFixed(0)}%)
                          </span>
                        </div>
                        <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-canopy/10">
                          <motion.div
                            initial={{ scaleX: 0 }}
                            animate={{
                              scaleX: Math.max(
                                0,
                                Math.min(1, stats.rescued_pct / 100)
                              ),
                            }}
                            transition={{
                              type: "spring",
                              stiffness: 240,
                              damping: 26,
                              delay: i * 0.04,
                            }}
                            style={{ transformOrigin: "left" }}
                            className="h-full w-full rounded-full bg-canopy"
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </section>
  );
}
