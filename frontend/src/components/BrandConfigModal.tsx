import { useEffect, useState } from "react";
import { Check, Loader2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { fetchBrands, updateBrandConfig } from "../api";
import type {
  AllowedAction,
  BrandConfig,
  BrandTone,
  LanguageCode,
} from "../types";

interface BrandConfigModalProps {
  open: boolean;
  onClose: () => void;
  onSaved?: (brand: BrandConfig) => void;
}

const ALL_ACTIONS: { value: AllowedAction; label: string }[] = [
  { value: "reattempt", label: "Re-attempt scheduling" },
  { value: "address_update", label: "Address & landmark update" },
  { value: "prepaid", label: "COD to prepaid switch" },
  { value: "rto", label: "RTO confirmation" },
];

const ALL_LANGUAGES: { value: LanguageCode; label: string }[] = [
  { value: "en", label: "English (en)" },
  { value: "hinglish", label: "Hinglish (hinglish)" },
  { value: "hi", label: "Hindi Devanagari (hi)" },
  { value: "ta", label: "Tamil Script (ta)" },
];

const TONES: { value: BrandTone; label: string; hint: string }[] = [
  { value: "friendly", label: "Friendly", hint: "Warm D2C tone" },
  { value: "formal", label: "Formal", hint: "Polite & structured" },
  { value: "concise", label: "Concise", hint: "Direct & brief" },
];

export function BrandConfigModal({
  open,
  onClose,
  onSaved,
}: BrandConfigModalProps) {
  const [brands, setBrands] = useState<BrandConfig[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [draft, setDraft] = useState<BrandConfig | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setSavedNotice(null);

    fetchBrands()
      .then((list) => {
        if (cancelled) return;
        const sorted = [...list].sort((a, b) => a.name.localeCompare(b.name));
        setBrands(sorted);
        if (sorted.length > 0) {
          const current =
            sorted.find((b) => b.brand_id === selectedId) ?? sorted[0];
          setSelectedId(current.brand_id);
          setDraft({ ...current });
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof Error ? err.message : "Failed to load brand rules."
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open]);

  const selectBrand = (b: BrandConfig) => {
    setSelectedId(b.brand_id);
    setDraft({
      ...b,
      allowed_actions: [...(b.allowed_actions ?? [])],
      languages: [...(b.languages ?? [])],
    });
    setError(null);
    setSavedNotice(null);
  };

  const toggleAction = (action: AllowedAction) => {
    if (!draft) return;
    const exists = draft.allowed_actions.includes(action);
    const next = exists
      ? draft.allowed_actions.filter((a) => a !== action)
      : [...draft.allowed_actions, action];
    setDraft({ ...draft, allowed_actions: next });
  };

  const toggleLanguage = (lang: LanguageCode) => {
    if (!draft) return;
    const exists = draft.languages.includes(lang);
    const next = exists
      ? draft.languages.filter((l) => l !== lang)
      : [...draft.languages, lang];
    if (next.length === 0) return;
    setDraft({ ...draft, languages: next });
  };

  const handleSave = async () => {
    if (!draft) return;
    setSaving(true);
    setError(null);
    setSavedNotice(null);
    try {
      const clampedDays = Math.min(3, Math.max(1, draft.max_reschedule_days));
      const updated = await updateBrandConfig(draft.brand_id, {
        tone: draft.tone,
        allowed_actions: draft.allowed_actions,
        languages: draft.languages,
        max_reschedule_days: clampedDays,
        allow_prepaid_switch: draft.allow_prepaid_switch,
        voice_fallback_enabled: draft.voice_fallback_enabled,
      });
      setBrands((prev) =>
        prev.map((b) => (b.brand_id === updated.brand_id ? updated : b))
      );
      setDraft(updated);
      setSavedNotice(`Saved rules for ${updated.name}`);
      onSaved?.(updated);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not save brand rules."
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(nextOpen) => !nextOpen && onClose()}>
      <DialogContent className="flex max-h-[88vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-3xl">
        <DialogHeader className="border-b border-border px-5 py-3.5 pr-12">
          <DialogTitle className="text-base font-semibold text-foreground">
            Brand policy configuration
          </DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground">
            Enforced live by the NDR agent per brand across tone, actions,
            scripts, and voice fallback.
          </DialogDescription>
        </DialogHeader>

        {loading ? (
          <div className="flex h-72 items-center justify-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading brand policies…
          </div>
        ) : (
          <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-border md:grid-cols-[230px_1fr] md:divide-x md:divide-y-0">
            <ScrollArea className="max-h-56 bg-background/60 md:max-h-[60vh]">
              <div className="p-2">
                {brands.length === 0 ? (
                  <div className="p-3 text-xs text-muted-foreground">
                    No brand configs found yet. Seed sandbox demo or sync TMS
                    first.
                  </div>
                ) : (
                  <ul className="space-y-1">
                    {brands.map((b) => {
                      const active = b.brand_id === selectedId;
                      return (
                        <li key={b.brand_id}>
                          <button
                            type="button"
                            onClick={() => selectBrand(b)}
                            className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                              active
                                ? "bg-ops font-medium text-white"
                                : "text-foreground hover:bg-card"
                            }`}
                          >
                            <span className="truncate">{b.name}</span>
                            <span
                              className={`ml-2 text-[10px] ${
                                active
                                  ? "text-white/85"
                                  : "text-muted-foreground"
                              }`}
                            >
                              {b.tone}
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </ScrollArea>

            <ScrollArea className="max-h-[60vh]">
              <div className="p-5">
                {draft ? (
                  <div className="space-y-5">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
                      <div>
                        <h3 className="text-sm font-semibold text-foreground">
                          {draft.name}
                        </h3>
                        <div className="font-mono text-[11px] text-muted-foreground">
                          id: {draft.brand_id}
                        </div>
                      </div>
                      {savedNotice && (
                        <Badge
                          variant="outline"
                          className="border-rescue/30 bg-rescue-soft text-rescue"
                        >
                          <Check className="h-3 w-3" />
                          {savedNotice}
                        </Badge>
                      )}
                    </div>

                    {error && (
                      <div
                        role="alert"
                        className="rounded-md border border-crimson/25 bg-crimson-soft px-3 py-2 text-xs text-crimson"
                      >
                        {error}
                      </div>
                    )}

                    <div>
                      <Label className="text-xs font-medium text-foreground">
                        Agent tone
                      </Label>
                      <div className="mt-2 grid grid-cols-3 gap-2">
                        {TONES.map((t) => (
                          <button
                            key={t.value}
                            type="button"
                            onClick={() =>
                              setDraft({ ...draft, tone: t.value })
                            }
                            className={`rounded-lg border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                              draft.tone === t.value
                                ? "border-ops bg-ops-soft text-ops-dark"
                                : "border-border bg-card text-foreground hover:bg-background"
                            }`}
                          >
                            <div className="text-xs font-semibold">
                              {t.label}
                            </div>
                            <div className="text-[11px] text-muted-foreground">
                              {t.hint}
                            </div>
                          </button>
                        ))}
                      </div>
                    </div>

                    <div>
                      <Label className="text-xs font-medium text-foreground">
                        Allowed rescue actions
                      </Label>
                      <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                        {ALL_ACTIONS.map((a) => {
                          const checked = draft.allowed_actions.includes(
                            a.value
                          );
                          const id = `action-${a.value}`;
                          return (
                            <label
                              key={a.value}
                              htmlFor={id}
                              className="flex cursor-pointer items-center gap-2.5 rounded-lg border border-border px-3 py-2 text-xs hover:bg-background"
                            >
                              <Checkbox
                                id={id}
                                checked={checked}
                                onCheckedChange={() => toggleAction(a.value)}
                              />
                              <span className="text-foreground">{a.label}</span>
                            </label>
                          );
                        })}
                      </div>
                    </div>

                    <div>
                      <Label className="text-xs font-medium text-foreground">
                        Supported languages &amp; scripts
                      </Label>
                      <div className="mt-2 grid grid-cols-2 gap-2">
                        {ALL_LANGUAGES.map((l) => {
                          const checked = draft.languages.includes(l.value);
                          const id = `lang-${l.value}`;
                          return (
                            <label
                              key={l.value}
                              htmlFor={id}
                              className="flex cursor-pointer items-center gap-2.5 rounded-lg border border-border px-3 py-2 text-xs hover:bg-background"
                            >
                              <Checkbox
                                id={id}
                                checked={checked}
                                onCheckedChange={() => toggleLanguage(l.value)}
                              />
                              <span className="text-foreground">{l.label}</span>
                            </label>
                          );
                        })}
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                      <div>
                        <Label
                          htmlFor="max-reschedule-days"
                          className="text-xs font-medium text-foreground"
                        >
                          Max reschedule days
                        </Label>
                        <Select
                          value={String(draft.max_reschedule_days)}
                          onValueChange={(val) =>
                            setDraft({
                              ...draft,
                              max_reschedule_days: Number(val),
                            })
                          }
                        >
                          <SelectTrigger
                            id="max-reschedule-days"
                            className="mt-1.5 w-full bg-card text-xs"
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="1">1 day</SelectItem>
                            <SelectItem value="2">2 days</SelectItem>
                            <SelectItem value="3">3 days</SelectItem>
                          </SelectContent>
                        </Select>
                      </div>

                      <label
                        htmlFor="allow-prepaid-switch"
                        className="flex cursor-pointer items-center gap-2.5 rounded-lg border border-border px-3 py-2 text-xs hover:bg-background"
                      >
                        <Checkbox
                          id="allow-prepaid-switch"
                          checked={draft.allow_prepaid_switch}
                          onCheckedChange={(checked) =>
                            setDraft({
                              ...draft,
                              allow_prepaid_switch: checked === true,
                            })
                          }
                        />
                        <span>Allow prepaid switch</span>
                      </label>

                      <label
                        htmlFor="enable-voice-fallback"
                        className="flex cursor-pointer items-center gap-2.5 rounded-lg border border-border px-3 py-2 text-xs hover:bg-background"
                      >
                        <Checkbox
                          id="enable-voice-fallback"
                          checked={draft.voice_fallback_enabled}
                          onCheckedChange={(checked) =>
                            setDraft({
                              ...draft,
                              voice_fallback_enabled: checked === true,
                            })
                          }
                        />
                        <span>Enable voice fallback</span>
                      </label>
                    </div>
                  </div>
                ) : (
                  <div className="text-xs text-muted-foreground">
                    Select a brand to inspect or edit its rules.
                  </div>
                )}
              </div>
            </ScrollArea>
          </div>
        )}

        <DialogFooter className="mx-0 mb-0 border-t border-border bg-card px-5 py-3">
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={handleSave}
            disabled={saving || !draft}
            className="bg-ops text-white hover:bg-ops-dark"
          >
            {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Save brand rules
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
