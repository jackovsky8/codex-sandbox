# Configuration
.DEFAULT_GOAL := setup
SHELL := /bin/bash
override export SANDBOX_CPUS := $(shell nproc | awk '{print ($$1 < 4 ? $$1 : 4)}')
ifneq ($(wildcard .docker-local/),)
export DOCKER_CONFIG := $(CURDIR)/.docker-local
endif
override export DOCKER_SOCKET := $(if $(XDG_RUNTIME_DIR),$(XDG_RUNTIME_DIR),/run/user/$(shell id -u))/docker.sock
BWRAP_OVERRIDE := $(if $(wildcard .bwrap-profile),-f compose.bwrap.yaml)
export COMPOSE_FILE := compose.yaml$(if $(wildcard .remote-enabled),:compose.remote.yaml)$(if $(BWRAP_OVERRIDE),:compose.bwrap.yaml)
override export DOCKER_HOST := unix://$(DOCKER_SOCKET)
unexport DOCKER_CONTEXT
export SERVICE_HOSTS := $(shell python3 -c 'import json,re; d=json.load(open("config/approved.json")); print(",".join(k for k in d.get("services",d) if re.fullmatch("[a-z][a-z0-9-]*", k)))' 2>/dev/null)
export JAVA_SERVICE_HOSTS = $(subst $(comma),|,$(SERVICE_HOSTS))
comma := ,


.PHONY: remote remote-status remote-stop remote-pair remote-start remote-help
.PHONY: help \
        setup resolve-images approve-images build images image-add image-update image-remove image-approve apply-images \
        start restore stop status shell logs \
        login logout codex \
        stack-remote-help stack-remote-start stack-remote-stop stack-remote-status stack-remote-pair \
        vm-create vm-start vm-stop vm-status vm-console vm-destroy vm-ssh vm-paste cloud-init vm-bootstrap vm-doctor vm-security-test vm-check \
        doctor security-test

# -- Help

help: ## List available commands
	@awk '/^# -- / {print "\n" substr($$0, 6)} /^[a-z][^:]*:.*## / {split($$0, t, ":"); sub(/^.*## /, ""); printf "  %-26s %s\n", t[1], $$0}' $(MAKEFILE_LIST)

# -- Installation

setup: ## Check rootless Docker and prepare local settings
	bash scripts/setup.sh

resolve-images: setup ## Resolve all configured tags into a pending snapshot
	python3 scripts/images.py resolve-images

images: ## Display approved and pending service policies
	python3 scripts/images.py images

image-add: setup ## Stage a new local service interactively
	python3 scripts/images.py image-add

image-update image-remove: setup ## Stage an edit or removal with NAME=service
	@test -n "$$NAME"
	python3 scripts/images.py $@ "$$NAME"

approve-images image-approve: setup ## Confirm and activate pending definitions and digests
	python3 scripts/images.py image-approve

apply-images: ## Reload approved policies and proxy exclusions
	docker compose up -d --no-build --no-deps --force-recreate broker codex

build: setup ## Build the sandbox images
	python3 scripts/images.py prepare
	docker compose build

# -- Sandbox lifecycle

.PHONY: ready vm-diagnose
start: ## Build and start the sandbox
	flock -w 90 "$$(dirname "$(DOCKER_SOCKET)")/codex-restore.lock" python3 scripts/recovery.py start
	@if [[ -f /etc/codex-sandbox/managed ]]; then touch .vm-enabled; fi

restore ready:
	@flock -w 90 "$$(dirname "$(DOCKER_SOCKET)")/codex-restore.lock" python3 scripts/recovery.py $@

.PHONY: browser-check
browser-check: ## Verify browser support in a fresh Codex thread
	@bash vm/virtualbox/manage.sh $@

vm-diagnose: ## Inspect VM services without changing them
	@bash vm/virtualbox/manage.sh $@

stop: ## Stop the stack and disposable services
	@rm -f .vm-enabled
	docker compose stop codex broker
	@ids=$$(docker ps -aq --filter label=local.sandbox.request); if [[ -n "$$ids" ]]; then docker rm -fv $$ids; fi
	@ids=$$(docker ps -aq --filter label=local.codex-sandbox.managed --filter "name=^/codex-sandbox-dep-[a-z][a-z0-9-]*$$"); if [[ -n "$$ids" ]]; then docker rm -fv $$ids; fi
	docker compose down
	@rm -f .remote-enabled

status: ## Show container status
	docker compose ps
	docker ps --filter label=local.codex-sandbox.managed

shell: ## Open a sandbox shell
	docker compose exec codex workspace-init bash

logs: ## Show broker and proxy logs
	docker compose logs --tail=100 broker proxy

# -- Codex authentication

login: ## Sign in using device authentication
	docker compose exec codex codex login --device-auth

logout: stack-remote-stop ## Disable remote access and sign out
	docker compose exec codex codex logout

codex: ## Open the local Codex CLI
	docker compose exec codex workspace-init codex

# -- ChatGPT Remote on VirtualBox

.PHONY: vm-bwrap-enable vm-bwrap-disable
vm-bwrap-enable: ## Test and enable the reviewed Codex Bubblewrap profile
	@bash vm/virtualbox/manage.sh $@

vm-bwrap-disable: ## Restore Docker default seccomp for Codex
	@bash vm/virtualbox/manage.sh $@

.PHONY: workspace-list workspace-select workspace-status
workspace-list: ## List Git checkouts inside the running VM
	@bash vm/virtualbox/manage.sh $@

workspace-select: ## Select PROJECT=name and restart the Codex container
	@bash vm/virtualbox/manage.sh $@

workspace-status: ## Check directories, instructions and native shell support
	@bash vm/virtualbox/manage.sh $@


remote remote-status remote-pair remote-stop: ## Launch, inspect, pair or stop ChatGPT Remote
	@bash vm/virtualbox/manage.sh $@

# -- Direct container control

remote-help: stack-remote-help
remote-start: stack-remote-start

stack-remote-help: ## Show the installed remote CLI options
	docker compose exec codex codex remote-control --help

stack-remote-start: setup ## Enable remote control
	docker compose exec -T codex codex login status
	docker compose exec -T codex codex app-server --help | grep -q -- --listen
	docker compose -f compose.yaml -f compose.remote.yaml $(BWRAP_OVERRIDE) up -d --no-build codex
	@touch .remote-enabled

stack-remote-stop: setup ## Return to the idle local container
	docker compose -f compose.yaml $(BWRAP_OVERRIDE) up -d --no-build --force-recreate --no-deps codex
	@rm -f .remote-enabled

stack-remote-status: ## Check remote control socket and login
	@test -f .remote-enabled || { echo 'Remote disabled'; exit 1; }
	docker compose ps codex
	docker compose exec -T codex codex login status
	docker compose exec -T codex python3 -c 'import socket, pathlib; s=socket.socket(socket.AF_UNIX); s.settimeout(2); s.connect(str(pathlib.Path.home()/".codex/app-server-control/app-server-control.sock")); s.close()'

stack-remote-pair: stack-remote-status ## Display a short-lived pairing code
	bash scripts/pair.sh

# -- Private HTTPS authentication

.PHONY: proxy-auth-github proxy-auth-github-list proxy-auth-github-remove proxy-auth-add proxy-auth-list proxy-auth-remove
proxy-auth-github proxy-auth-github-list proxy-auth-github-remove proxy-auth-add proxy-auth-list proxy-auth-remove: ## Manage exact-host HTTPS credentials inside the VM
	@bash vm/virtualbox/manage.sh $@

# -- Administrator decisions

.PHONY: proxy-requests proxy-approve proxy-reject proxy-allowed proxy-revoke proxy-audit vm-rotate-password
proxy-requests proxy-approve proxy-reject proxy-allowed proxy-revoke proxy-audit vm-rotate-password: ## Manage VM internet access or rotate recovery password
	@bash vm/virtualbox/manage.sh $@


.PHONY: approvals approvals-export approvals-import approvals-diff approval-show approve reject policies revoke audit service-test compose-test testcontainers-test
approvals approvals-export approvals-import approvals-diff approval-show approve reject policies revoke audit: ## Review VM requests and policies
	@bash vm/virtualbox/manage.sh $@

# -- VM management

vm-create vm-start vm-stop vm-status vm-console vm-destroy: ## Manage the local VirtualBox guest
	bash vm/virtualbox/manage.sh $(@:vm-%=%)

vm-ssh: ## Connect to vmadmin over the configured loopback SSH port
	bash vm/virtualbox/manage.sh ssh

vm-paste: ## Type one line into the running guest console
	bash vm/virtualbox/manage.sh paste

cloud-init: ## Render private NoCloud user-data and meta-data without VirtualBox
	@umask 077; mkdir -p .vm/cloud-init
	python3 vm/seed.py .vm/cloud-init

vm-bootstrap: ## Provision a fresh Ubuntu guest as root
	bash vm/bootstrap.sh

vm-doctor vm-security-test: ## Check the guest or run its security tests
	bash vm/modules/verify.sh $@

vm-check: ## Validate provisioning scripts and tests
	@for file in vm/*.sh vm/modules/*.sh vm/virtualbox/*.sh; do bash -n "$$file" || exit 1; done
	python3 -m unittest discover -s tests -p 'test_vm.py' -v

# -- Testing and validation

doctor: setup ## Check running sandbox prerequisites
	docker compose config -q
	@test -f config/approved.json
	docker compose exec -T codex codex --version
	docker compose exec -T codex servicectl list >/dev/null
	@echo "Service catalog reachable (no services started by this check)."

service-test: ## Start and check each catalog dependency explicitly
	bash tests/services.sh

compose-test testcontainers-test: ## Exercise project clients in the running sandbox
	bash tests/integration.sh $@

security-test: ## Exercise the running sandbox boundaries
	bash tests/security.sh

ifneq ($(wildcard .git),)
include scripts/repository.mk
endif
