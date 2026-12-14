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
if [[ ! -L $HOME/.agents && ! -L $HOME/.agents/skills ]]; then
    mkdir -p "$HOME/.agents/skills"
    ln -sT /opt/sandbox-toolchains "$HOME/.agents/skills/sandbox-toolchains" 2>/dev/null || test -e "$HOME/.agents/skills/sandbox-toolchains"
fi
exec python3 -I /opt/workspace.py launch "$@"
