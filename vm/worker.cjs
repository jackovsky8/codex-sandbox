const { chromium } = require('/opt/playwright/node_modules/playwright');
const net = require('node:net');
const status = require('node:fs').readFileSync('/proc/self/status', 'utf8');
if (!/^CapBnd:\s+0+$/m.test(status) || !/^NoNewPrivs:\s+1$/m.test(status) || !process.getuid())
  process.exit(1);
(async () => {
  const browser = await chromium.launchServer({
    chromiumSandbox: true,
    headless: true,
    host: '127.0.0.1',
    wsPath: '/sandbox',
  });
  const args = browser.process().spawnargs;
  if (
    args.some((arg) =>
      ['--no-sandbox', '--disable-seccomp-filter-sandbox', '--disable-namespace-sandbox'].includes(
        arg,
      ),
    )
  ) {
    await browser.close();
    process.exit(1);
  }
  const socket = net.connect(Number(new URL(browser.wsEndpoint()).port), '127.0.0.1');
  socket.on('connect', () => {
    process.stdout.write('READY\n');
    require('/opt/tunnel.cjs')(
      process.stdin,
      process.stdout,
      socket,
      new Map([
        [8080, 8080],
        [9000, 9000],
        [17865, 17865],
      ]),
      true,
    );
  });
  const close = () => browser.close().finally(() => process.exit());
  socket.on('close', close);
  process.stdin.on('end', close);
  process.on('SIGTERM', close);
  browser.on('close', () => process.exit());
})().catch((err) => {
  console.error(err.message.slice(0, 3500));
  process.exit(1);
});
