## Summary
-

## Verification
- [ ] `python -m pytest -q`
- [ ] `python -m eval.run_eval --provider mock`
- [ ] `python -m eval.adversarial_eval --provider offline`
- [ ] `npm --prefix frontend run build`

## Safety Checklist
- [ ] No `.env`, API keys, or customer PII committed
- [ ] `STOP` opt-out, promise guard, and `AMBIGUOUS_UNRESOLVED` invariants preserved
