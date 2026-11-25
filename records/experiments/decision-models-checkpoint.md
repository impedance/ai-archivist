# Decision-model benchmark checkpoint (2026-11-25)

**Status: BLOCKED before API calls.** The benchmark harness is ready, but this
environment has no Codiv API key. The app's current local configuration is
also manual mode with external calls disabled and no `LLM_API_KEY`. The script
therefore made **0 API calls**; there are no accuracy, latency, error-rate or
confidence measurements to report. No model results are inferred or simulated.

## Experiment design

- `scripts/bench_decisions.py` compares the existing `app.classifier` API with
  Codiv `openjev-0.1` and `laya-1.0` at `POST /v1/systemone`.
- The fixed corpus has 10 synthetic extracted-text samples, two per existing
  category ID. Every provider receives the same text and category descriptions
  from `config/categories.json`; gold labels are included in the script.
- The report captures per-sample folder choice, correctness, elapsed time,
  errors and confidence. Codiv's System One response includes calibrated
  confidence; the current generative classifier exposes no confidence, so its
  confidence is recorded as unavailable rather than estimated.
- No app pipeline or classifier behavior was changed. No source documents or
  local model weights were used.

## To run when keys/configuration are available

Set `CODIV_API_KEY` (or `TYPESAFE_API_KEY`) locally. Configure the existing
generator with `LLM_MODE=api`, `ALLOW_EXTERNAL_LLM=true`, `LLM_API_KEY`, and
its current `LLM_BASE_URL`/`LLM_MODEL` in the local environment or ignored
`.env`. Then run:

```bash
python scripts/bench_decisions.py
```

The script writes `records/experiments/decision-models-latest.json`. Its
preflight records blockers and exits before network access when configuration
is incomplete. It never writes keys to the report.

## Conditional integration proposal

No integration is justified until the measured results exist. If either
decision model improves held-out folder accuracy at useful latency, the
smallest follow-up is an opt-in adapter inside the existing `Classifier`:
keep the generative model for title, type and description, use the decision
model only for `category_id`, and leave uncertain/failed decisions in the
existing human-review flow. Choose any confidence threshold from labelled
results; do not route documents automatically based on this 10-item sample.

The request shape follows Codiv's [System One API reference](https://codiv.ai/docs/api-reference/system-one)
and [model catalog](https://codiv.ai/docs/models). This checkpoint is not an
acceptance claim for those services.
