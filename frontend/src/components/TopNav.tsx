import {
  DatabaseZap,
  MessageSquare,
  PackageCheck,
  Radio,
  RefreshCw,
  SlidersHorizontal,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface TopNavProps {
  currentPath: "/" | "/chat";
  onNavigate: (path: "/" | "/chat") => void;
  sseConnected: boolean;
  llmProvider?: string;
  onSeedSandbox?: () => void;
  onSyncTms?: () => void;
  onOpenBrands?: () => void;
  seeding?: boolean;
  syncing?: boolean;
}

export function TopNav({
  currentPath,
  onNavigate,
  sseConnected,
  llmProvider,
  onSeedSandbox,
  onSyncTms,
  onOpenBrands,
  seeding = false,
  syncing = false,
}: TopNavProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-border bg-card/95 backdrop-blur-sm">
      <div className="mx-auto flex max-w-[1640px] flex-wrap items-center justify-between gap-2 px-4 py-2 sm:px-5 lg:flex-nowrap">
        <div className="flex items-center gap-5">
          <button
            type="button"
            onClick={() => onNavigate("/")}
            className="flex items-center gap-2.5 rounded-md text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            <span className="flex h-8 w-8 items-center justify-center rounded-md bg-ops text-white">
              <PackageCheck className="h-4 w-4" />
            </span>
            <div>
              <div className="whitespace-nowrap text-sm font-semibold tracking-tight text-foreground">
                Dellivery NDR Rescue
              </div>
              <div className="whitespace-nowrap text-[11px] text-muted-foreground">
                Last-mile COD recovery desk
              </div>
            </div>
          </button>

          <nav
            aria-label="Primary workspace"
            className="flex items-center gap-1 rounded-lg border border-border bg-background p-0.5"
          >
            <Button
              type="button"
              size="sm"
              variant={currentPath === "/" ? "secondary" : "ghost"}
              onClick={() => onNavigate("/")}
              aria-current={currentPath === "/" ? "page" : undefined}
              className={
                currentPath === "/"
                  ? "bg-card text-foreground shadow-xs hover:bg-card"
                  : "text-muted-foreground hover:text-foreground"
              }
            >
              Ops Console
            </Button>
            <Button
              type="button"
              size="sm"
              variant={currentPath === "/chat" ? "default" : "ghost"}
              onClick={() => onNavigate("/chat")}
              aria-current={currentPath === "/chat" ? "page" : undefined}
              className={
                currentPath === "/chat"
                  ? "bg-wa-header text-white hover:bg-wa-headerDark"
                  : "text-muted-foreground hover:text-foreground"
              }
            >
              <MessageSquare className="h-3.5 w-3.5" />
              WhatsApp Chat
            </Button>
          </nav>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {llmProvider && (
            <Badge
              variant="outline"
              title="Active NLU brain"
              className={`h-6 px-2.5 font-mono text-[10px] font-medium ${
                llmProvider === "unconfigured"
                  ? "border-amberwarn/30 bg-amberwarn-soft text-amberwarn"
                  : "border-ops/25 bg-ops-soft text-ops-dark"
              }`}
            >
              {llmProvider === "unconfigured" ? "LLM unset" : llmProvider}
            </Badge>
          )}
          <Badge
            variant="outline"
            title={
              sseConnected
                ? "Live SSE stream connected"
                : "Connecting to live SSE stream"
            }
            className={`h-6 gap-1.5 px-2.5 text-[11px] font-medium ${
              sseConnected
                ? "border-rescue/30 bg-rescue-soft text-rescue"
                : "border-border bg-background text-muted-foreground"
            }`}
          >
            <Radio
              className={`h-3 w-3 ${sseConnected ? "animate-pulse" : ""}`}
            />
            {sseConnected ? "Live stream" : "Stream offline"}
          </Badge>

          {currentPath === "/" && (
            <>
              {onOpenBrands && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={onOpenBrands}
                >
                  <SlidersHorizontal className="h-3.5 w-3.5 text-muted-foreground" />
                  Brand config
                </Button>
              )}

              {onSyncTms && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={onSyncTms}
                  disabled={syncing}
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 text-ops ${
                      syncing ? "animate-spin" : ""
                    }`}
                  />
                  {syncing ? "Syncing TMS…" : "Sync TMS"}
                </Button>
              )}

              {onSeedSandbox && (
                <Button
                  type="button"
                  size="sm"
                  onClick={onSeedSandbox}
                  disabled={seeding}
                  className="bg-ops text-white hover:bg-ops-dark"
                >
                  <DatabaseZap className="h-3.5 w-3.5" />
                  {seeding ? "Seeding sandbox…" : "Seed Sandbox Demo"}
                </Button>
              )}
            </>
          )}
        </div>
      </div>
    </header>
  );
}
