# Configuration
.DEFAULT_GOAL := setup
SHELL := /bin/bash
override export SANDBOX_CPUS := $(shell nproc | awk '{print ($$1 < 4 ? $$1 : 4)}')
ifneq ($(wildcard .docker-local/),)
export DOCKER_CONFIG := $(CURDIR)/.docker-local
endif
override export DOCKER_SOCKET := $(if $(XDG_RUNTIME_DIR),$(XDG_RUNTIME_DIR),/run/user/$(shell id -u))/docker.sock
export COMPOSE_FILE := compose.yaml$(if $(wildcard .remote-enabled),:compose.remote.yaml)
override export DOCKER_HOST := unix://$(DOCKER_SOCKET)
unexport DOCKER_CONTEXT
FORMAT_DOCKER_HOST ?= $(DOCKER_HOST)

.PHONY: help \
        setup resolve-images approve-images build \
        start restore stop status shell logs \
        login logout codex \
        remote-help remote-start remote-stop remote-status remote-pair \
        vm-create vm-start vm-stop vm-status vm-console vm-destroy vm-bootstrap vm-doctor vm-security-test vm-check \
        format format-check format-build lint \
        doctor unit-test secret-scan security-test check

# -- Help

help: ## List available commands
	@awk '/^# -- / {print "\n" substr($$0, 6)} /^[a-z][^:]*:.*## / {split($$0, t, ":"); sub(/^.*## /, ""); printf "  %-26s %s\n", t[1], $$0}' Makefile

# -- Installation

setup: ## Check rootless Docker and prepare local settings
	bash scripts/setup.sh

resolve-images: setup ## Pull dependency candidates and record digests
	python3 scripts/resolve.py

approve-images: ## Review and approve dependency digests
	@test -f config/candidates.json
	@cat config/candidates.json
	@read -r -p 'Approve these exact digests? Type APPROVE: ' answer; test "$$answer" = APPROVE
	cp config/candidates.json config/approved.json

build: setup ## Build the sandbox images
	test -f config/approved.json
	docker compose build

# -- Sandbox lifecycle

start: setup ## Build and start the sandbox
	test -f config/approved.json
	docker compose up -d --build
	@if [[ -f /etc/codex-sandbox/managed ]]; then touch .vm-enabled; fi

restore: setup ## Restore from existing images without pulling
	test -f config/approved.json
	docker compose up -d --no-build --pull never

stop: ## Stop the stack and disposable services
	@rm -f .vm-enabled
	docker compose stop codex broker
	@ids=$$(docker ps -aq --filter label=local.codex-sandbox.managed --filter "name=^/codex-sandbox-dep-(postgres|redis|wiremock|keycloak)$$"); if [[ -n "$$ids" ]]; then docker rm -fv $$ids; fi
	docker compose down
	@rm -f .remote-enabled

status: ## Show container status
	docker compose ps
	docker ps --filter label=local.codex-sandbox.managed

shell: ## Open a sandbox shell
	docker compose exec codex bash

logs: ## Show broker and proxy logs
	docker compose logs --tail=100 broker proxy

# -- Codex authentication

login: ## Sign in using device authentication
	docker compose exec codex codex login --device-auth

logout: remote-stop ## Disable remote access and sign out
	docker compose exec codex codex logout

codex: ## Open the local Codex CLI
	docker compose exec codex codex

# -- Remote control

remote-help: ## Show the installed remote CLI options
	docker compose exec codex codex remote-control --help

remote-start: setup ## Enable remote control
	docker compose exec -T codex codex login status
	docker compose exec -T codex codex remote-control --help | grep -q -- --no-daemon
	docker compose -f compose.yaml -f compose.remote.yaml up -d --no-build codex
	@touch .remote-enabled

remote-stop: setup ## Return to the idle local container
	docker compose -f compose.yaml up -d --no-build --force-recreate --no-deps codex
	@rm -f .remote-enabled

remote-status: ## Check remote process and login
	@test -f .remote-enabled || { echo 'Remote disabled'; exit 1; }
	docker compose ps codex
	docker compose exec -T codex codex login status
	docker compose exec -T codex bash -c 'for f in /proc/[0-9]*/cmdline; do [[ $$f == /proc/1/* ]] && continue; grep -azqx remote-control "$$f" 2>/dev/null && exit 0; done; exit 1'

remote-pair: remote-status ## Display a short-lived pairing code
	docker compose exec codex codex remote-control pair

# -- VM management

vm-create vm-start vm-stop vm-status vm-console vm-destroy: ## Manage the local VirtualBox guest
	bash vm/virtualbox/manage.sh $(@:vm-%=%)

vm-bootstrap: ## Provision a fresh Ubuntu guest as root
	bash vm/bootstrap.sh

vm-doctor vm-security-test: ## Check the guest or run its security tests
	bash vm/modules/verify.sh $@

vm-check: ## Validate provisioning scripts and tests
	@for file in vm/*.sh vm/modules/*.sh vm/virtualbox/*.sh; do bash -n "$$file" || exit 1; done
	python3 -m unittest discover -s tests -p 'test_vm.py' -v

# -- Formatting

format: ## Format eligible repository files
	DOCKER_HOST="$(FORMAT_DOCKER_HOST)" python3 scripts/format.py write

format-check: ## Report formatting drift without writes
	DOCKER_HOST="$(FORMAT_DOCKER_HOST)" python3 scripts/format.py check

format-build: ## Build the pinned formatter image
	DOCKER_HOST="$(FORMAT_DOCKER_HOST)" python3 scripts/format.py build

lint: ## Run static checks without fixes
	DOCKER_HOST="$(FORMAT_DOCKER_HOST)" python3 scripts/format.py lint

# -- Testing and validation

doctor: setup ## Check running sandbox prerequisites
	docker compose config -q
	@test -f config/approved.json
	docker compose exec -T codex codex --version
	docker compose exec -T codex servicectl list

unit-test: ## Run the Python tests
	python3 -m unittest discover -s tests -p 'test_*.py' -v

secret-scan: ## Scan publishable files for secrets
	python3 scripts/scan.py

security-test: ## Exercise the running sandbox boundaries
	bash tests/security.sh

check: format-check lint unit-test secret-scan ## Run formatting, lint, tests and config validation
	@for file in vm/*.sh vm/modules/*.sh vm/virtualbox/*.sh; do bash -n "$$file" || exit 1; done
	@for file in scripts/*.sh tests/*.sh; do bash -n "$$file" || exit 1; done
	docker compose -f compose.yaml config -q
	docker compose -f compose.yaml -f compose.remote.yaml config -q
