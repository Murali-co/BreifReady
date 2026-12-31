# BriefReady Evaluation Suite (`FreelanceScopeBench`)

Evaluation harnesses, benchmark schema, drafted dev threads, and E1–E6 metrics for BriefReady.

## Layout
- `eval/schema.py` & `eval/bench_schema.json`: Pydantic & JSON Schema for the 40-thread benchmark (`10 website`, `10 store`, `10 dashboard`, `10 api`; `12 dev` / `28 test`).
- `eval/bench/manifest.json`: 40-slot benchmark manifest enforcing domain and split quotas.
- `eval/bench/dev/*.json`: 6 drafted development threads explicitly marked `"AI-drafted, needs human labels"`. Remaining dev slots and all 28 test slots remain unpopulated until human labeling and test-split freeze.
- `eval/metrics.py` & `eval/run_eval.py`: Computes E1–E6 metrics (HCR, claim recall, false-pass rate, span accuracy, contradiction F1, questions to top decision, stale-claim leakage, unsupported promises, missed impact areas, latency, tokens, cost) with exact raw counts.

## Regenerating the Report
Run one command from the repository root:
```bash
make eval
```
This writes `eval/REPORT.md` and `eval/report.json` using the real ONNX NLI Verification Gate on the `dev` split only (frozen test threads are excluded by default and never used for tuning).
