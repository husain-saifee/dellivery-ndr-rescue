import { useCallback, useEffect, useState } from "react";
import { fetchHealth, seedSandboxDemo, syncTms } from "./api";
import { BrandConfigModal } from "./components/BrandConfigModal";
import { TopNav } from "./components/TopNav";
import { OpsConsole } from "./pages/OpsConsole";
import { WhatsAppChat } from "./pages/WhatsAppChat";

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

  return (
    <div className="min-h-screen bg-background text-foreground">
      <TopNav
        currentPath={route}
        onNavigate={(path) => navigate(path)}
        sseConnected={sseConnected}
        llmProvider={llmProvider}
        onSeedSandbox={handleSeedSandbox}
        onSyncTms={handleSyncTms}
        onOpenBrands={() => setBrandsOpen(true)}
        seeding={seeding}
        syncing={syncing}
      />

      {route === "/chat" ? (
        <WhatsAppChat
          initialAwb={routeAwb}
          sseTick={sseTick}
          onInspectInOps={(awb) => navigate("/", awb)}
        />
      ) : (
        <OpsConsole
          initialAwb={routeAwb}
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
    </div>
  );
}

export default App;
