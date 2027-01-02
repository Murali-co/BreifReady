# BriefReady

**Evidence-audited project scoping that catches vague promises, client duties, and scope contradictions before you quote.**  
*Built by Team Kanyarasi, PES University*

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Vercel-black?style=flat-square&logo=vercel)](https://breif-ready-seven.vercel.app/)
[![Backend](https://img.shields.io/badge/API-FastAPI%20%2B%20PostgreSQL%2016-009688?style=flat-square)](backend/app/main.py)
[![Verification](https://img.shields.io/badge/Verification-ONNX%20NLI%20%2B%20Rules-4F46E5?style=flat-square)](backend/app/pipeline/verifier.py)
[![Frontend](https://img.shields.io/badge/Frontend-Next.js%2016%20%2B%20TypeScript-111827?style=flat-square)](frontend/package.json)

**Live Frontend:** https://breif-ready-seven.vercel.app/

![BriefReady Audited Claims and Source Highlighting](docs/screenshots/02-audit-highlights.png)

---

## Problem and Solution

Freelancers and small agencies lose margin when informal client messages (*"modern design"*, *"simple dashboard"*, *"launch ASAP"*) are summarized into fixed deliverables. Later, when the client reverses an earlier rule (*"Actually, let's let managers refund paid orders"*), teams miss the contradiction until mid-build.

BriefReady turns raw client messages into:
- An **evidence-anchored brief** where every `Confirmed` deliverable, `Confirmed • Exclusion`, and `Confirmed • Client Duty` links to exact UTF-32 code-point offsets in an immutable message.
- An explicit **To Be Confirmed** list for vague, unverified, or missing items.
- **At most 5 ranked clarification questions** scored deterministically by scope impact, risk, and effort.
- **Multi-turn contradiction detection** that blocks baseline approval (`409`) until conflicts are resolved and previewed across 8 engineering areas.

---

## Try It in 2 Minutes

Open the [live app](https://breif-ready-seven.vercel.app/) (or run locally below) and paste this 4-turn thread:

1. **M1 — Initial Message**
   > `We need a modern online store with a simple admin dashboard and hosted checkout, built quickly. Show paid orders. No customer accounts. We'll send product photos. Launch ASAP.`
   - **Audit:** `online store`, `hosted checkout`, and `Show paid orders` are separated from `No customer accounts` (Exclusion), `product photos` (Client Duty), and vague terms (`modern`, `simple`, `quickly`, `ASAP`).
   - **Divergence & Questions:** Generates Minimal (`A`), Intermediate (`B`), and Comprehensive (`C`) dashboard scenarios (never copying hypotheses into the brief) and `<= 5` ranked questions.

2. **M2 — Follow-Up & Approve `v1`**
   > `View only for paid orders. No refunds in the dashboard. Use Stripe Checkout. Launch by 8 May 2027.`
   - Confirms `Stripe Checkout`, view-only orders, `No refunds in the dashboard`, and flags `8 May 2027` for feasibility review. Click **Approve Baseline** to lock **v1**.

3. **M3 — Contradiction**
   > `Actually, let's let managers refund paid orders from the dashboard.`
   - Flags `Unclear • Conflict Flagged` showing both `No refunds in the dashboard.` and `Actually, let's let managers refund paid orders from the dashboard.` side by side, and blocks approval (`409`).

4. **M4 — Resolution, 8-Area Impact & Approve `v2`**
   > `Replace the earlier rule. Managers can issue full refunds. Everyone else can only view.`
   - Produces the **8-area Scope Change Impact Preview** (`Frontend`, `Backend`, `Database`, `Permissions/Security`, `External Dependencies`, `Testing`, `Delivery Commitments`, `Existing Project Scope`). Approving **v2** retires only the refund exclusion while preserving `No customer accounts` and `Stripe Checkout`.

---

## Features

### 1. Paste, Privacy Consent & Local PII Redaction
First use presents a data consent notice and a client-side PII redaction helper (emails, phone numbers, and user-picked names) that scrubs text in the browser before it leaves the client.

![Paste and Redact Screen](docs/screenshots/01-paste.png)

### 2. Source-Anchored Audit & Overlapping Highlights
Claims are grouped by status (`Confirmed`, `Confirmed • Exclusion`, `Confirmed • Client Duty`, `Unclear`, `Missing`, and `Blocked Suggestions`). Clicking **Locate evidence** scrolls to and highlights the exact UTF-32 code-point span in the immutable message pane.

![Claim Audit with Highlights](docs/screenshots/02-audit-highlights.png)

### 3. Isolated Scope Divergence (`A / B / C`)
Ambiguous topics generate three implementation tiers (**Minimal**, **Intermediate**, **Comprehensive**). Scenarios are stored in a separate `hypotheses` table, actively checked against verified exclusions, and blocked by server assertions from entering briefs, checklists, or approved baselines.

![Scope Divergence Scenarios](docs/screenshots/03-scope-scenarios.png)

### 4. Deterministic Question Ranker (`<= 5` Questions)
Gemini only writes plain-English wording; Python deterministically scores `(disagreement × impact × risk) / (effort + ε)`, suppresses redundant sub-questions, forces active conflicts to rank 1, and caps output at 5 questions.

![Ranked Client Questions](docs/screenshots/04-ranked-questions.png)

### 5. Dual-Layer Contradiction Detection
Every client reply is checked against all earlier rules using both local NLI + stem/typo-tolerant rules and an independent Gemini conflict check. Conflicts block approval until explicitly resolved. *(Captured locally with `ENABLE_NLI=true`, `LLM_MODE=replay`.)*

![Conflict Flagged Side by Side](docs/screenshots/05-conflict-flag.png)

### 6. 8-Area Impact Preview & Read-Only Simulator
Resolving a conflict generates an 8-area impact preview marked **Proposed** until a human clicks Approve. A deterministic **Answer Simulator** previews scope changes with `0` LLM calls and `0` DB writes. *(Captured locally with `ENABLE_NLI=true`, `LLM_MODE=replay`.)*

![8-Area Scope Change Impact Preview](docs/screenshots/06-impact-preview.png)

### 7. Readiness Assessment, Exports & Approval Gate
Separates **Verification Coverage** from **Unresolved Uncertainty** (`Hold Estimate • N Blockers`), provides separate **Copy Brief**, **Copy Checklist**, and **Copy Questions** buttons, and requires explicit review checkboxes before locking an immutable baseline.

![Baseline Approval and Readiness](docs/screenshots/07-approval.png)

### 8. Immutable Version History & Visual Diff (`v1 → v2`)
PostgreSQL triggers prevent `UPDATE` or `DELETE` on `messages` and `versions`. Revisions create a new baseline (`v2`) and show `+ Added`, `− Retired / Removed`, and `Δ Changed` claims. *(Captured locally with `ENABLE_NLI=true`, `LLM_MODE=replay`.)*

![Version History and Diff](docs/screenshots/08-version-diff.png)

### 9. Responsive Mobile Layout (`360px`) & Accessibility
All 5 workflow tabs support keyboard navigation, `aria-live` announcements, visible focus rings, light/dark themes, and `360px` mobile viewports. *(Captured locally with `ENABLE_NLI=true`, `LLM_MODE=replay`.)*

![Mobile 360px Workspace](docs/screenshots/09-mobile.png)

---

## User Workflow

```mermaid
flowchart LR
    A["1. Paste Message (M1)<br/>Optional Local PII Redact"] --> B["2. Audit<br/>Confirmed, Exclusions, Unclear, Missing"]
    B --> C["3. Divergence & Questions<br/>A/B/C Tiers + <=5 Ranked Questions"]
    C --> D["4. Reply / Simulate<br/>M2..M4, Conflict Check, 8-Area Impact"]
    D -->|Active conflict| D
    D -->|No open conflicts| E["5. Approve<br/>Lock Immutable Baseline v1 -> v2"]
```

---

## System Architecture

```mermaid
flowchart TD
    UI["Next.js 16 Frontend<br/>(5-Tab Workspace, Code-Point Highlights, PII Redact)"]
    API["FastAPI Backend<br/>(Token Auth, Rate Limit, Resumable Stages)"]
    NORM["Normalizer<br/>(NFC Unicode, Code-Point Spans <= 8,000 chars)"]
    LLM["Unified LLM Client<br/>(Gemini Primary/Fallback, 6-Call Budget)"]
    GATE["Verification Gate<br/>(Provenance + Rules + ONNX NLI DeBERTa-v3-small)"]
    DIV["Divergence & Ranker<br/>(Isolated A/B/C Tiers + Deterministic Top-5)"]
    MT["Multi-Turn & Versioning<br/>(Typo-Tolerant Conflict Check, 8-Area Impact, Diff)"]
    DB[("PostgreSQL 16 / Neon<br/>11 Tables + Immutability Triggers")]

    UI -->|HTTPS + X-Project-Token| API
    API --> NORM --> LLM
    LLM <-->|Structured JSON| GATE
    GATE --> DIV
    API --> MT
    API <--> DB
```

---

## Verification Gate Explained

Every extracted candidate passes through three deterministic stages in [`backend/app/pipeline/verifier.py`](backend/app/pipeline/verifier.py) before it can be marked `Confirmed`:

1. **Provenance:** Quote must match an exact UTF-32 code-point substring inside the immutable message (`resolve_quote_offsets`).
2. **Deterministic Rules:**
   - **Negation rule:** Positive claims cited against a negated clause are rejected and split into `Confirmed • Exclusion`.
   - **Owner rule:** First-person client commitments (`"We'll send..."`) are reclassified as `Confirmed • Client Duty`.
   - **Vague / relative-date / underspecified rule:** Terms like `modern`, `ASAP`, `next week`, or generic requests (`"I need an app for my business"`) are forced to `Unclear`.
3. **Local ONNX NLI (`cross-encoder/nli-deberta-v3-small`):**
   - Scores `(normalized_premise, declarative_hypothesis)`. Requires `entailment >= 0.55` to become `Confirmed`. Contradictions or ungrounded specifics are rejected into `blocked_suggestions`.
   - If `ENABLE_NLI=false` or the ONNX model is unavailable, **nothing is marked `Confirmed`** — all claims stay `Unclear` with `reason="Unverified: NLI model unavailable."` and `is_verified_live=False`.

**Worked Negation Example:**
- Input sentence: `"Show paid orders. No customer accounts."`
- If the extractor proposes a positive claim `"Customer accounts"` citing `"No customer accounts."`:
  1. Provenance resolves `"No customer accounts."` (`[19:40]`).
  2. Negation rule detects `"No"` in the clause while the proposed claim is positive → **rejects** `"Customer accounts"` into `blocked_suggestions`.
  3. Automatically derives `"No customer accounts"` with `subtype="Confirmed • Exclusion"` and runs NLI against `"The client excludes customer accounts."` → **entailment** → stored as `Confirmed • Exclusion`.

---

## Request Lifecycle

```mermaid
sequenceDiagram
    actor User
    participant FE as Next.js UI
    participant API as FastAPI
    participant DB as PostgreSQL
    participant LLM as Gemini API
    participant NLI as ONNX NLI Gate

    User->>FE: Paste M1 & Click Analyze
    FE->>API: POST /projects (get id + X-Project-Token)
    FE->>API: POST /projects/{id}/analyze
    API->>DB: Save M1 message first (committed)
    API->>LLM: Stage 1: Extraction (structured JSON)
    LLM-->>API: Candidate claims (<= 40)
    API->>NLI: Verify provenance, rules & NLI entailment
    NLI-->>API: Confirmed / Exclusion / Duty / Unclear / Blocked
    API->>LLM: Stage 2: Divergence + Question Wording
    LLM-->>API: A/B/C scenarios + priority ratings + wording
    API->>API: Deterministic ranker (suppress & cap <= 5)
    API->>DB: Commit claims, evidence, hypotheses, questions
    API-->>FE: Workspace JSON (Hold Estimate + Blockers)
```

---

## Database Schema

BriefReady uses 11 PostgreSQL tables ([`backend/app/db/models.py`](backend/app/db/models.py)) with `ON DELETE CASCADE` from `projects`, offset check constraints (`end > start >= 0`), `llm_calls <= 6` budget constraint, and PostgreSQL triggers blocking `UPDATE`/`DELETE` on `messages` and `versions`.

```mermaid
erDiagram
    projects ||--o{ messages : has
    projects ||--o{ analysis_runs : runs
    projects ||--o{ claims : owns
    projects ||--o{ blocked_suggestions : logs
    projects ||--o{ hypotheses : isolates
    projects ||--o{ questions : ranks
    projects ||--o{ conflicts : flags
    projects ||--o{ versions : locks
    projects ||--o{ audit_log : records
    claims ||--o{ evidence : anchored_by
    messages ||--o{ evidence : cited_in
```

<details>
<summary>All 11 tables and key constraints</summary>

| Table | Purpose | Key Constraints / Triggers |
| :--- | :--- | :--- |
| `projects` | Scoped project container | `access_token_hash` indexed; `expires_at` |
| `messages` | Immutable client/freelancer turns | `UNIQUE(project_id, turn_number)`; DB trigger blocks `UPDATE`/`DELETE` |
| `analysis_runs` | Per-run telemetry & resumable stage state | `llm_calls BETWEEN 0 AND 6`; `mode IN ('live','replay','off')` |
| `claims` | Audited scope items (`Confirmed`/`Unclear`/`Missing`) | `classification`, `subtype`, `nli_score` checks |
| `evidence` | Exact UTF-32 offsets (`start`, `end`, `full_clause`) | `start >= 0 AND end > start` |
| `blocked_suggestions` | Rejected overreach / negation-mismatch claims | Cascade delete |
| `hypotheses` | Isolated `Minimal`/`Intermediate`/`Comprehensive` JSONB | Never joined into `versions.snapshot` |
| `questions` | Ranked clarification questions (`<= 5` open) | `rank >= 1`, `score >= 0` |
| `conflicts` | Pairs `evidence_a_id` and `evidence_b_id` | `evidence_a_id <> evidence_b_id` |
| `versions` | Immutable approved snapshots (`v1`, `v2`...) | `UNIQUE(project_id, number)`; DB trigger blocks `UPDATE`/`DELETE` |
| `audit_log` | Append-only audit trail (approvals, proposals, uncertain flags) | Indexed `(project_id, created_at)` |

</details>

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.11+, FastAPI, Uvicorn, SQLAlchemy 2 (asyncpg), Alembic, Pydantic v2 |
| **Verification & NLP** | `onnxruntime` (`cross-encoder/nli-deberta-v3-small`, `quint8` 165 MB ONNX), `tokenizers`, `numpy` |
| **LLM** | `google-genai` (`gemini-3.5-flash-lite` / `gemini-3.1-flash-lite`, max 6 calls/run) |
| **Frontend** | Next.js 16, React 19, TypeScript (strict), Tailwind CSS v4, Framer Motion, Lucide React |
| **Database** | PostgreSQL 16 (local Docker or Neon with `?ssl=require`) |
| **Testing & CI** | `pytest`, `ruff`, `mypy` (strict), ESLint, `tsc --noEmit`, `node --test`, Playwright + `@axe-core/playwright` |

---

## Monorepo Structure

```text
.
├── backend/                  # FastAPI service, Alembic migrations, verification & pipeline engine
│   ├── app/
│   │   ├── api/              # Auth, rate limiting, error handlers, project/analyze/reply/approve routes
│   │   ├── db/               # SQLAlchemy 2 models, async session, base
│   │   ├── llm/              # Unified Gemini client, 6-call CallBudget, ReplayStore
│   │   └── pipeline/         # Normalizer, Extractor, Verifier, NLI, Divergence, Ranker, Multi-turn
│   ├── alembic/              # Migrations (0001 initial schema + triggers, 0002 6-call budget)
│   ├── scripts/              # download_nli_model.py (quint8/fp32), export_openapi.py
│   └── tests/                # 76 pytest tests (DB immutability, real NLI, resilience, multi-turn)
├── frontend/                 # Next.js 16 App Router UI, TypeScript API client, Playwright + axe tests
├── shared/                   # Canonical 13 scoping dimensions & OpenAPI schema (shared/openapi.json)
├── eval/                     # FreelanceScopeBench schema, 6 drafted dev threads, replay fixtures, E1-E6 runner
├── docs/                     # Architecture notes & README screenshots (docs/screenshots/)
├── docker-compose.yml        # PostgreSQL 16 + FastAPI backend
├── .env.example              # Environment variable template
└── Makefile                  # Unified run, test, lint, typecheck, build, eval commands
```

---

## Local Setup & Deployment

### Prerequisites
- Python 3.11+ & [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ & `npm`
- Docker & Docker Compose (or a Neon PostgreSQL URL)

### Setup
```bash
cp .env.example .env
# In .env, set GEMINI_API_KEY=... and LLM_MODE=live (or keep LLM_MODE=replay for offline testing)

cd backend
uv sync --frozen
uv run python scripts/download_nli_model.py   # Downloads 165 MB quint8 ONNX NLI model

cd ../frontend
npm ci

# Start Postgres + run migrations
cd ..
docker compose up -d postgres
cd backend && uv run alembic upgrade head

# Run backend (port 8000) and frontend (port 3000)
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
# In another terminal:
cd frontend && npm run dev
```

<details>
<summary>Environment variables & 512 MB Render deployment notes</summary>

| Variable | Default / Example | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | *(required for `live`)* | Google AI Studio API key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Primary structured-output model |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.1-flash-lite` | Automatic fallback model |
| `LLM_MODE` | `off` (`live \| replay \| off`) | Controls live Gemini calls vs replay fixtures |
| `DATABASE_URL` | `postgresql+asyncpg://...` | Async Postgres URL (Neon uses `?ssl=require`) |
| `FRONTEND_ORIGIN` | `http://localhost:3000` | Comma-separated CORS allowlist |
| `NLI_MODEL_PATH` | `./models/nli-deberta-v3-small-onnx` | Directory containing ONNX weights + tokenizer |
| `ENABLE_NLI` | `true` | Set `false` on 512 MB hosts (e.g. Render free tier) |
| `RATE_LIMIT_PER_MINUTE` | `120` | Per-IP sliding-window limit |
| `MAX_REQUEST_BYTES` | `65536` | Request body size limit |
| `PROJECT_TOKEN_TTL_DAYS` | `30` | Project secret token lifetime |

**Render 512 MB note:** Loading the `quint8` ONNX NLI model + tokenizer reaches `740.1 MB` peak RSS during `/analyze`. Setting `ENABLE_NLI=false` keeps peak `/analyze` RSS at **`118.7 MB`**, and marks all claims `Unclear` (`Unverified (NLI Disabled)`) instead of `Confirmed`.

</details>

---

## API Endpoints

<details>
<summary>All 12 REST endpoints (OpenAPI schema in shared/openapi.json)</summary>

| Method & Path | Auth | Purpose |
| :--- | :--- | :--- |
| `GET /health` | Public | DB, NLI availability, Gemini key, and optional `?probe_llm=true` check |
| `POST /projects` | Public | Create project and return one-time `access_token` |
| `POST /projects/{id}/analyze` | `X-Project-Token` | Save M1 first, run resumable Normalizer → Extractor → Gate → Divergence → Ranker |
| `POST /projects/{id}/retry` | `X-Project-Token` | Resume a partial/failed run from its failed stage |
| `GET /projects/{id}` | `X-Project-Token` | Full workspace snapshot, readiness counts, proposals, audit log |
| `PATCH /projects/{id}/claims/{claim_id}` | `X-Project-Token` | Edit claim inline and re-run Verification Gate |
| `POST /projects/{id}/reply` | `X-Project-Token` | Append `M2..Mn`, map answers, run dual conflict check & 8-area preview |
| `POST /projects/{id}/simulate` | `X-Project-Token` | Deterministic read-only what-if simulation (`0` LLM calls, `0` DB writes) |
| `POST /projects/{id}/approve` | `X-Project-Token` | Lock immutable baseline `v1`/`v2` (blocked `409` on active/uncertain conflicts) |
| `GET /projects/{id}/diff/{v1}/{v2}` | `X-Project-Token` | Diff added, retired/removed, and changed claims between versions |
| `GET /projects/{id}/questions/text` | `X-Project-Token` | Plain-text ranked questions (`<= 5`) |
| `DELETE /projects/{id}` | `X-Project-Token` | Cascade-delete project and all child rows |

</details>

---

## Testing and Evaluation

```bash
make test       # Backend pytest (76 tests collected) + Frontend unit tests (8 tests)
make lint       # ruff + ESLint
make typecheck  # mypy (strict, 48 files) + tsc --noEmit
make build      # Next.js production build
make eval       # Regenerate FreelanceScopeBench E1-E6 report
cd frontend && npm run test:e2e   # Playwright M1-M4 + @axe-core/playwright (2 tests)
```

### FreelanceScopeBench (`make eval`)
Current evaluation runs on **6 drafted `dev` threads** in `LLM_MODE=replay` with the real ONNX NLI Verification Gate active (`0 / 28` test threads frozen). **Notice:** benchmark labels in `eval/bench/dev` are **AI-drafted and not yet human-reviewed** (`AI-drafted, needs human labels`).

| Metric | Raw Result |
| :--- | :--- |
| Hard-Constraint Recall (HCR) | `29 / 31 (93.5%)` |
| Claim Recall | `35 / 41 (85.4%)` |
| False-Pass Rate (Vague / Overreach) | `2 / 7 (28.6%)` |
| Evidence Span Accuracy | `36 / 38 (94.7%)` |
| Contradiction F1 | `0.6667` (`TP=2, FP=1, FN=1`) |
| Missed 8-Area Impact Areas | `0 / 16 (0.0%)` |

---

## Known Limitations

- **512 MB hosting (`ENABLE_NLI=false`):** Disabling local ONNX NLI keeps backend RAM at `118.7 MB` on free-tier hosts, but prevents claims from reaching `Confirmed` (all items remain `Unclear • Unverified`).
- **Gemini free-tier quota & upstream `503`s:** Heavy bursts can trigger Gemini `429` or `503` errors; BriefReady saves messages first and supports stage-level **Retry Failed Step**, but cannot complete live calls while daily quota is exhausted.
- **Unfrozen benchmark:** Only 6 of 12 `dev` threads are authored and carry AI-drafted labels; the 28 `test` threads are not yet human-labeled.

---

## Roadmap

- Complete human labeling of all 12 `dev` and 28 `test` threads in `FreelanceScopeBench`.
- Offload ONNX NLI inference to a lightweight remote inference endpoint so 512 MB web dynos retain full NLI verification.
- Add PDF / Markdown signed-brief export bundles alongside clipboard copy.

---

## Team

**Team Kanyarasi — PES University**
- **Bollavaram Santosh Kumar** — Team Leader, Frontend
- **Murali R** — Backend, AI/ML

---

## AI Tools Disclosure

- **Antigravity (Google DeepMind):** Coding assistant used during development for implementation, refactoring, test authoring, and documentation.
- **Google Gemini API (`google-genai`):** Runtime LLM (`gemini-3.5-flash-lite` / `gemini-3.1-flash-lite`) for structured extraction, scope divergence, conflict checking, question wording, and 8-area impact preview.
- **`cross-encoder/nli-deberta-v3-small`:** Local quantized ONNX NLI model used in the Verification Gate.
- **Benchmark Drafts:** The 6 dev threads in `eval/bench/` are marked `AI-drafted, needs human labels`.




   
