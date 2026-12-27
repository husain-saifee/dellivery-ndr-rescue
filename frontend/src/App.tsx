import { useCallback, useEffect, useState } from "react";
import { MotionConfig } from "motion/react";
import {
  fetchHealth,
  fetchOpsConversations,
  getSessionGeminiKey,
  seedSandboxDemo,
  setSessionGeminiKey,
  syncTms,
} from "./api";
import { ApiKeyModal } from "./components/ApiKeyModal";
import { BrandConfigModal } from "./components/BrandConfigModal";
import { CommandPalette } from "./components/CommandPalette";
import { TopNav } from "./components/TopNav";
import { OpsConsole } from "./pages/OpsConsole";
import { WhatsAppChat } from "./pages/WhatsAppChat";
import type { ConversationSummary } from "./types";

type AppRoute = "/" | "/chat";

function parseLocation(): { route: AppRoute; awb: string | null } {
  const path = window.location.pathname;
  const params = new URLSearchParams(window.location.search);
  const awb = params.get("awb");
  const route: AppRoute = path.startsWith("/chat") ? "/chat" : "/";
  return { route, awb };
}

export function App() {
  const initial = parseLocation();
  const [route, setRoute] = useState<AppRoute>(initial.route);
  const [routeAwb, setRouteAwb] = useState<string | null>(initial.awb);
  const [sseConnected, setSseConnected] = useState(false);
  const [sseTick, setSseTick] = useState(0);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [brandsOpen, setBrandsOpen] = useState(false);
  const [apiKeyOpen, setApiKeyOpen] = useState(false);
  const [sessionGeminiKey, setSessionGeminiKeyState] = useState(() =>
    getSessionGeminiKey()
  );
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteConvs, setPaletteConvs] = useState<ConversationSummary[]>([]);
  const [jumpConvId, setJumpConvId] = useState<string | null>(null);
  const [seeding, setSeeding] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [llmProvider, setLlmProvider] = useState<string>("");
  const [bannerFeedback, setBannerFeedback] = useState<{
    type: "ok" | "error";
    text: string;
  } | null>(null);

  const navigate = useCallback((target: AppRoute, awb?: string | null) => {
    const qs = awb ? `?awb=${encodeURIComponent(awb)}` : "";
    const nextUrl = `${target}${qs}`;
    if (window.location.pathname + window.location.search !== nextUrl) {
      window.history.pushState({}, "", nextUrl);
    }
    setRoute(target);
    setRouteAwb(awb ?? null);
  }, []);

  useEffect(() => {
    const onPopState = () => {
      const parsed = parseLocation();
      setRoute(parsed.route);
      setRouteAwb(parsed.awb);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    fetchHealth()
      .then((h) => setLlmProvider(h.llm_provider ?? ""))
      .catch(() => {});
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!paletteOpen) return;
    fetchOpsConversations({ source: "all" })
      .then(setPaletteConvs)
      .catch(() => {});
  }, [paletteOpen]);

  useEffect(() => {
    const es = new EventSource("/api/ops/stream");
    const bump = () => setSseTick((t) => t + 1);

    es.onopen = () => setSseConnected(true);
    es.onerror = () => setSseConnected(false);
    es.onmessage = bump;

    const eventNames = [
      "update",
      "conversation_updated",
      "message_created",
      "timeline_event",
      "metrics_updated",
      "sync_completed",
      "brand_updated",
    ];
    eventNames.forEach((name) => es.addEventListener(name, bump));

    return () => {
      es.close();
      setSseConnected(false);
    };
  }, []);

  const handleSeedSandbox = async () => {
    setSeeding(true);
    setBannerFeedback(null);
    try {
      const res = await seedSandboxDemo("Dellivery Live Demo");
      const count =
        res.ingested ?? res.seeded_count ?? res.count ?? res.created ?? "";
      setBannerFeedback({
        type: "ok",
        text: `Sandbox tenant seeded${
          count !== "" ? ` (${count} NDRs ingested)` : ""
        }. Queue refreshed.`,
      });
      setRefreshNonce((n) => n + 1);
    } catch (err) {
      setBannerFeedback({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : "Failed to seed sandbox demo from TMS.",
      });
    } finally {
      setSeeding(false);
    }
  };

  const handleSyncTms = async () => {
    setSyncing(true);
    setBannerFeedback(null);
    try {
      const res = await syncTms(5);
      const ingested = res.ingested ?? res.synced ?? res.count ?? "";
      setBannerFeedback({
        type: "ok",
        text: `TMS sync completed${
          ingested !== "" ? ` (${ingested} records processed)` : ""
        }.`,
      });
      setRefreshNonce((n) => n + 1);
    } catch (err) {
      setBannerFeedback({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : "TMS sync failed. Ensure a tenant key is seeded or configured.",
      });
    } finally {
      setSyncing(false);
    }
  };

  const needsGeminiKey = llmProvider === "unconfigured";

  const handleSaveSessionKey = useCallback((key: string) => {
    setSessionGeminiKey(key);
    setSessionGeminiKeyState(key);
  }, []);

  const handleClearSessionKey = useCallback(() => {
    setSessionGeminiKey("");
    setSessionGeminiKeyState("");
  }, []);

  return (
    <MotionConfig reducedMotion="user">
      <div
        className={
          route === "/"
            ? "canopy-world flex min-h-screen flex-col text-foreground lg:h-screen lg:overflow-hidden"
            : "canopy-world min-h-screen text-foreground"
        }
      >
        <TopNav
          currentPath={route}
          onNavigate={(path) => navigate(path)}
          sseConnected={sseConnected}
          llmProvider={llmProvider}
          hasSessionKey={Boolean(sessionGeminiKey)}
          onOpenApiKey={() => setApiKeyOpen(true)}
          onSeedSandbox={handleSeedSandbox}
          onSyncTms={handleSyncTms}
          onOpenBrands={() => setBrandsOpen(true)}
          onOpenPalette={() => setPaletteOpen(true)}
          seeding={seeding}
          syncing={syncing}
        />

        {route === "/chat" ? (
          <WhatsAppChat
            initialAwb={routeAwb}
            sseTick={sseTick}
            needsGeminiKey={needsGeminiKey}
            currentApiKey={sessionGeminiKey}
            onSaveApiKey={handleSaveSessionKey}
            onClearApiKey={handleClearSessionKey}
            onOpenApiKey={() => setApiKeyOpen(true)}
            onInspectInOps={(awb) => navigate("/", awb)}
          />
        ) : (
          <OpsConsole
            initialAwb={routeAwb}
            jumpConvId={jumpConvId}
            sseTick={sseTick}
            refreshNonce={refreshNonce}
            onSeedSandbox={handleSeedSandbox}
            onSyncTms={handleSyncTms}
            seeding={seeding}
            syncing={syncing}
            onOpenInChat={(awb) => navigate("/chat", awb)}
            bannerFeedback={bannerFeedback}
          />
        )}

        <BrandConfigModal
          open={brandsOpen}
          onClose={() => setBrandsOpen(false)}
          onSaved={() => setRefreshNonce((n) => n + 1)}
        />

        <ApiKeyModal
          open={apiKeyOpen}
          currentKey={sessionGeminiKey}
          onSave={handleSaveSessionKey}
          onClear={handleClearSessionKey}
          onClose={() => setApiKeyOpen(false)}
        />

        <CommandPalette
          open={paletteOpen}
          onClose={() => setPaletteOpen(false)}
          conversations={paletteConvs}
          onSelectConversation={(id) => {
            setJumpConvId(id);
            navigate("/");
          }}
          onNavigate={(path) => navigate(path)}
          onOpenBrands={() => setBrandsOpen(true)}
          onOpenApiKey={() => setApiKeyOpen(true)}
          needsGeminiKey={needsGeminiKey}
          hasSessionKey={Boolean(sessionGeminiKey)}
          onSyncTms={handleSyncTms}
          onSeedSandbox={handleSeedSandbox}
        />
      </div>
    </MotionConfig>
  );
}

export default App;
