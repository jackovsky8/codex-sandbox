SHELL := /bin/bash
export DOCKER_HOST := unix://$(if $(XDG_RUNTIME_DIR),$(XDG_RUNTIME_DIR),/run/user/$(shell id -u))/docker.sock
unexport DOCKER_CONTEXT
.PHONY: setup resolve-images approve-images build start stop status shell login codex logs security-test unit-test remote-help
setup:
	bash scripts/setup.sh
resolve-images: setup
	python3 scripts/resolve.py
approve-images:
	@test -f config/candidates.json
	@cat config/candidates.json
	@read -r -p 'Approve these exact digests? Type APPROVE: ' answer; test "$$answer" = APPROVE
	cp config/candidates.json config/approved.json
build: setup
	test -f config/approved.json
	docker compose build
start: setup
	test -f config/approved.json
	docker compose up -d --build
stop:
	@ids=$$(docker ps -aq --filter label=local.codex-sandbox.managed); if [[ -n "$$ids" ]]; then docker rm -fv $$ids; fi
	docker compose down
status:
	docker compose ps
	docker ps --filter label=local.codex-sandbox.managed
shell:
	docker compose exec codex bash
login:
	docker compose exec codex codex login --device-auth
codex:
	docker compose exec codex codex
logs:
	docker compose logs --tail=100
security-test:
	bash tests/security.sh
unit-test:
	python3 -m unittest discover -s tests -p 'test_*.py' -v
remote-help:
	docker compose exec codex codex app-server --help
