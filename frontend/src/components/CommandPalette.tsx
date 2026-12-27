import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  ArrowRight,
  KeyRound,
  MessageCircle,
  PackagePlus,
  RefreshCw,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import type { ConversationSummary } from "../types";
import {
  formatInr,
  getBrandAvatarColor,
  getBrandInitials,
  getStateMeta,
} from "../utils";

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  conversations: ConversationSummary[];
  onSelectConversation: (id: string) => void;
  onNavigate: (path: "/" | "/chat") => void;
  onOpenBrands: () => void;
  onOpenApiKey?: () => void;
  needsGeminiKey?: boolean;
  hasSessionKey?: boolean;
  onSyncTms: () => void;
  onSeedSandbox: () => void;
}

interface PaletteItem {
  id: string;
  group: "Shipments" | "Actions";
  label: string;
  sublabel?: string;
  avatarText?: string;
  avatarColor?: string;
  statusDot?: string;
  icon?: "sim" | "brands" | "sync" | "seed" | "key";
  onSelect: () => void;
}

export function CommandPalette({
  open,
  onClose,
  conversations,
  onSelectConversation,
  onNavigate,
  onOpenBrands,
  onOpenApiKey,
  needsGeminiKey = false,
  hasSessionKey = false,
  onSyncTms,
  onSeedSandbox,
}: CommandPaletteProps) {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIndex(0);
      window.setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  const items = useMemo<PaletteItem[]>(() => {
    const q = query.trim().toLowerCase();
    const convItems: PaletteItem[] = conversations
      .filter((c) => {
        if (!q) return true;
        return (
          c.awb.toLowerCase().includes(q) ||
          c.brand_name.toLowerCase().includes(q) ||
          (c.state ?? "").toLowerCase().includes(q) ||
          (c.last_message_preview ?? "").toLowerCase().includes(q)
        );
      })
      .slice(0, 8)
      .map((c) => {
        const meta = getStateMeta(c.state);
        return {
          id: `conv-${c.id}`,
          group: "Shipments",
          label: c.brand_name,
          sublabel: `${c.awb} · ${formatInr(c.cod_amount)} · ${meta.label}`,
          avatarText: getBrandInitials(c.brand_name),
          avatarColor: getBrandAvatarColor(c.brand_name),
          statusDot: meta.dotClass,
          onSelect: () => {
            onNavigate("/");
            onSelectConversation(c.id);
            onClose();
          },
        };
      });

    const allActions: PaletteItem[] = [
      {
        id: "act-sim",
        group: "Actions",
        label: "Open WhatsApp Simulator",
        sublabel: "Test EN, Hinglish, हिंदी, or தமிழ் replies",
        icon: "sim",
        onSelect: () => {
          onNavigate("/chat");
          onClose();
        },
      },
      {
        id: "act-brands",
        group: "Actions",
        label: "Configure brand rules",
        sublabel: "Tone, allowed actions, languages, voice",
        icon: "brands",
        onSelect: () => {
          onOpenBrands();
          onClose();
        },
      },
      {
        id: "act-sync",
        group: "Actions",
        label: "Sync open NDRs from TMS",
        sublabel: "Pull latest failed delivery attempts",
        icon: "sync",
        onSelect: () => {
          onSyncTms();
          onClose();
        },
      },
      ...(needsGeminiKey && onOpenApiKey
        ? [
            {
              id: "act-key",
              group: "Actions" as const,
              label: hasSessionKey
                ? "Manage Gemini API key"
                : "Connect Gemini API key",
              sublabel: hasSessionKey
                ? "Update or clear your session-only key"
                : "Add a browser-only key for hard turns",
              icon: "key" as const,
              onSelect: () => {
                onOpenApiKey();
                onClose();
              },
            },
          ]
        : []),
      {
        id: "act-seed",
        group: "Actions",
        label: "Seed sandbox demo orders",
        sublabel: "Load live sample shipments",
        icon: "seed",
        onSelect: () => {
          onSeedSandbox();
          onClose();
        },
      },
    ];
    const actionItems = allActions.filter((a) => {
      if (!q) return true;
      return (
        a.label.toLowerCase().includes(q) ||
        (a.sublabel ?? "").toLowerCase().includes(q)
      );
    });

    return [...convItems, ...actionItems];
  }, [
    conversations,
    query,
    onNavigate,
    onSelectConversation,
    onOpenBrands,
    onOpenApiKey,
    needsGeminiKey,
    hasSessionKey,
    onSyncTms,
    onSeedSandbox,
    onClose,
  ]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIndex((i) => (items.length ? (i + 1) % items.length : 0));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIndex((i) =>
          items.length ? (i - 1 + items.length) % items.length : 0
        );
      } else if (e.key === "Enter" && items[activeIndex]) {
        e.preventDefault();
        items[activeIndex].onSelect();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, items, activeIndex, onClose]);

  const shipments = items.filter((i) => i.group === "Shipments");
  const actions = items.filter((i) => i.group === "Actions");

  const renderIcon = (kind?: PaletteItem["icon"]) => {
    switch (kind) {
      case "sim":
        return <MessageCircle className="h-4 w-4" strokeWidth={1.75} />;
      case "brands":
        return <SlidersHorizontal className="h-4 w-4" strokeWidth={1.75} />;
      case "sync":
        return <RefreshCw className="h-4 w-4" strokeWidth={1.75} />;
      case "key":
        return <KeyRound className="h-4 w-4" strokeWidth={1.75} />;
      default:
        return <PackagePlus className="h-4 w-4" strokeWidth={1.75} />;
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          key="cmd-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.14 }}
          onClick={onClose}
          className="fixed inset-0 z-50 flex items-start justify-center bg-[#0a221a]/40 px-4 pt-[12vh] backdrop-blur-[6px]"
        >
          <motion.div
            key="cmd-dialog"
            role="dialog"
            aria-modal="true"
            aria-label="Quick jump command palette"
            initial={{ opacity: 0, scale: 0.96, y: -8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.97, y: -4 }}
            transition={{ type: "spring", stiffness: 460, damping: 34 }}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg overflow-hidden rounded-2xl border border-white/80 bg-white/95 shadow-float backdrop-blur-xl"
          >
            <div className="flex items-center gap-3 border-b border-canopy/10 px-4 py-3.5">
              <Search
                className="h-4 w-4 shrink-0 text-muted-foreground"
                strokeWidth={1.9}
              />
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Jump to AWB, brand, or action…"
                className="h-7 flex-1 bg-transparent text-[15px] text-canopy placeholder:text-muted-foreground focus:outline-none"
              />
              <kbd className="rounded-md border border-canopy/15 bg-secondary px-1.5 py-0.5 font-mono text-[11px] text-ink-secondary">
                Esc
              </kbd>
            </div>

            <div className="max-h-[380px] overflow-y-auto p-2">
              {items.length === 0 ? (
                <div className="px-4 py-8 text-center text-xs text-muted-foreground">
                  No matching shipments or actions.
                </div>
              ) : (
                <>
                  {shipments.length > 0 && (
                    <div className="mb-2">
                      <div className="px-2.5 py-1.5 text-[11px] font-semibold text-muted-foreground">
                        Shipments
                      </div>
                      {shipments.map((item) => {
                        const idx = items.indexOf(item);
                        const active = idx === activeIndex;
                        return (
                          <button
                            key={item.id}
                            type="button"
                            onMouseEnter={() => setActiveIndex(idx)}
                            onClick={item.onSelect}
                            className={`flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-colors ${
                              active ? "bg-canopy text-white" : "text-canopy"
                            }`}
                          >
                            <span
                              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[11px] font-bold text-white"
                              style={{ backgroundColor: item.avatarColor }}
                            >
                              {item.avatarText}
                            </span>
                            <div className="min-w-0 flex-1">
                              <div className="truncate text-[13.5px] font-semibold">
                                {item.label}
                              </div>
                              <div
                                className={`num-id truncate font-mono text-[11px] ${
                                  active
                                    ? "text-white/80"
                                    : "text-muted-foreground"
                                }`}
                              >
                                {item.sublabel}
                              </div>
                            </div>
                            {active && (
                              <ArrowRight
                                className="h-3.5 w-3.5 shrink-0 text-marigold-bright"
                                strokeWidth={2}
                              />
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {actions.length > 0 && (
                    <div>
                      <div className="px-2.5 py-1.5 text-[11px] font-semibold text-muted-foreground">
                        Actions
                      </div>
                      {actions.map((item) => {
                        const idx = items.indexOf(item);
                        const active = idx === activeIndex;
                        return (
                          <button
                            key={item.id}
                            type="button"
                            onMouseEnter={() => setActiveIndex(idx)}
                            onClick={item.onSelect}
                            className={`flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition-colors ${
                              active ? "bg-canopy text-white" : "text-canopy"
                            }`}
                          >
                            <span
                              className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
                                active
                                  ? "bg-white/15 text-marigold-bright"
                                  : "bg-secondary text-ink-secondary"
                              }`}
                            >
                              {renderIcon(item.icon)}
                            </span>
                            <div className="min-w-0 flex-1">
                              <div className="truncate text-[13.5px] font-semibold">
                                {item.label}
                              </div>
                              <div
                                className={`truncate text-[11px] ${
                                  active
                                    ? "text-white/80"
                                    : "text-muted-foreground"
                                }`}
                              >
                                {item.sublabel}
                              </div>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </>
              )}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
