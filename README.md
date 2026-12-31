# BriefReady

> "BriefReady helps freelancers discover what they are about to promise before they promise it." — Team Kanyarasi, PES University

BriefReady turns informal client messages into an evidence-audited brief, a deliverables checklist, and at most 5 client questions.

## Monorepo Structure

- `backend/` — FastAPI backend, SQLAlchemy async + Alembic, NLI & LLM pipeline
- `frontend/` — Next.js App Router, TypeScript (strict), Tailwind CSS
- `shared/` — Shared scoping dimension definitions
- `eval/` — Golden thread fixtures and evaluation harness
- `docs/` — Documentation
- `SPEC.md` — Authoritative master specification
- `PROGRESS.md` — Phase-by-phase progress log

## Quick Start

1. Copy environment variables:
   ```bash
   cp .env.example .env
   ```
2. Install dependencies:
   ```bash
   cd backend && uv sync --frozen
   cd ../frontend && npm ci
   ```
3. Run everything (PostgreSQL + backend via Docker Compose, plus frontend dev server):
   ```bash
   make run
   ```
   - Backend health: `http://localhost:8000/health`
   - Frontend: `http://localhost:3000`

## Commands

- **Run**: `make run`
- **Test**: `make test`
- **Lint**: `make lint`
- **Type check**: `make typecheck`
- **Build**: `make build`
