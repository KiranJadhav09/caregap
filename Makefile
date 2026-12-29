.DEFAULT_GOAL := help
.PHONY: help setup data test lint run eval-dev eval-test eval-test2
help: ## List commands
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'
setup: ## Install packages
	uv sync
data: ## Download 85 MB of synthetic records and load them
	uv run python -m caregap.load
test: ## Run the tests
	uv run pytest
lint: ## Check code style
	uv run ruff check .
	uv run ruff format --check .
run: ## Start the service at http://localhost:8180
	@test -f .env || cp .env.example .env
	uv run --env-file .env uvicorn caregap.app:app --port 8180
eval-dev: ## Score the practice questions. Needs `ollama serve`
	uv run python -m caregap.evals dev
eval-test: ## Score the held-back questions. Needs `ollama serve`
	uv run python -m caregap.evals test
eval-test2: ## Score the second set of held-back questions. Needs `ollama serve`
	uv run python -m caregap.evals test2
