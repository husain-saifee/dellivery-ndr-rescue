import { useCallback, useEffect, useState } from "react";
import { Check, Loader2 } from "lucide-react";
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
  { value: "en", label: "English" },
  { value: "hinglish", label: "Hinglish" },
  { value: "hi", label: "Hindi (Devanagari)" },
  { value: "ta", label: "Tamil" },
];

const TONES: { value: BrandTone; label: string; hint: string }[] = [
  { value: "friendly", label: "Friendly", hint: "Warm D2C voice" },
  { value: "formal", label: "Formal", hint: "Polite & structured" },
  { value: "concise", label: "Concise", hint: "Short & direct" },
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

  const loadBrands = useCallback(() => {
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
          setSelectedId((prev) => {
            const current = sorted.find((b) => b.brand_id === prev) ?? sorted[0];
            setDraft({ ...current });
            return current.brand_id;
          });
        } else {
          setDraft(null);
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
  }, []);

  useEffect(() => {
    if (!open) return;
    return loadBrands();
  }, [open, loadBrands]);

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
      setSavedNotice("Saved");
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
      <DialogContent className="flex max-h-[88vh] flex-col gap-0 overflow-hidden rounded-xl border-border p-0 shadow-float sm:max-w-2xl">
        <DialogHeader className="border-b border-border px-6 py-4 pr-12">
          <DialogTitle className="text-base font-semibold text-foreground">
            Brand rules
          </DialogTitle>
          <DialogDescription className="text-[13px] text-muted-foreground">
            Control tone, allowed actions, languages, and voice fallback per
            brand.
          </DialogDescription>
        </DialogHeader>

        {loading ? (
          <div className="grid min-h-[340px] flex-1 grid-cols-1 divide-y divide-border md:grid-cols-[200px_1fr] md:divide-x md:divide-y-0">
            <div className="space-y-2 bg-background p-3">
              {Array.from({ length: 6 }).map((_, idx) => (
                <div key={idx} className="h-8 w-full skeleton-shimmer" />
              ))}
            </div>
            <div className="space-y-6 p-6">
              <div className="h-5 w-36 skeleton-shimmer" />
              <div className="grid grid-cols-3 gap-2">
                <div className="h-14 skeleton-shimmer" />
                <div className="h-14 skeleton-shimmer" />
                <div className="h-14 skeleton-shimmer" />
              </div>
              <div className="space-y-3">
                <div className="h-5 w-48 skeleton-shimmer" />
                <div className="h-5 w-44 skeleton-shimmer" />
                <div className="h-5 w-40 skeleton-shimmer" />
              </div>
            </div>
          </div>
        ) : (
          <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-border md:grid-cols-[200px_1fr] md:divide-x md:divide-y-0">
            <ScrollArea className="max-h-48 bg-background md:max-h-[58vh]">
              <ul className="space-y-0.5 p-2">
                {brands.length === 0 ? (
                  <li className="p-3 text-xs text-muted-foreground">
                    Seed the sandbox first to configure brands.
                  </li>
                ) : (
                  brands.map((b) => {
                    const active = b.brand_id === selectedId;
                    return (
                      <li key={b.brand_id}>
                        <button
                          type="button"
                          onClick={() => selectBrand(b)}
                          className={`press-tactile flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-[13px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                            active
                              ? "bg-card font-semibold text-ops shadow-xs"
                              : "text-ink-secondary hover:bg-card/70 hover:text-foreground"
                          }`}
                        >
                          <span className="truncate">{b.name}</span>
                        </button>
                      </li>
                    );
                  })
                )}
              </ul>
            </ScrollArea>

            <ScrollArea className="max-h-[58vh]">
              <div className="p-6">
                {error && (
                  <div
                    role="alert"
                    className="mb-4 flex items-center justify-between gap-2 rounded-lg bg-crimson-soft px-3 py-2 text-xs text-crimson"
                  >
                    <span>{error}</span>
                    {!draft && (
                      <button
                        type="button"
                        onClick={loadBrands}
                        className="font-medium underline"
                      >
                        Retry
                      </button>
                    )}
                  </div>
                )}

                {draft ? (
                  <div className="motion-enter space-y-6">
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <h3 className="text-[15px] font-semibold text-foreground">
                          {draft.name}
                        </h3>
                        <p className="text-xs text-muted-foreground">
                          Reschedule up to {draft.max_reschedule_days}{" "}
                          {draft.max_reschedule_days === 1 ? "day" : "days"}{" "}
                          ahead
                        </p>
                      </div>
                      {savedNotice && (
                        <span className="inline-flex items-center gap-1 text-xs font-medium text-rescue">
                          <Check className="h-3.5 w-3.5" strokeWidth={2} />
                          {savedNotice}
                        </span>
                      )}
                    </div>

                    <div>
                      <Label className="text-xs font-medium text-muted-foreground">
                        Tone
                      </Label>
                      <div className="mt-2 grid grid-cols-3 gap-2">
                        {TONES.map((t) => (
                          <button
                            key={t.value}
                            type="button"
                            onClick={() =>
                              setDraft({ ...draft, tone: t.value })
                            }
                            className={`press-tactile rounded-lg border px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                              draft.tone === t.value
                                ? "border-ops bg-ops-soft text-ops-dark"
                                : "border-border bg-card text-foreground hover:bg-background"
                            }`}
                          >
                            <div className="text-[13px] font-semibold">
                              {t.label}
                            </div>
                            <div className="mt-0.5 text-[11px] text-muted-foreground">
                              {t.hint}
                            </div>
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
                      <div>
                        <Label className="text-xs font-medium text-muted-foreground">
                          Allowed actions
                        </Label>
                        <div className="mt-2 space-y-1">
                          {ALL_ACTIONS.map((a) => {
                            const checked = draft.allowed_actions.includes(
                              a.value
                            );
                            const id = `action-${a.value}`;
                            return (
                              <label
                                key={a.value}
                                htmlFor={id}
                                className="flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-1.5 text-[13px] transition-colors hover:bg-background"
                              >
                                <Checkbox
                                  id={id}
                                  checked={checked}
                                  onCheckedChange={() => toggleAction(a.value)}
                                />
                                <span className="text-foreground">
                                  {a.label}
                                </span>
                              </label>
                            );
                          })}
                        </div>
                      </div>

                      <div>
                        <Label className="text-xs font-medium text-muted-foreground">
                          Languages
                        </Label>
                        <div className="mt-2 space-y-1">
                          {ALL_LANGUAGES.map((l) => {
                            const checked = draft.languages.includes(l.value);
                            const id = `lang-${l.value}`;
                            return (
                              <label
                                key={l.value}
                                htmlFor={id}
                                className="flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-1.5 text-[13px] transition-colors hover:bg-background"
                              >
                                <Checkbox
                                  id={id}
                                  checked={checked}
                                  onCheckedChange={() =>
                                    toggleLanguage(l.value)
                                  }
                                />
                                <span className="text-foreground">
                                  {l.label}
                                </span>
                              </label>
                            );
                          })}
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-t border-border pt-4">
                      <div className="flex items-center gap-2">
                        <Label
                          htmlFor="max-reschedule-days"
                          className="whitespace-nowrap text-[13px] text-foreground"
                        >
                          Max days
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
                            className="h-8 w-24 text-xs"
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
                        className="flex cursor-pointer items-center gap-2 text-[13px] text-foreground"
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
                        Prepaid switch
                      </label>

                      <label
                        htmlFor="enable-voice-fallback"
                        className="flex cursor-pointer items-center gap-2 text-[13px] text-foreground"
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
                        Voice fallback
                      </label>
                    </div>
                  </div>
                ) : null}
              </div>
            </ScrollArea>
          </div>
        )}

        <DialogFooter className="mx-0 mb-0 border-t border-border bg-card px-6 py-3">
          <Button type="button" variant="ghost" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={handleSave}
            disabled={saving || !draft}
            className="bg-ops text-white hover:bg-ops-dark"
          >
            {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Save changes
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
