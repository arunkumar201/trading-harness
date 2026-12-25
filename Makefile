# Short names for the scripts in scripts/. Run `make` to list them.
.DEFAULT_GOAL := help

# The web app needs Node 22.12 or newer. If the shell's Node is older, use the newest one that nvm has.
NVM_NODE := $(shell node -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 22 || (a === 22 && b >= 12) ? 0 : 1)' 2>/dev/null || ls -d $(HOME)/.nvm/versions/node/v2[2-9].* 2>/dev/null | sort -V | tail -1)
ifneq ($(NVM_NODE),)
export PATH := $(NVM_NODE)/bin:$(PATH)
endif
.PHONY: help setup dev dev-pg start stop seed check admin lint fix test test-python test-web e2e

help: ## List these commands
	@awk -F':.*## ' '/^[a-z0-9-]+:.*## /{printf "  make %-12s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: ## Install everything, once per clone and after pulling new packages
	scripts/setup.sh

dev: ## Run from source, reloads on save (no Docker)
	scripts/dev.sh

dev-pg: ## Same, with PostgreSQL in Docker and the core process
	scripts/dev.sh --postgres

start: ## Build and run in Docker, as in production
	scripts/start.sh

stop: ## Stop the Docker app, keeping its data
	scripts/stop.sh

seed: ## Load sample data into the running app
	scripts/seed.sh

check: ## Check the app started by `make start`
	scripts/check.sh

admin: ## Create an admin account for `make dev`
	uv run python -m harness_api.auth create-admin

lint: ## Format, style, types, import rules, secret scan
	scripts/lint.sh

fix: ## Same as lint, fixing what it can
	scripts/lint.sh --fix

test: ## Python, vendor and web tests
	scripts/test.sh

test-python: ## Python tests
	scripts/test.sh python

test-web: ## Web tests
	scripts/test.sh web

e2e: ## Browser tests
	scripts/test.sh e2e
