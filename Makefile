.PHONY: run test lint typecheck build

run:
	@echo "Starting Postgres + backend via docker compose, and frontend dev server..."
	docker compose up -d postgres backend
	cd frontend && npm run dev

test:
	cd backend && uv run pytest
	cd frontend && npm test

lint:
	cd backend && uv run ruff check .
	cd frontend && npm run lint

typecheck:
	cd backend && uv run mypy app tests
	cd frontend && npm run typecheck

build:
	cd frontend && npm run build
