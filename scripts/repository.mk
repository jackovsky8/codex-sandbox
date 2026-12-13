FORMAT_DOCKER_HOST ?= $(DOCKER_HOST)
.PHONY: format format-check format-build lint unit-test secret-scan check

# -- Formatting

format: ## Format eligible repository files
	DOCKER_HOST="$(FORMAT_DOCKER_HOST)" python3 scripts/format.py write

format-check: ## Report formatting drift without writes
	DOCKER_HOST="$(FORMAT_DOCKER_HOST)" python3 scripts/format.py check

format-build: ## Build the pinned formatter image
	DOCKER_HOST="$(FORMAT_DOCKER_HOST)" python3 scripts/format.py build

lint: ## Run static checks without fixes
	DOCKER_HOST="$(FORMAT_DOCKER_HOST)" python3 scripts/format.py lint

unit-test: ## Run the Python tests
	python3 -m unittest discover -s tests -p 'test_*.py' -v

secret-scan: ## Scan publishable files for secrets
	python3 scripts/scan.py

check: format-check lint unit-test secret-scan ## Run formatting, lint, tests and config validation
	@for file in vm/*.sh vm/modules/*.sh vm/virtualbox/*.sh; do bash -n "$$file" || exit 1; done
	@for file in scripts/*.sh tests/*.sh; do bash -n "$$file" || exit 1; done
	docker compose -f compose.yaml config -q
	docker compose -f compose.yaml -f compose.remote.yaml config -q
