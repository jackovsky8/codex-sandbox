FROM ubuntu:24.04
ARG CODEX_VERSION
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl git openjdk-21-jdk-headless maven python3 python3-venv nodejs npm ripgrep jq unzip make openssh-client && rm -rf /var/lib/apt/lists/*
# Ubuntu's packaged Node is sufficient for the native CLI wrapper only if the selected release supports it.
RUN npm install -g n@10.2.0 && n 22.16.0 && /usr/local/bin/npm install -g "@openai/codex@${CODEX_VERSION}" && /usr/local/bin/codex --version
RUN userdel -r ubuntu 2> /dev/null || true
RUN useradd -m -u 1000 -s /bin/bash codex && mkdir -p /workspace /home/codex/.codex && chown -R 1000:1000 /workspace /home/codex
COPY servicectl /usr/local/bin/servicectl
COPY config.toml /home/codex/.codex/config.toml
COPY AGENTS.md /workspace/AGENTS.md
RUN chmod 755 /usr/local/bin/servicectl && chown 1000:1000 /home/codex/.codex/config.toml /workspace/AGENTS.md
USER 1000:1000
WORKDIR /workspace
ENV HOME=/home/codex
COPY --chown=1000:1000 settings.xml /home/codex/.m2/settings.xml
