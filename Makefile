# Developer commands. Recipes run in Bash: Git Bash on Windows, the system Bash elsewhere.
# ARGS is passed to pytest, for example: make test-commerce ARGS="-k health"
# CI (.github/workflows/ci.yml) runs the -python and -storefront halves of check in separate jobs.
ifeq ($(OS),Windows_NT)
SHELL := C:/Program Files/Git/bin/bash.exe
else
SHELL := /bin/bash
endif

# The cd changes a lowercase drive letter (c:\) to C:\ on Windows; Vitest finds no tests without it.
NPM := cd "$$PWD" && npm --prefix storefront

.DEFAULT_GOAL := help
.PHONY: help setup check lint lint-python lint-storefront typecheck typecheck-python \
	typecheck-storefront test test-python test-storefront test-images test-commerce test-search \
	test-pipelines test-evals build-storefront dev sql migrate infra-up infra-down infra-reset infra-logs \
	ingest-download ingest-profile ingest-load ingest-sample ingest-build-sample sample-shoppers \
	index embeddings-sanity eval-pool eval-judge label eval-agreement eval-search \
	train-search-ranker recs-split gen-client check-client test-e2e ui-shots invariants consume

help: ## List every target
	@uv run --no-project python scripts/make_help.py

setup: ## Install the locked Python and npm dependencies and the test browser
	uv sync
	$(NPM) ci
	$(NPM) exec -- playwright install chromium

check: lint check-client typecheck test ## Run lint, type checks and tests for everything

lint: lint-python lint-storefront ## Check style and formatting of Python and TypeScript

lint-python: ## Check style and formatting of Python
	uv run ruff check
	uv run ruff format --check

lint-storefront: ## Check style of TypeScript
	$(NPM) run lint

typecheck: typecheck-python typecheck-storefront ## Check types with mypy --strict and tsc

# One mypy run per project, because the projects have test files with the same name.
typecheck-python: ## Check types with mypy --strict
	uv run mypy --strict commerce-api
	uv run mypy --strict search-api
	uv run mypy --strict pipelines
	uv run mypy --strict shared
	uv run mypy --strict scripts conftest.py
	uv run mypy --strict evals

typecheck-storefront: ## Check types with tsc
	$(NPM) run typecheck

test: test-python test-storefront ## Run all tests; ARGS goes to pytest, VITEST_ARGS to Vitest

test-python: ## Run all Python tests; ARGS goes to pytest
	uv run pytest $(ARGS)

test-storefront: ## Run the storefront tests; VITEST_ARGS goes to Vitest
	$(NPM) test -- $(VITEST_ARGS)

# Compose reads .env.example here, so this works without .env. Testcontainers also starts Ryuk,
# which removes the containers of a test run that was stopped.
test-images: ## Download the images of the test containers before the tests need them
	docker compose --env-file .env.example pull postgres redis redpanda
	docker pull "$$(uv run python -c 'from testcontainers.core.config import testcontainers_config as c; print(c.ryuk_image)')"

test-commerce: ## Run the commerce-api tests; ARGS goes to pytest
	uv run pytest commerce-api $(ARGS)

test-search: ## Run the search-api tests; ARGS goes to pytest
	uv run pytest search-api $(ARGS)

test-pipelines: ## Run the pipelines tests; ARGS goes to pytest
	uv run pytest pipelines $(ARGS)

test-evals: ## Run the evals tests; ARGS goes to pytest
	uv run pytest evals $(ARGS)

test-e2e: ## Run the browser tests; ARGS goes to Playwright, for example: ARGS=design.spec.ts
	$(NPM) run test:e2e -- $(ARGS)

# Without the second variable, Git Bash turns /design into a Windows path for npm.
ui-shots: export ROUTE := $(ROUTE)
ui-shots: export MSYS2_ENV_CONV_EXCL := ROUTE
ui-shots: export PALETTE := $(PALETTE)
ifdef SCENE
ui-shots: export SCENE := $(SCENE)
endif
ui-shots: ## Save screenshots of a route in 3 widths and 2 themes: ROUTE=/design; PALETTE=drill opens search; /cart and /checkout have scenes, SCENE=review takes one
	$(NPM) run ui-shots

build-storefront: ## Build the storefront for production; needs no running API
	$(NPM) run build

dev: ## Run both APIs and the storefront with live reload; Ctrl+C stops all
	uv run python scripts/dev.py

API_SERVICES := commerce-api search-api
CLIENT_DIR := storefront/src/lib/api
# Ignored by git; every check-client overwrites it.
CLIENT_CHECK_DIR := storefront/node_modules/.cache/api-client

gen-client: ## Write the API types of the storefront; run it after changing an API
	uv run python scripts/export_openapi.py $(CLIENT_DIR)/openapi
	for service in $(API_SERVICES); do \
		$(NPM) exec -- openapi-typescript $(CLIENT_DIR)/openapi/$$service.json \
			--output $(CLIENT_DIR)/$$service.ts || exit 1; \
	done

check-client: ## Fail if the API types of the storefront differ from what gen-client writes
	@$(MAKE) --no-print-directory gen-client CLIENT_DIR=$(CLIENT_CHECK_DIR)
	@for file in $(foreach s,$(API_SERVICES),openapi/$(s).json $(s).ts); do \
		diff -u $(CLIENT_DIR)/$$file $(CLIENT_CHECK_DIR)/$$file || \
			{ echo "The API types are out of date: run make gen-client"; exit 1; }; \
	done

invariants: ## Check that no unit of stock is lost or sold twice; expired holds need a running API
	uv run python scripts/invariants.py

consume: ## Print the events of a topic so far, for example: make consume TOPIC=orders
	uv run python scripts/consume.py $(TOPIC)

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
	$(MAKE) sample-shoppers

ingest-sample: ## Load the 5,000-product sample from git; FORCE=1 lets it replace a bigger catalog
	uv run python -m cartwise_pipelines.ingest.load --sample $(if $(filter 1,$(FORCE)),--force)
	$(MAKE) sample-shoppers

ingest-build-sample: ## Write the sample again from the clean files of ingest-load
	uv run python -m cartwise_pipelines.ingest.sample

sample-shoppers: ## Choose the shoppers that visitors can sign in as; both loads run it at the end
	uv run python -m cartwise_pipelines.sample_shoppers

index: ## Embed the products whose text or model changed; run it again to finish a stopped run
	uv run python -m cartwise_pipelines.embeddings.embed_products

embeddings-sanity: ## Print the nearest neighbors of 5 random products, to judge by eye
	uv run python -m cartwise_pipelines.embeddings.sanity

eval-pool: ## Collect the products that each search mode returns for the evaluation queries
	uv run python -m evals.search.pool

eval-judge: ## Show the cost of grading the new pairs with an LLM; CONFIRM=1 grades them
	uv run python -m evals.search.judge $(if $(filter 1,$(CONFIRM)),--confirm)

label: ## Open the page to grade search results by hand, on http://127.0.0.1:8103
	uv run python -m evals.search.label

eval-agreement: ## Compare the grades of the LLM and the human; writes docs/results.md
	uv run python -m evals.search.agreement

# Never calls the LLM: when pairs have no grade, it stops and says what grading them would cost.
eval-search: ## Measure the quality and speed of the search modes; writes evals/results and docs/results.md
	uv run python -m evals.search.run

# Run it again after a change of the ranking features, the labels or the hybrid search.
train-search-ranker: ## Train the model of mode=reranked; stops when pairs have no grade
	uv run python -m cartwise_pipelines.search_ranking.train

recs-split: ## Split the purchase history of the shoppers by date into train, validation and test files in data/recs
	uv run python -m cartwise_pipelines.recommendations.build_interactions
	uv run python -m cartwise_pipelines.recommendations.split
