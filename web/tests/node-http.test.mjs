import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
import os from 'node:os';
import path from 'node:path';
import { createDualServer, loadAccess } from '../dual-server.mjs';

const nodesDir = fileURLToPath(new URL('../../nodes/', import.meta.url));
const pythonProbe = `
import sys, json
sys.path.insert(0, sys.argv[1])
import m10_client as m
credentials = json.load(sys.stdin)
endpoint = m.parse_server(sys.argv[2])
for i in range(1, 9):
    node_id = 'M10-%02d' % i
    class TestSampler:
        def sample(self):
            return m.Sample(120, None, None)
    client = m.NodeClient(node_id, m.HttpTransport(endpoint, credentials[node_id]), sampler=TestSampler())
    ok, output = client.cycle()
    if not ok:
        raise RuntimeError(output)
    print(node_id + ' HTTP view/report PASS')
`;

test('eight Python clients exchange boot-fenced reports over actual loopback HTTP', async t => {
  const dir = await mkdtemp(path.join(os.tmpdir(), 'robot-python-http-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const access = await loadAccess(dir);
  const app = await createDualServer({ dataDir: dir, access, autoTick: false });
  app.server.listen(0, '127.0.0.1');
  await once(app.server, 'listening');
  t.after(async () => { app.server.closeAllConnections(); await new Promise(resolve => app.server.close(resolve)); });
  // Windows `python` may be the Microsoft Store stub; prefer the py launcher there.
  const [python, prefix] = process.env.PYTHON ? [process.env.PYTHON, []] : process.platform === 'win32' ? ['py', ['-3']] : ['python3', []];
  const child = spawn(python, [...prefix, '-I', '-c', pythonProbe, nodesDir, `http://127.0.0.1:${app.server.address().port}`], { stdio: ['pipe','pipe','pipe'] });
  const timer = setTimeout(() => child.kill(), 20000);
  let output = '', errors = '';
  child.stdout.on('data', chunk => { output += chunk; });
  child.stderr.on('data', chunk => { errors += chunk; });
  child.stdin.end(JSON.stringify(access));
  try {
    const [code] = await once(child, 'close');
    assert.equal(code, 0, errors);
    assert.equal(output.match(/HTTP view\/report PASS/g)?.length, 8);
    const states = app.nav.nodeStates();
    assert.equal(states.filter(n => n.online).length, 8);
    assert.ok(states.every(n => n.report.bootId === app.nav.bootId));
    assert.equal(app.nav.snapshot().simulation.state, 'LOCKED');
  } finally { clearTimeout(timer); }
});
