// One Playwright WebSocket and bounded, worker-initiated test connections.
// Only ports explicitly listed by the runner can reach its loopback.
const net = require('node:net');
const readline = require('node:readline');
module.exports = function tunnel(input, output, ws, ports, worker) {
  const streams = new Map();
  const listeners = [];
  const send = (id, op, data = '') => {
    if (!output.destroyed && !output.writableEnded)
      output.write(JSON.stringify([id, op, data]) + '\n');
  };
  function attach(id, s) {
    streams.set(id, s);
    s.on('data', (data) => {
      send(id, 'data', data.toString('base64'));
      if (output.writableLength > 4194304) {
        s.pause();
        output.once('drain', () => s.resume());
      }
    });
    s.on('error', () => s.destroy());
    s.on('close', () => {
      if (streams.delete(id)) send(id, 'closed');
      if (!id) finish();
    });
  }
  let ended = false;
  function finish() {
    if (ended) return;
    ended = true;
    for (const l of listeners) l.close();
    for (const s of streams.values()) s.destroy();
    output.end();
    input.destroy();
  }
  const lines = readline.createInterface({ input });
  let first = worker;
  lines.on('line', (line) => {
    if (first) {
      first = false;
      if (line !== 'GET /sandbox HTTP/1.1') finish();
      return;
    }
    try {
      const [id, op, payload] = JSON.parse(line);
      if (!Number.isSafeInteger(id) || id < 0) return finish();
      if (
        op === 'open' &&
        !worker &&
        id > 0 &&
        !streams.has(id) &&
        streams.size < 128 &&
        ports.has(payload)
      ) {
        attach(id, net.createConnection(ports.get(payload), '127.0.0.1'));
        return;
      }
      const s = streams.get(id);
      if (!s) {
        if (op === 'open') send(id, 'closed');
        return;
      }
      if (op === 'closed') s.end();
      else if (
        op === 'data' &&
        typeof payload === 'string' &&
        payload.length <= 100000 &&
        s.writableLength < 8388608
      )
        s.write(Buffer.from(payload, 'base64'));
      else finish();
    } catch {
      finish();
    }
  });
  input.on('error', finish);
  output.on('error', finish);
  lines.on('close', finish);
  attach(0, ws);
  if (worker) {
    let seq = 0;
    for (const port of ports.keys()) {
      const l = net.createServer((client) => {
        if (streams.size >= 128) return client.destroy();
        attach(++seq, client);
        send(seq, 'open', port);
      });
      listeners.push(l);
      l.listen(port, '127.0.0.1');
    }
  }
};
