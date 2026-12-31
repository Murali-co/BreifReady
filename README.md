# BriefReady

**Evidence-Audited Project Scoping for Freelancers & Agencies**  
*Built by Team Kanyarasi, PES University*

> **BriefReady helps freelancers discover what they are about to promise before they promise it.**

BriefReady converts informal, ambiguous client messages into an **evidence-anchored project brief**, a **source-linked deliverables checklist**, and **at most 5 high-impact clarification questions**—backed by an **ONNX NLI Verification Gate**, deterministic **Scope Divergence** analysis, **Multi-Turn Contradiction Detection**, and **Immutable Baseline Versioning** in PostgreSQL.

---

## Why BriefReady?

Traditional scoping tools summarize client chats blindly—silently turning vague wishes (*"modern design"*, *"launch ASAP"*) into fixed deliverables and forgetting exclusions across follow-up replies. BriefReady enforces strict architectural invariants:

1. **Zero Unsupported Promises**: Every `Confirmed` deliverable, `Confirmed • Exclusion`, and `Confirmed • Client Duty` must pass a deterministic **Verification Gate** backed by an exact UTF-32 code-point substring span inside an immutable client message and natural language inference (`cross-encoder/nli-deberta-v3-small`).
2. **Ambiguity Stays Explicit**: Vague or speculative claims are classified as `Unclear` or `Missing` and listed in **To Be Confirmed**—never silently promoted to confirmed scope.
3. **Hypotheses Never Leak**: Minimal (`A`), Intermediate (`B`), and Comprehensive (`C`) scope interpretations live in isolated `hypotheses` storage and are blocked by server assertions from entering briefs, checklists, or approved baselines.
4. **Immutable Transcripts & Baselines**: PostgreSQL database triggers reject `UPDATE` or `DELETE` mutations on client `messages` and approved `versions`. Revisions create new baselines (`v1 → v2`) rather than overwriting prior sign-off.
5. **Contradictions Block Sign-Off**: Any conflicting follow-up turn (`M3`) raises `Unclear • Conflict Flagged` showing both quotes side by side and refuses baseline approval (`409`) until explicitly resolved (`M4`), generating an **8-area Scope Change Impact Preview** prior to approval.

---

## Architecture & Pipeline

```text
Client Message (M1..Mn)
   │
   ▼
[1] Normalizer              ──► NFC Unicode, code-point sentence/clause offsets (<= 8,000 chars)
   │
   ▼
[2] Structured Extractor    ──► Single Gemini call (4-call hard budget, schema-validated)
   │
   ▼
[3] Verification Gate       ──► Deterministic rules + Local ONNX NLI (DeBERTa-v3-small)
   │                              ├── Confirmed (verbatim span + NLI entailment)
   │                              ├── Confirmed • Exclusion / Confirmed • Client Duty
   │                              ├── Unclear / Missing ──► To Be Confirmed
   │                              └── Unverified / Overreach ──► Blocked Suggestions
   ▼
[4] Scope Divergence Engine ──► Minimal (A) / Intermediate (B) / Comprehensive (C) scenarios
   │                              (Exclusions actively guarded out; never copied to baseline)
   ▼
[5] Question Ranker         ──► Deterministic impact/risk/effort scoring, suppression, max 5 cap
   │
   ▼
[6] Multi-Turn & Versioning ──► Answer mapping, contradiction detection, 8-area preview, v1 → v2 diff
```

---

## Key Features

### Interactive Scoping Workspace (`frontend/`)
- **Dark-Default SaaS Interface** with soft light mode toggle, Indigo-Violet accents (`#6366F1 → #8B5CF6`), semantic status colors (**Emerald** Confirmed, **Emerald Outline** Exclusion/Client Duty, **Amber** Unclear, **Rose** Missing/Conflict), custom scrollbars, skeleton loading states, and toast notifications.
- **5-Step Workflow Progress Bar**: `Paste → Audit → Divergence & Questions → Reply / Simulate → Approve`.
- **Dual-Pane Source Highlighting**: Sticky left immutable transcript (`M1`, `M2`, `M3`…) with overlapping UTF-32 highlight spans; clicking any claim on the right highlights and smoothly scrolls to its exact source span on the left.
- **Hover Offset Inspection & Inline Editing**: Exact `@start–end` code-point offsets revealed per claim, plus inline claim re-wording that re-runs the Verification Gate (`PATCH /projects/{id}/claims/{claim_id}`).
- **Local Client-Side PII Redaction**: Strips emails, phone numbers, and user-specified names locally in the browser before submitting text to the backend.
- **Readiness, Checklist & Exports**: Verification Coverage separated from Unresolved Uncertainty, Source-Anchored Checklist, separate **Copy Brief**, **Copy Checklist**, and **Copy Questions** actions, and a native `<dialog>` baseline approval modal.
- **Read-Only Answer Simulator & Visual Version Diff**: Deterministic what-if tier/answer preview (`0` LLM calls, `0` DB writes) and `v1 → v2` snapshot comparison (`+ Added`, `− Retired`, `Δ Changed`).
- **Accessibility**: Semantic HTML landmarks, WCAG 2.5.3 matching accessible labels, `aria-live="polite"` announcements, visible `:focus-visible` outlines, and `360px` mobile support verified with `@axe-core/playwright`.

### Backend API & Data Integrity (`backend/`)
- **FastAPI + Async SQLAlchemy 2 + PostgreSQL 16 + Alembic** (`11` tables with cascade rules, offset check constraints, and immutability triggers).
- **Per-Project Secret Token Auth** (`X-Project-Token`), CORS allowlist, per-IP rate limiting, request body limits, idempotency keys, and OpenAPI schema generation (`shared/openapi.json` → TypeScript types).
- **Execution Modes (`LLM_MODE`)**:
  - `live`: Uses Google Gemini (`google-genai`) with primary + fallback models, strict 4-call budget, retry/backoff, and zero sampling parameters.
  - `replay`: Deterministic offline execution via SHA-256 content-hashed fixtures in `eval/replay/`.
  - `off`: Disables all external LLM calls while keeping local ONNX NLI verification active.

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.11, FastAPI, Uvicorn, SQLAlchemy (asyncpg), Alembic, Pydantic v2 |
| **Verification & NLP** | `onnxruntime` (CPU quantized `cross-encoder/nli-deberta-v3-small`), `tokenizers`, `huggingface-hub` |
| **LLM Integration** | `google-genai` (`gemini-3.5-flash-lite` primary, `gemini-3-flash-preview` fallback) |
| **Frontend** | Next.js 16 (App Router, Turbopack), React 19, TypeScript (strict), Tailwind CSS v4, Framer Motion, Lucide React |
| **Database & Infra** | PostgreSQL 16, Docker Compose, GitHub Actions CI |
| **Testing & Quality** | `pytest`, `ruff`, `mypy` (strict), ESLint, `tsc --noEmit`, `node --test`, Playwright + `@axe-core/playwright` |

---

## Monorepo Structure

```text
.
├── backend/                  # FastAPI app, Alembic migrations, NLI & pipeline engine, pytest suite
│   ├── app/
│   │   ├── api/              # REST endpoints & Pydantic API schemas
│   │   ├── db/               # Async SQLAlchemy models & session management
│   │   ├── llm/              # Unified structured LLM client, CallBudget, ReplayStore
│   │   └── pipeline/         # Normalizer, Extractor, Verifier, Divergence, Ranker, Multi-turn
│   ├── alembic/              # Database schema & immutability trigger migrations
│   ├── scripts/              # ONNX NLI downloader & OpenAPI exporter
│   └── tests/                # 46 backend & integration tests (against real Postgres & ONNX NLI)
├── frontend/                 # Next.js TypeScript workspace UI & Playwright E2E + axe tests
├── shared/                   # Canonical 13 scoping dimensions & OpenAPI schema
├── eval/                     # FreelanceScopeBench schema, drafted dev threads, replay fixtures, E1-E6 runner
├── docker-compose.yml        # PostgreSQL 16 + FastAPI backend services
├── .env.example              # Environment variable template
└── Makefile                  # Unified developer commands
```

---

## Quick Start

### 1. Prerequisites
- Python 3.11+ & [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ & `npm`
- Docker & Docker Compose (for PostgreSQL 16)

### 2. Configure Environment Variables
```bash
cp .env.example .env
```
Edit `.env` to choose your mode:
- **Offline Replay Mode (no API key needed):** keep `LLM_MODE=replay`.
- **Live Gemini Mode:**
  ```env
  GEMINI_API_KEY=your_gemini_api_key
  GEMINI_MODEL=gemini-3.5-flash-lite
  GEMINI_FALLBACK_MODEL=gemini-3-flash-preview
  LLM_MODE=live
  ```

### 3. Install Dependencies & Download Local ONNX NLI Model
```bash
# Backend dependencies + ONNX model (~172 MB quantized NLI model)
cd backend
uv sync --frozen
uv run python scripts/download_nli_model.py

# Frontend dependencies
cd ../frontend
npm ci
```

### 4. Start Database, Migrations & Services
```bash
# Start Postgres on port 5433
docker compose up -d postgres

# Apply database migrations
cd backend && uv run alembic upgrade head

# Terminal 1: Start FastAPI backend (http://localhost:8000)
cd backend && uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Terminal 2: Start Next.js frontend (http://localhost:3000)
cd frontend && npm run dev
```

Or run Docker Compose (`postgres` + `backend`) + frontend dev server via:
```bash
make run
```

---

## Testing, Linting & Evaluation

Run individual or full checks from the repository root:

```bash
make test       # Backend pytest (46 tests) + Frontend unit tests (4 tests)
make lint       # ruff + ESLint
make typecheck  # mypy (strict) + tsc --noEmit
make build      # Next.js production build
make eval       # Regenerate FreelanceScopeBench E1-E6 metrics report
```

Run the end-to-end Playwright M1 → M4 workflow + dark/light `@axe-core/playwright` accessibility audit:
```bash
cd frontend && npm run test:e2e
```

---

## API Overview

| Method & Path | Auth | Purpose |
| :--- | :--- | :--- |
| `GET /health` | Public | Health check, service version, and active `llm_mode` |
| `POST /projects` | Public | Create scoped project and issue one-time `access_token` |
| `POST /projects/{id}/analyze` | `X-Project-Token` | Run initial Normalizer → Extractor → NLI Gate → Divergence → Ranker |
| `GET /projects/{id}` | `X-Project-Token` | Fetch full workspace snapshot, readiness counts, proposals, and logs |
| `PATCH /projects/{id}/claims/{claim_id}` | `X-Project-Token` | Re-word a claim and re-run the Verification Gate |
| `POST /projects/{id}/reply` | `X-Project-Token` | Append follow-up turn (`M2..Mn`), map question answers, detect conflicts |
| `POST /projects/{id}/simulate` | `X-Project-Token` | Deterministic read-only answer/tier simulation (`0` LLM calls, `0` DB writes) |
| `POST /projects/{id}/approve` | `X-Project-Token` | Lock immutable baseline `v1`/`v2` (blocked `409` on active conflicts) |
| `GET /projects/{id}/diff/{v1}/{v2}` | `X-Project-Token` | Compute added, retired/removed, and changed claims across baselines |
| `GET /projects/{id}/questions/text` | `X-Project-Token` | Plain-text ranked questions export (`<= 5`) |
| `DELETE /projects/{id}` | `X-Project-Token` | Delete project and cascade all associated records |

---

## Golden Thread Demo Flow (`M1 → M4`)

1. **M1 (Initial Message)**:
   > *We need a modern online store with a simple admin dashboard and hosted checkout, built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP.*
   - **Confirmed**: `online store`, `hosted checkout`, `Show paid orders`
   - **Confirmed • Exclusion**: `No customer accounts`
   - **Confirmed • Client Duty**: `Client will send product photos`
   - **Unclear / Missing**: `modern`, `simple`, `quickly`, `ASAP`, missing sign-off
2. **M2 (Reply → Approve `v1`)**:
   > *View only for paid orders. No refunds in the dashboard. Use Stripe Checkout. Launch by 8 May 2027.*
   - Confirms Stripe Checkout, view-only orders, and `8 May 2027` date review flag; approves immutable **Baseline v1**.
3. **M3 (Conflict)**:
   > *Actually, let’s let managers refund paid orders from the dashboard.*
   - Surfaces **Unclear • Conflict Flagged** showing both quotes side by side and disables baseline approval.
4. **M4 (Resolution + Impact → Approve `v2`)**:
   > *Replace the earlier rule. Managers can issue full refunds. Everyone else can only view.*
   - Generates the **8-area Proposed Impact Preview**; human approval creates **Baseline v2** and selectively retires only `No refunds in the dashboard` while preserving `No customer accounts`, `Stripe Checkout`, and `8 May 2027`.
