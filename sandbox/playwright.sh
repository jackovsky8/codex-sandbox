#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
sed -i 's|http://|https://|g' /etc/apt/sources.list.d/ubuntu.sources
npm install --prefix /opt/playwright --no-fund --no-audit --ignore-scripts --save-exact @playwright/test@1.64.1
cd /opt/playwright
node node_modules/playwright/cli.js install --with-deps --only-shell chromium
node <<'JS'
const { browsers } = require('./node_modules/playwright-core/browsers.json');
for (const [name, rev] of [['chromium-headless-shell','1248'],['ffmpeg','1013']]) {
  const b = browsers.find(b => b.name === name);
  if (b?.revision !== rev || (rev === '1248' && b.browserVersion !== '156.0.8078.4')) throw Error(name);
}
JS
shell=$(find "$PLAYWRIGHT_BROWSERS_PATH/chromium_headless_shell-1248" -type f \( -name chrome-headless-shell -o -name headless_shell \) -print -quit)
test -x "$shell"
test -x "$PLAYWRIGHT_BROWSERS_PATH/ffmpeg-1013/ffmpeg-linux"
ldd "$shell" >/tmp/ldd-browser
if grep 'not found' /tmp/ldd-browser; then exit 1; fi
fc-match sans-serif
chmod -R a+rX,go-w /opt/playwright "$PLAYWRIGHT_BROWSERS_PATH"
rm -rf /var/lib/apt/lists/*
