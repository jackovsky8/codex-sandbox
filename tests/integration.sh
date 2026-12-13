#!/bin/bash
set -euo pipefail
if [[ $1 == compose-test ]]; then
    docker compose exec -T codex bash -se <<'SCRIPT'
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
cd "$d"
printf '%s\n' 'name: smoke' 'services:' '  cache:' '    image: redis:7-bookworm' '    user: "999:999"' '    ports: ["6379"]' >compose.yaml
docker compose up -d
trap 'docker compose down; rm -rf "$d"' EXIT
docker compose ps
docker compose stop
docker compose start
docker compose restart
docker compose logs
SCRIPT
else
    tar -C tests/java -cf - pom.xml Smoke.java | docker compose exec -T codex bash -ec '
        d=$(mktemp -d)
        cd "$d"
        tar xf -
        mvn -B org.apache.maven.plugins:maven-dependency-plugin:3.8.1:build-classpath -Dmdep.outputFile=cp
        java -cp "$(cat cp)" Smoke.java
        rm -rf "$d"
    '
fi
