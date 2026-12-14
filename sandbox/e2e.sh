#!/bin/bash
set -eu
case ${1:-doctor} in
install)
    export PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/ms-playwright"
    exec node ./node_modules/playwright/cli.js install --only-shell chromium
    ;;
doctor | list | test | report) exec node /opt/playwright/browser.cjs "$@" ;;
*)
    echo 'Usage: sandbox-e2e doctor|list|test|report|install' >&2
    exit 2
    ;;
esac
