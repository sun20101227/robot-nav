const TYPES = new Set(['obstacle', 'localization', 'sensor', 'communication', 'estop']);
export const LATCH_KEY = 'robot-nav-simulation-latch-v1';

export function readLatch(storage) {
  const raw = storage.getItem(LATCH_KEY);
  if (!raw) return null;
  const value = JSON.parse(raw);
  if (!value || typeof value !== 'object' || Array.isArray(value) || value.version !== 1 || typeof value.reason !== 'string' || value.reason.length > 1000 || !Array.isArray(value.faults) || value.faults.length > 5 || value.faults.some(type => !TYPES.has(type))) throw new Error('故障锁存记录损坏，保持停止。');
  return value;
}

export function persistLatch(storage, snapshot) {
  if (snapshot.state !== 'LOCKED') return;
  const next = JSON.stringify({ version: 1, reason: String(snapshot.reason || '未清除的故障锁停').slice(0, 1000), faults: snapshot.faults.filter(type => TYPES.has(type)) });
  if (storage.getItem(LATCH_KEY) !== next) storage.setItem(LATCH_KEY, next);
}

export function restoreLatch(storage, simulation) {
  const value = readLatch(storage);
  if (!value) return simulation.snapshot();
  for (const fault of value.faults) simulation.injectFault(fault);
  return simulation.stop(`上次锁停尚未人工清除：${value.reason}`);
}

export function clearStoredLatch(storage) {
  storage.removeItem(LATCH_KEY);
  if (storage.getItem(LATCH_KEY) !== null) throw new Error('故障锁存未能清除，保持停止。');
}
