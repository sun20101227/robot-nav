// Runs the real-SDK MCP live checks against a disposable loopback navigation server.
// Usage: node tools/run-live-nav-tests.mjs --python <venv python> [--server kotlin|node] [--vtuber-source <Open-LLM-VTuber dir>]
//   kotlin (default): the Kotlin NavAuthority simulator (tools/nav-sim.ps1 build, nav-core/build/core-checks.jar)
//   node: the legacy dual-server.mjs reference implementation
// Uses a temporary data directory and a synthetic controller credential only.
import { mkdtemp, rm, writeFile, readdir } from 'node:fs/promises';
import { randomBytes } from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { createDualServer } from '../web/dual-server.mjs';
import { defaultNodes } from '../web/navigation-service.mjs';

const { values } = parseArgs({ options: { python: { type: 'string' }, server: { type: 'string', default: 'kotlin' }, 'vtuber-source': { type: 'string' } } });
if (!values.python) { console.error('需要 --python 指向已安装MCP SDK的解释器'); process.exit(2); }
if (!['kotlin', 'node'].includes(values.server)) { console.error('--server 只能是 kotlin 或 node'); process.exit(2); }
const tools = path.dirname(fileURLToPath(import.meta.url));
const root = path.dirname(tools);
const dataDir = await mkdtemp(path.join(os.tmpdir(), 'nav-live-'));
const tokenFile = path.join(dataDir, 'assistant.token');
// test_nav_live.py acts as the human controller with this synthetic credential.
const controller = 'a'.repeat(64);

async function freePort() {
  const s = net.createServer(); s.listen(0, '127.0.0.1'); await once(s, 'listening');
  const { port } = s.address(); await new Promise(r => s.close(r)); return port;
}
async function waitFor(url, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try { const r = await fetch(`${url}/api/capabilities`); if (r.status === 401) return; } catch { /* not up yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('导航服务未在规定时间内启动');
}

let url, stopServer;
if (values.server === 'node') {
  const access = { controller, ...Object.fromEntries(defaultNodes().map((n, i) => [n.id, String(i + 1).repeat(64)])) };
  const app = await createDualServer({ dataDir, access });
  app.server.listen(0, '127.0.0.1'); await once(app.server, 'listening');
  url = `http://127.0.0.1:${app.server.address().port}`;
  stopServer = async () => { app.nav.shutdown(); app.server.closeAllConnections(); await new Promise(r => app.server.close(r)); };
} else {
  await writeFile(path.join(dataDir, 'access.json'), JSON.stringify({ controller, observer: randomBytes(32).toString('hex') }), { flag: 'wx', mode: 0o600 });
  const port = await freePort();
  // Relative classpath from the project root: Java mangles non-ASCII absolute paths on Windows.
  const kotlinDir = path.join(root, '.tools', 'kotlin');
  const jars = (await readdir(kotlinDir)).filter(d => /^(kotlin-stdlib|gson|nanohttpd)-/.test(d)).map(d => path.join('.tools', 'kotlin', d, `${d}.jar`));
  const cp = [path.join('nav-core', 'build', 'core-checks.jar'), ...jars].join(path.delimiter);
  const child = spawn('java', ['-Dfile.encoding=UTF-8', '-cp', cp, 'cn.robotnav.core.NavSimKt', '--port', String(port), '--data-dir', dataDir], { cwd: root, stdio: ['ignore', 'ignore', 'inherit'] });
  url = `http://127.0.0.1:${port}`;
  await waitFor(url, 20000);
  // On Windows `java` is often a launcher shim whose child is the real JVM: kill the whole tree.
  stopServer = async () => {
    if (process.platform === 'win32') spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
    else child.kill();
    await once(child, 'close').catch(() => {});
  };
}

function run(script, extra = []) {
  return new Promise(resolve => {
    const child = spawn(values.python, ['-I', '-B', path.join(tools, script), '--url', url, '--token-file', tokenFile, ...extra], { stdio: ['ignore', 'inherit', 'inherit'] });
    const timer = setTimeout(() => child.kill(), 60000);
    child.on('close', code => { clearTimeout(timer); resolve(code); });
  });
}

let failed = 0;
try {
  console.log(`server: ${values.server}`);
  const live = await run('test_nav_live.py');
  console.log(`test_nav_live.py: ${live === 0 ? 'PASS' : `FAIL (${live})`}`);
  failed += live !== 0;
  if (values['vtuber-source']) {
    const vtuber = await run('test_vtuber_nav.py', ['--source', path.resolve(values['vtuber-source'])]);
    console.log(`test_vtuber_nav.py: ${vtuber === 0 ? 'PASS' : `FAIL (${vtuber})`}`);
    failed += vtuber !== 0;
  } else console.log('test_vtuber_nav.py: NOT RUN (未提供 --vtuber-source)');
} finally {
  await stopServer();
  await rm(dataDir, { recursive: true, force: true });
}
process.exitCode = failed ? 1 : 0;
