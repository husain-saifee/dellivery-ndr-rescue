import { useRef } from "react";
import { motion } from "motion/react";
import { RefreshCw, Search, SlidersHorizontal } from "lucide-react";

interface TopNavProps {
  currentPath: "/" | "/chat";
  onNavigate: (path: "/" | "/chat") => void;
  sseConnected: boolean;
  llmProvider?: string;
  onSeedSandbox?: () => void;
  onSyncTms?: () => void;
  onOpenBrands?: () => void;
  onOpenPalette?: () => void;
  seeding?: boolean;
  syncing?: boolean;
}

const NAV_ITEMS: { path: "/" | "/chat"; label: string }[] = [
  { path: "/", label: "Inbox" },
  { path: "/chat", label: "Simulator" },
];

export function TopNav({
  currentPath,
  onNavigate,
  sseConnected,
  llmProvider,
  onSeedSandbox,
  onSyncTms,
  onOpenBrands,
  onOpenPalette,
  seeding = false,
  syncing = false,
}: TopNavProps) {
  const glintRef = useRef<HTMLSpanElement | null>(null);

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = glintRef.current;
    if (!el) return;
    const rect = e.currentTarget.getBoundingClientRect();
    el.style.setProperty("--mx", `${e.clientX - rect.left}px`);
    el.style.setProperty("--my", `${e.clientY - rect.top}px`);
  };

  const statusTooltip = [
    sseConnected ? "Live updates connected" : "Reconnecting live updates",
    llmProvider
      ? llmProvider === "unconfigured"
        ? "Model: unconfigured"
        : `Model: ${llmProvider}`
      : null,
  ]
    .filter(Boolean)
    .join(" — ");

  return (
    <header className="sticky top-0 z-30 shrink-0 px-3 pt-2.5 sm:px-5 sm:pt-3">
      <div
        onPointerMove={handlePointerMove}
        className="specular-host liquid-nav relative mx-auto flex h-14 max-w-[1680px] items-center justify-between gap-2 overflow-hidden rounded-2xl px-3 text-white sm:gap-4 sm:px-4"
      >
        <span ref={glintRef} aria-hidden="true" className="specular-layer" />

        <div className="relative z-10 flex min-w-0 items-center gap-2.5 sm:gap-4">
          <button
            type="button"
            onClick={() => onNavigate("/")}
            aria-label="Dellivery home"
            className="press-tactile flex shrink-0 items-center gap-2.5 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold-bright"
          >
            <svg
              width="30"
              height="30"
              viewBox="0 0 30 30"
              fill="none"
              aria-hidden="true"
              className="shrink-0"
            >
              <rect width="30" height="30" rx="9" fill="#f5b041" />
              <path
                d="M8 15h11.5M15.5 10l5 5-5 5"
                stroke="#0d241c"
                strokeWidth="2.6"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span className="font-display hidden whitespace-nowrap text-[17px] font-bold tracking-[-0.025em] text-white sm:inline">
              Dellivery
            </span>
          </button>

          <nav
            aria-label="Primary workspace"
            className="relative flex shrink-0 items-center rounded-xl bg-white/10 p-1"
          >
            {NAV_ITEMS.map((item) => {
              const active = currentPath === item.path;
              return (
                <button
                  key={item.path}
                  type="button"
                  onClick={() => onNavigate(item.path)}
                  aria-current={active ? "page" : undefined}
                  className={`relative z-10 whitespace-nowrap rounded-lg px-3 py-1 text-[13px] font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold-bright ${
                    active ? "text-canopy-ink" : "text-white/80 hover:text-white"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="nav-active-pill"
                      transition={{
                        type: "spring",
                        stiffness: 460,
                        damping: 34,
                      }}
                      className="absolute inset-0 -z-10 rounded-lg bg-white shadow-xs"
                    />
                  )}
                  {item.label}
                </button>
              );
            })}
          </nav>

          {onOpenPalette && (
            <button
              type="button"
              onClick={onOpenPalette}
              aria-label="Open command palette"
              className="press-tactile hidden h-8 items-center gap-2 rounded-xl border border-white/14 bg-white/8 px-3 text-xs text-white/75 hover:bg-white/14 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold-bright md:inline-flex"
            >
              <Search className="h-3.5 w-3.5" strokeWidth={1.75} />
              <span>Jump</span>
              <kbd className="rounded bg-white/14 px-1.5 py-0.5 font-mono text-[11px] leading-none text-white/90">
                ⌘K
              </kbd>
            </button>
          )}
        </div>

        <div className="relative z-10 flex shrink-0 items-center gap-1.5 sm:gap-2">
          <span
            title={statusTooltip}
            className="hidden items-center gap-1.5 px-2 text-xs font-medium text-white/80 sm:inline-flex"
          >
            <span
              aria-hidden="true"
              className={`h-2 w-2 rounded-full ${
                sseConnected ? "bg-[#34d399]" : "bg-white/40"
              }`}
            />
            {sseConnected ? "Live" : "Offline"}
          </span>

          {currentPath === "/" && (
            <>
              {onOpenBrands && (
                <button
                  type="button"
                  onClick={onOpenBrands}
                  className="press-tactile hidden h-8 items-center gap-1.5 whitespace-nowrap rounded-xl px-2.5 text-[13px] font-medium text-white/85 hover:bg-white/12 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold-bright sm:inline-flex"
                >
                  <SlidersHorizontal className="h-3.5 w-3.5" strokeWidth={1.75} />
                  Brands
                </button>
              )}

              {onSyncTms && (
                <button
                  type="button"
                  onClick={onSyncTms}
                  disabled={syncing}
                  aria-label="Sync TMS"
                  className="press-tactile inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-xl border border-white/18 bg-white/8 px-2.5 text-[13px] font-medium text-white hover:bg-white/16 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold-bright disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`}
                    strokeWidth={1.75}
                  />
                  <span className="hidden sm:inline">
                    {syncing ? "Syncing" : "Sync"}
                  </span>
                </button>
              )}

              {onSeedSandbox && (
                <button
                  type="button"
                  onClick={onSeedSandbox}
                  disabled={seeding}
                  className="btn-sheen inline-flex h-8 items-center whitespace-nowrap rounded-xl bg-marigold-bright px-3.5 text-[13px] font-semibold text-canopy-ink shadow-xs hover:bg-[#f7bd5c] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white disabled:opacity-60"
                >
                  {seeding ? "Seeding…" : "Seed demo"}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </header>
  );
}
