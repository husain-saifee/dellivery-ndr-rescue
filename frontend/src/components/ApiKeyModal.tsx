import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ArrowUpRight, Eye, EyeOff, KeyRound, Lock, X } from "lucide-react";

interface ApiKeyModalProps {
  open: boolean;
  currentKey: string;
  onSave: (key: string) => void;
  onClear: () => void;
  onClose: () => void;
}

export function ApiKeyModal({
  open,
  currentKey,
  onSave,
  onClear,
  onClose,
}: ApiKeyModalProps) {
  const [draft, setDraft] = useState(currentKey);
  const [showKey, setShowKey] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setDraft(currentKey);
    setShowKey(false);
    setError(null);
    const timer = window.setTimeout(() => inputRef.current?.focus(), 30);
    return () => window.clearTimeout(timer);
  }, [open, currentKey]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const trimmed = draft.trim();
  const unusualPrefix =
    trimmed.length >= 12 &&
    !trimmed.startsWith("AIza") &&
    !trimmed.startsWith("AQ.");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!trimmed) {
      setError("Paste a Gemini API key, or continue in Tier-1 mode.");
      return;
    }
    if (/\s/.test(trimmed)) {
      setError("API keys cannot contain spaces or line breaks.");
      return;
    }
    if (trimmed.length < 12) {
      setError("That key looks too short. Paste the full Gemini API key.");
      return;
    }
    onSave(trimmed);
    onClose();
  };

  const handleClear = () => {
    onClear();
    onClose();
  };

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          key="apikey-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
          onClick={onClose}
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#0a221a]/38 px-4 backdrop-blur-[6px]"
        >
          <motion.div
            key="apikey-sheet"
            role="dialog"
            aria-modal="true"
            aria-labelledby="apikey-dialog-title"
            initial={{ opacity: 0, scale: 0.96, y: 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 8 }}
            transition={{ type: "spring", stiffness: 460, damping: 34 }}
            onClick={(e) => e.stopPropagation()}
            className="liquid-glass-strong relative w-full max-w-[440px] overflow-hidden rounded-[22px] p-6 text-canopy"
          >
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-start gap-3">
                <span
                  aria-hidden="true"
                  className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-canopy text-marigold-bright shadow-xs"
                >
                  <KeyRound className="h-4 w-4" strokeWidth={1.75} />
                </span>
                <div>
                  <h2
                    id="apikey-dialog-title"
                    className="font-display text-[19px] font-bold leading-tight tracking-[-0.02em] text-canopy"
                  >
                    Connect Gemini key
                  </h2>
                  <p className="mt-1 text-[13.5px] leading-[1.45] text-ink-secondary">
                    No server key is set. Add one for hard multi-turn replies,
                    or keep using built-in Tier-1 mode.
                  </p>
                </div>
              </div>

              <button
                type="button"
                onClick={onClose}
                aria-label="Close dialog"
                className="press-tactile -mr-1 -mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-muted-foreground hover:bg-canopy/8 hover:text-canopy focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
              >
                <X className="h-4 w-4" strokeWidth={1.75} />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="mt-5 space-y-4">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <label
                    htmlFor="gemini-session-key"
                    className="text-[12.5px] font-semibold text-canopy"
                  >
                    Gemini API key
                  </label>
                  <a
                    href="https://aistudio.google.com/apikey"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-0.5 text-[12px] font-medium text-rescue hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
                  >
                    Get a key
                    <ArrowUpRight className="h-3 w-3" strokeWidth={1.75} />
                  </a>
                </div>

                <div className="relative mt-1.5">
                  <input
                    ref={inputRef}
                    id="gemini-session-key"
                    type={showKey ? "text" : "password"}
                    value={draft}
                    onChange={(e) => {
                      setDraft(e.target.value);
                      if (error) setError(null);
                    }}
                    placeholder="Paste your AIza… or AQ.… key"
                    autoComplete="off"
                    spellCheck={false}
                    aria-invalid={Boolean(error)}
                    aria-describedby={
                      error ? "apikey-error" : "apikey-privacy-note"
                    }
                    className="h-11 w-full rounded-xl border border-canopy/18 bg-white/90 pl-3.5 pr-11 font-mono text-[13px] text-canopy placeholder:font-sans placeholder:text-muted-foreground/80 focus:border-canopy focus:bg-white focus:outline-none focus:ring-2 focus:ring-marigold/45 focus-visible:outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => setShowKey((s) => !s)}
                    aria-label={showKey ? "Hide API key" : "Show API key"}
                    className="press-tactile absolute right-1.5 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-lg text-muted-foreground hover:bg-canopy/8 hover:text-canopy focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
                  >
                    {showKey ? (
                      <EyeOff className="h-4 w-4" strokeWidth={1.75} />
                    ) : (
                      <Eye className="h-4 w-4" strokeWidth={1.75} />
                    )}
                  </button>
                </div>

                {error ? (
                  <p
                    id="apikey-error"
                    role="alert"
                    className="mt-1.5 text-[12px] font-medium text-crimson"
                  >
                    {error}
                  </p>
                ) : unusualPrefix ? (
                  <p className="mt-1.5 text-[12px] text-amberwarn">
                    Google AI keys usually start with AIza or AQ. You can still
                    save if yours uses a newer format.
                  </p>
                ) : null}
              </div>

              <div
                id="apikey-privacy-note"
                className="flex items-start gap-2.5 rounded-xl bg-canopy/[0.045] px-3 py-2.5 text-[12px] leading-[1.45] text-ink-secondary"
              >
                <Lock
                  aria-hidden="true"
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 text-canopy/75"
                  strokeWidth={1.75}
                />
                <span>
                  Stored only in this browser tab. Sent per request over{" "}
                  <span className="whitespace-nowrap font-mono text-[11px]">
                    X-Gemini-Api-Key
                  </span>{" "}
                  and never saved to the server or database.
                </span>
              </div>

              <div className="flex items-center justify-between gap-2 pt-1">
                {currentKey ? (
                  <button
                    type="button"
                    onClick={handleClear}
                    className="press-tactile whitespace-nowrap rounded-xl px-3 py-2 text-[13px] font-medium text-crimson hover:bg-crimson-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
                  >
                    Clear key
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={onClose}
                    className="press-tactile whitespace-nowrap rounded-xl px-3 py-2 text-[13px] font-medium text-ink-secondary hover:bg-canopy/8 hover:text-canopy focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-marigold"
                  >
                    Use Tier-1 mode
                  </button>
                )}

                <button
                  type="submit"
                  className="btn-sheen inline-flex h-10 items-center whitespace-nowrap rounded-xl bg-marigold-bright px-4 text-[13.5px] font-semibold text-canopy-ink shadow-xs hover:bg-[#f7bd5c] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-canopy"
                >
                  {currentKey ? "Update key" : "Use key"}
                </button>
              </div>
            </form>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
