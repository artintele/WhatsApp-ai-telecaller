# Convenience targets for local (MOCK) development.

.PHONY: dev run test

# One-command local run: bootstrap (venv, deps, .env, build console) then launch at :8000.
dev:
	bash scripts/dev.sh

# Launch without rebuilding the frontend (faster restarts).
run:
	bash scripts/dev.sh --no-build

# Full test suite (MOCK, no external services).
test:
	PYTHONPATH=. ./.venv/bin/python -m pytest tests/ -q
