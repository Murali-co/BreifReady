.PHONY: run test lint typecheck build eval

run:
	@echo "Starting Postgres + backend via docker compose, and frontend dev server..."
	docker compose up -d postgres backend
	cd frontend && npm run dev

test:
	cd backend && uv run pytest
	cd frontend && npm test

lint:
	cd backend && uv run ruff check . ../eval
	cd frontend && npm run lint

typecheck:
	cd backend && uv run mypy app tests ../eval/metrics.py ../eval/schema.py ../eval/run_eval.py
	cd frontend && npm run typecheck

build:
	cd frontend && npm run build

eval:
	cd backend && uv run python ../eval/run_eval.py
