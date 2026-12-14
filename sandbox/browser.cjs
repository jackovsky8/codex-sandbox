const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { chromium } = require('playwright');
const home = os.homedir();
const output = path.join(home, '.cache/playwright-runtime');
const browsers = '/opt/ms-playwright';
const shell =
  browsers + '/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell';
const project = fs.existsSync('e2e/playwright.config.ts') ? path.resolve('e2e') : process.cwd();
const mode = process.argv[2];
let failed = false;
function status(name, ok, blocked = false) {
  console.log((ok ? 'PASS' : blocked ? 'BLOCKED' : 'FAIL') + ' ' + name);
  if (!ok) failed = true;
}
function writable(relative) {
  const dir = path.join(home, relative);
  if (fs.realpathSync(dir) !== dir) return false;
  const temp = fs.mkdtempSync(path.join(dir, '.probe-'));
  try {
    fs.writeFileSync(temp + '/check', 'ok');
    return fs.readFileSync(temp + '/check', 'utf8') === 'ok';
  } finally {
    fs.rmSync(temp, { recursive: true });
  }
}
async function endpoint(ports) {
  for (let i = 0; i < 15; i++) {
    const response = await fetch('http://broker:2375/browser', {
      method: 'POST',
      body: '{}',
      signal: AbortSignal.timeout(3000),
    });
    if (response.ok) {
      const { port, token, probe } = await response.json();
      if (
        ![port, probe].every((p) => Number.isInteger(p) && p > 1024 && p <= 65535) ||
        !/^[a-f0-9]{64}$/.test(token)
      )
        throw Error('Invalid worker');
      // A server bound to the worker's loopback verifies a loopback Host header.
      const relay = net.createServer((client) => {
        relay.close();
        const upstream = net.createConnection(port, 'broker');
        upstream.on('error', () => client.destroy());
        upstream.write('GET /' + token + ' HTTP/1.1\r\n');
        require('./tunnel.cjs')(upstream, upstream, client, ports, false);
      });
      await new Promise((resolve, reject) =>
        relay.once('error', reject).listen(0, '127.0.0.1', resolve),
      );
      return {
        wsEndpoint: 'ws://127.0.0.1:' + relay.address().port + '/sandbox',
        probe,
        token,
        relay,
      };
    }
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  throw Error('Worker unavailable');
}
async function doctor() {
  status('Non-root execution', process.getuid() === 1000);
  status('Node 22.22.3', process.version === 'v22.22.3');
  status('Playwright 1.64.1', require('playwright/package.json').version === '1.64.1');
  status(
    'Chromium executable revision 1248',
    fs.existsSync(shell) &&
      spawnSync(shell, ['--version']).stdout?.toString().includes('156.0.8078.4'),
  );
  const libs = spawnSync('ldd', [shell], { encoding: 'utf8' });
  status('Chromium libraries', libs.status === 0 && !libs.stdout.includes('not found'));
  status(
    'FFmpeg revision 1013',
    spawnSync(browsers + '/ffmpeg-1013/ffmpeg-linux', ['-version']).status === 0,
  );
  status('Fonts', spawnSync('fc-match', ['sans-serif']).status === 0);
  for (const [name, rel] of Object.entries({
    npm: '.npm',
    Maven: '.m2/repository',
    Playwright: '.cache/ms-playwright',
    Runtime: '.cache/playwright-runtime',
  })) {
    try {
      status(name + ' cache', writable(rel));
    } catch {
      status(name + ' cache', false);
    }
  }
  for (const file of ['.codex/config.toml', '.m2/settings.xml', '.npmrc']) {
    let protectedFile = false;
    try {
      fs.accessSync(path.join(home, file), fs.constants.W_OK);
    } catch {
      protectedFile = true;
    }
    status('Protected ' + path.basename(file).replace(/^\./, ''), protectedFile);
  }
  let browser, server, endpointInfo;
  const pending = new Set([
    'Sandboxed Chromium',
    'Page',
    'JavaScript',
    'Screenshot',
    'Broker test service',
    'Close',
  ]);
  function check(name, ok) {
    pending.delete(name);
    status(name, ok);
  }
  try {
    const ports = new Map();
    endpointInfo = await endpoint(ports);
    const { wsEndpoint, probe, token } = endpointInfo;
    browser = await chromium.connect(wsEndpoint, { timeout: 120000 });
    check('Sandboxed Chromium', browser.version() === '156.0.8078.4');
    const page = await browser.newPage();
    await page.setContent('<title>browser probe</title><p>Sandbox</p>');
    check('Page', (await page.title()) === 'browser probe');
    check('JavaScript', (await page.evaluate(() => 6 * 7)) === 42);
    const png = await page.screenshot();
    check('Screenshot', png.subarray(0, 8).toString('hex') === '89504e470d0a1a0a');
    server = http.createServer((req, res) => {
      http
        .get({ host: 'broker', port: probe, path: '/' + token }, (r) => r.pipe(res))
        .on('error', () => {
          res.writeHead(502);
          res.end();
        });
    });
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    ports.set(17865, server.address().port);
    const response = await page.goto('http://127.0.0.1:17865', {
      timeout: 10000,
    });
    check('Broker test service', (await response.text()) === 'sandbox-browser-probe');
  } catch (e) {
    console.error('Browser check failed', e.name);
  } finally {
    endpointInfo?.relay.close();
    if (server) server.close();
    if (browser) {
      await browser.close();
      check('Close', !browser.isConnected());
    }
    for (const n of pending) status(n, false, true);
  }
}
async function tests(list) {
  const cli = path.join(project, 'node_modules/playwright/cli.js');
  if (
    !fs.existsSync(cli) ||
    JSON.parse(fs.readFileSync(path.join(project, 'node_modules/playwright/package.json')))
      .version !== '1.64.1'
  ) {
    if (
      mode === 'doctor' &&
      !fs.existsSync(path.join(project, 'playwright.config.ts')) &&
      !fs.existsSync(path.join(project, 'package.json'))
    ) {
      console.log('BLOCKED Discovery requires a project checkout');
      return;
    }
    status('Matching project Playwright installation', false, true);
    return;
  }
  const env = {
    ...process.env,
    PLAYWRIGHT_OUTPUT_DIR: output + '/results',
    PLAYWRIGHT_HTML_OUTPUT_DIR: output + '/html',
    PLAYWRIGHT_JUNIT_OUTPUT_FILE: output + '/junit.xml',
  };
  delete env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
  delete env.PW_TEST_CONNECT_HEADERS;
  let session;
  if (!list) {
    session = await endpoint(
      new Map([
        [8080, 8080],
        [9000, 9000],
      ]),
    );
    env.PW_TEST_CONNECT_WS_ENDPOINT = session.wsEndpoint;
    delete env.PW_TEST_CONNECT_EXPOSE_NETWORK;
  }
  const args = list
    ? [cli, 'test', '--list', '--reporter=list']
    : fs.existsSync(path.join(project, 'run-tests.mjs'))
      ? ['run-tests.mjs']
      : [cli, 'test'];
  if (!list) {
    // The local WebSocket relay must keep processing data during the test run.
    try {
      const child = require('node:child_process').spawn(process.execPath, args, {
        env,
        cwd: project,
        stdio: 'inherit',
        timeout: 3600000,
      });
      const stop = () => child.kill('SIGTERM');
      process.once('SIGINT', stop);
      process.once('SIGTERM', stop);
      await new Promise((resolve, reject) => {
        child.once('error', reject);
        child.once('exit', (code) => {
          if (code !== 0) failed = true;
          resolve();
        });
      });
    } finally {
      session.relay.close();
    }
    return;
  }
  const result = spawnSync(process.execPath, args, {
    env,
    cwd: project,
    stdio: list ? 'pipe' : 'inherit',
    encoding: 'utf8',
    timeout: list ? 45000 : 3600000,
  });
  if (list) {
    const count = result.stdout?.match(/Total: (\d+) tests?/);
    status(
      'Discovery ' + (count?.[1] ?? 0) + ' tests',
      result.status === 0 && Number(count?.[1]) > 0,
    );
    if (mode === 'list') process.stdout.write(result.stdout || result.stderr || '');
  } else if (result.status !== 0) failed = true;
}
(async () => {
  if (mode === 'report') return console.log(output);
  if (mode === 'doctor') await doctor();
  await tests(mode !== 'test');
  process.exitCode = failed ? 1 : 0;
})().catch(() => {
  console.error('E2E runner failed. Check project dependencies and worker availability.');
  process.exitCode = 1;
});
