# ==============================================================================
# TechRadar Agent
# ==============================================================================
# Usage:
#   make help
#   make dev-setup
#   make ingest-arxiv MAX_DOCS=500 START_DATE=2020-01-01
#   make agent QUERY="GPU inference for grid forecasting"
# ==============================================================================

.DEFAULT_GOAL := help

# ------------------------------------------------------------------------------
# Shell Configuration
# ------------------------------------------------------------------------------

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

# ------------------------------------------------------------------------------
# Python Environment
# ------------------------------------------------------------------------------

PYTHON ?= python3
VENV   ?= .venv

PY  := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

# ------------------------------------------------------------------------------
# Runtime Configuration
# ------------------------------------------------------------------------------

START_DATE    ?=
END_DATE      ?=
MAX_DOCS      ?=
QUERY         ?= FERC grid modernization with AI deployment
OUTPUT        ?=
REINDEX_LIMIT ?=
LOG_LEVEL     ?= INFO
USER_AGENT    ?=

# ------------------------------------------------------------------------------
# Environment Exports
# ------------------------------------------------------------------------------

ifneq ($(strip $(USER_AGENT)),)
export TECHRADAR_USER_AGENT := $(USER_AGENT)
endif

# ------------------------------------------------------------------------------
# Common CLI Arguments
# ------------------------------------------------------------------------------

INGEST_ARGS := \
	$(if $(START_DATE),--start-date $(START_DATE)) \
	$(if $(END_DATE),--end-date $(END_DATE)) \
	$(if $(MAX_DOCS),--max-documents $(MAX_DOCS)) \
	--log-level $(LOG_LEVEL)

REINDEX_ARGS := \
	$(if $(REINDEX_LIMIT),--reindex-limit $(REINDEX_LIMIT)) \
	--log-level $(LOG_LEVEL)

# ------------------------------------------------------------------------------
# Utility Macros
# ------------------------------------------------------------------------------

define RUN
	$(PY) $(1)
endef

# ------------------------------------------------------------------------------
# Phony Targets
# ------------------------------------------------------------------------------

.PHONY: \
	help require \
	setup install install-dev dev-setup \
	clean clean-cache clean-data clean-models clean-venv \
	test lint \
	ingest-arxiv ingest-ferc ingest-github ingest-osti ingest-all \
	reindex stale-report stale-report-fast kb-status \
	agent agent-json evaluate mcp

# ==============================================================================
# Help
# ==============================================================================

help: ## Show available commands
	@awk '\
	BEGIN { print "\nTechRadar Agent\n" } \
	/^##@ / { sub(/^##@ /,""); printf "\n%s\n", $$0; next } \
	/^[a-zA-Z0-9_.-]+:.*## / { \
		split($$0,a,/:.*## /); \
		printf "  %-20s %s\n", a[1], a[2] \
	} \
	END { \
		print "\nVariables:"; \
		print "  START_DATE END_DATE MAX_DOCS"; \
		print "  USER_AGENT QUERY OUTPUT"; \
		print "  REINDEX_LIMIT LOG_LEVEL"; \
	}' $(MAKEFILE_LIST)

require:
	@test -x "$(PY)" || \
		(echo "Python environment not found. Run: make install"; exit 1)

# ==============================================================================
# Setup
# ==============================================================================

##@ Setup

setup: ## Create virtual environment
	@test -d "$(VENV)" || $(PYTHON) -m venv "$(VENV)"
	@echo "Virtual environment ready: $(VENV)"

install: setup ## Install dependencies
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt
	$(PIP) install -e .

install-dev: install ## Install development dependencies
	$(PIP) install pytest

dev-setup: install ## Complete first-time setup
	@echo ""
	@echo "Next steps:"
	@echo "  ollama pull llama3.2"
	@echo "  ollama serve"
	@echo "  export GITHUB_TOKEN=<token>"
	@echo "  make ingest-arxiv MAX_DOCS=100"
	@echo "  make reindex"

# ==============================================================================
# Cleanup
# ==============================================================================

##@ Cleanup

clean-cache: ## Remove caches and build artifacts
	find . \
		-path ./$(VENV) -prune -o \
		-type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

	rm -rf \
		.pytest_cache \
		.ruff_cache \
		.mypy_cache \
		dist \
		build \
		*.egg-info \
		.eggs

clean-data: ## Remove application data
	rm -rf data/

clean-models: ## Remove downloaded model caches
	rm -rf \
		models_cache \
		.cache \
		huggingface

clean-venv: ## Remove virtual environment
	rm -rf \
		$(VENV) \
		venv \
		env

clean: clean-cache clean-data ## Remove caches and runtime data

# ==============================================================================
# Ingestion
# ==============================================================================

##@ Ingestion

ingest-arxiv: require ## Fetch ArXiv papers
	$(call RUN,ingest.py --source arxiv $(INGEST_ARGS))

ingest-ferc: require ## Fetch FERC filings
	$(call RUN,ingest.py --source ferc $(INGEST_ARGS))

ingest-github: require ## Fetch GitHub repositories
	$(call RUN,ingest.py --source github $(INGEST_ARGS))

ingest-osti: require ## Fetch DOE OSTI reports
	$(call RUN,ingest.py --source osti $(INGEST_ARGS))

ingest-all: require ## Fetch all sources
	$(call RUN,ingest.py --all-sources $(INGEST_ARGS))

reindex: require ## Rebuild vector index
	$(call RUN,ingest.py --reindex $(REINDEX_ARGS))

stale-report: require ## Generate stale document report
	$(call RUN,ingest.py --stale-report --log-level $(LOG_LEVEL))

stale-report-fast: require ## Generate stale report without URL validation
	$(call RUN,ingest.py --stale-report --skip-url-check --log-level $(LOG_LEVEL))

# ==============================================================================
# Application
# ==============================================================================

##@ Application

kb-status: require ## Display KB statistics
	$(PY) -c "from techradar.services import get_sqlite_store,get_qdrant_store; import json; s=get_sqlite_store(); q=get_qdrant_store(); print(json.dumps(s.get_kb_status(q.count_points()).model_dump(), indent=2, default=str))"

agent: require ## Run research agent
	$(call RUN,agent.py "$(QUERY)" $(if $(OUTPUT),-o $(OUTPUT)) --log-level $(LOG_LEVEL))

agent-json: require ## Run research agent (JSON output)
	$(call RUN,agent.py "$(QUERY)" --json --log-level $(LOG_LEVEL))

evaluate: require ## Execute evaluation suite
	$(call RUN,evaluate.py --log-level $(LOG_LEVEL))

mcp: require ## Start MCP server
	$(call RUN,-m techradar.mcp.server)

# ==============================================================================
# Quality
# ==============================================================================

##@ Quality

test: require ## Run test suite
	$(PY) -m pytest tests/ -v

lint: require ## Run Ruff linter
	@$(VENV)/bin/ruff check techradar tests 2>/dev/null || \
		echo "Install Ruff: pip install ruff"