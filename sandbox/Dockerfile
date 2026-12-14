FROM docker:28-cli AS client
RUN cp "$(find /usr/local /usr/libexec -name docker-compose -type f 2> /dev/null | head -1)" /compose-plugin
FROM ubuntu:24.04
COPY --from=client /usr/local/bin/docker /usr/local/lib/docker-real
COPY --from=client /compose-plugin /usr/local/libexec/docker/cli-plugins/docker-compose
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl git gh openjdk-17-jdk-headless openjdk-21-jdk-headless maven python3 python3-venv python3-yaml ripgrep jq zip unzip xz-utils make openssh-client && rm -rf /var/lib/apt/lists/*
ENV SDKMAN_DIR=/opt/sdkman NVM_DIR=/opt/nvm UV_PYTHON_INSTALL_DIR=/opt/python UV_NO_CACHE=1
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /usr/local/bin/uv
COPY toolchains.sh /opt/toolchains.sh
RUN bash /opt/toolchains.sh
RUN touch "$SDKMAN_DIR/var/delay_upgrade" && sed -i "s/^sdkman_healthcheck_enable=.*/sdkman_healthcheck_enable=false/" "$SDKMAN_DIR/etc/config"
ENV PATH="/opt/nvm/versions/node/v22.22.3/bin:/opt/sdkman/candidates/java/current/bin:/opt/sdkman/candidates/maven/current/bin:/opt/sdkman/candidates/gradle/current/bin:${PATH}"
ARG CODEX_VERSION
RUN npm install -g --prefix /usr/local "@openai/codex@${CODEX_VERSION}" && codex --version && gh --version
RUN userdel -r ubuntu 2> /dev/null || true
RUN useradd -m -u 1000 -s /bin/bash codex && mkdir -p /workspace /home/codex/.codex && chown -R 1000:1000 /workspace /home/codex
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
COPY playwright.sh /opt/playwright.sh
RUN bash /opt/playwright.sh
COPY browser.cjs tunnel.cjs /opt/playwright/
COPY --chmod=755 e2e.sh /usr/local/bin/sandbox-e2e
COPY --chmod=755 project.py /usr/local/bin/docker
COPY --chmod=755 gh.py /usr/local/bin/gh
COPY servicectl /usr/local/bin/servicectl
COPY config.toml /home/codex/.codex/config.toml
COPY AGENTS.md /workspace/AGENTS.md
COPY AGENTS.md /opt/sandbox-AGENTS.md
COPY config.toml /opt/sandbox-config.toml
COPY workspace.py /opt/workspace.py
RUN chmod 755 /usr/local/bin/servicectl && chown 1000:1000 /home/codex/.codex/config.toml /workspace/AGENTS.md
COPY toolchains-init.sh /opt/toolchains-init.sh
RUN echo "export PATH=$PATH" > /etc/profile.d/00-sandbox-path.sh
COPY sandbox-toolchains/SKILL.md /opt/sandbox-toolchains/SKILL.md
COPY --chmod=755 workspace.sh /usr/local/bin/workspace-init
RUN echo "source /opt/toolchains-init.sh" >> /etc/bash.bashrc
ENTRYPOINT ["/usr/local/bin/workspace-init"]
USER 1000:1000
WORKDIR /workspace
ENV HOME=/home/codex
COPY --chown=1000:1000 settings.xml /home/codex/.m2/settings.xml
