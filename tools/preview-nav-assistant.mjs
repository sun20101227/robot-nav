import { mkdtemp, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { createDualServer, loadAssistantToken } from '../web/dual-server.mjs';
import { defaultNodes } from '../web/navigation-service.mjs';

const dataDir = await mkdtemp(path.join(os.tmpdir(), 'nav-preview-'));
const access = { controller: 'a'.repeat(64), ...Object.fromEntries(defaultNodes().map((n,i) => [n.id, String(i+1).repeat(64)])) };
const app = await createDualServer({ dataDir, access });
const assistant = await loadAssistantToken(dataDir);
app.server.listen(8767, '127.0.0.1', () => {
  console.log('Disposable simulation preview on http://127.0.0.1:8767/dual.html; synthetic controller credential only.');
  console.log(`Temporary assistant token file: ${path.join(dataDir, 'assistant.token')}`);
});
const propose = async () => {
  const base = 'http://127.0.0.1:8767';
  const headers = { Authorization: `Bearer ${assistant}`, 'Content-Type': 'application/json', 'X-Robot-Request': '1' };
  const response = await fetch(`${base}/api/assistant/state`, { headers });
  const state = await response.json();
  if (!state.pendingGoal && state.state !== 'RUNNING' && state.state !== 'READY') {
    await fetch(`${base}/api/assistant/goal`, { method: 'POST', headers,
      body: JSON.stringify({ bootId: state.bootId, configRevision: state.configRevision, target: [2,1] }) });
  }
};
const timer = setInterval(() => propose().catch(() => {}), 5000);
for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => {
  clearInterval(timer); app.nav.shutdown(); app.server.closeAllConnections();
  app.server.close(() => { rm(dataDir, { recursive: true, force: true }).catch(() => {}); });
});
