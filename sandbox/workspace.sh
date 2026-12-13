#!/usr/bin/env bash
set -eu
# Existing workspace volumes hide files copied to /workspace at build time.
skills=/workspace/.agents/skills
if [[ ! -L /workspace/.agents && ! -L $skills ]]; then
    mkdir -p "$skills"
    if [[ ! -e $skills/sandbox-toolchains && ! -L $skills/sandbox-toolchains ]]; then
        ln -sT /opt/sandbox-toolchains "$skills/sandbox-toolchains"
    fi
fi
exec "$@"
