# Developer commands. Recipes run in Bash: Git Bash on Windows, the system Bash elsewhere.
# ARGS is passed to pytest, for example: make test-commerce ARGS="-k health"
ifeq ($(OS),Windows_NT)
SHELL := C:/Program Files/Git/bin/bash.exe
else
SHELL := /bin/bash
endif

# The cd changes a lowercase drive letter (c:\) to C:\ on Windows; Vitest finds no tests without it.
NPM := cd "$$PWD" && npm --prefix storefront

.DEFAULT_GOAL := help
.PHONY: help setup check lint typecheck test test-commerce test-search test-pipelines dev sql migrate \
	infra-up infra-down infra-reset infra-logs ingest-download ingest-profile ingest-load \
	ingest-sample ingest-build-sample

help: ## List every target
	@uv run --no-project python scripts/make_help.py

setup: ## Install the locked Python and npm dependencies
	uv sync
	$(NPM) ci

check: lint typecheck test ## Run lint, type checks and tests for everything

lint: ## Check style and formatting of Python and TypeScript
	uv run ruff check
	uv run ruff format --check
	$(NPM) run lint

# One mypy run per project, because the projects have test files with the same name.
typecheck: ## Check types with mypy --strict and tsc
	uv run mypy --strict commerce-api
	uv run mypy --strict search-api
	uv run mypy --strict pipelines
	uv run mypy --strict scripts
	$(NPM) run typecheck

test: ## Run all tests; ARGS goes to pytest
	uv run pytest $(ARGS)
	$(NPM) test

test-commerce: ## Run the commerce-api tests; ARGS goes to pytest
	uv run pytest commerce-api $(ARGS)

test-search: ## Run the search-api tests; ARGS goes to pytest
	uv run pytest search-api $(ARGS)

test-pipelines: ## Run the pipelines tests; ARGS goes to pytest
	uv run pytest pipelines $(ARGS)

dev: ## Run both APIs and the storefront with live reload; Ctrl+C stops all
	uv run python scripts/dev.py

infra-up: ## Start the backing services and wait until they are healthy
	docker compose up -d --wait

infra-down: ## Stop the backing services; their data stays
	docker compose down

infra-reset: ## Delete all data of the backing services and start them empty
	docker compose down --volumes
	$(MAKE) infra-up

infra-logs: ## Follow the logs of the backing services; Ctrl+C stops
	docker compose logs --follow --tail 100

# The recipe gets Q as an environment variable holding the exact text, because of $(value).
# So quotes and dollar signs in the SQL need no escaping.
sql: export override Q := $(value Q)
sql: ## Run a query in the postgres container, for example: make sql Q="select 1"
	docker compose exec postgres psql -U cartwise -d cartwise -c "$$Q"

migrate: ## Bring the database schema up to date
	uv run alembic -c commerce-api/alembic.ini upgrade head

ingest-download: ## Download the raw data of one category, for example: CATEGORY=Video_Games
	uv run python -m cartwise_pipelines.ingest.download $(CATEGORY)

ingest-profile: ## Print a profile of the downloaded data; CATEGORY defaults to .env
	uv run python -m cartwise_pipelines.ingest.profile $(CATEGORY)

ingest-load: ## Clean the downloaded data and load it into Postgres; CATEGORY defaults to .env
	uv run python -m cartwise_pipelines.ingest.clean $(CATEGORY)
	uv run python -m cartwise_pipelines.ingest.load $(CATEGORY)

ingest-sample: ## Load the 5,000-product sample from git; FORCE=1 lets it replace a bigger catalog
	uv run python -m cartwise_pipelines.ingest.load --sample $(if $(filter 1,$(FORCE)),--force)

ingest-build-sample: ## Write the sample again from the clean files of ingest-load
	uv run python -m cartwise_pipelines.ingest.sample
