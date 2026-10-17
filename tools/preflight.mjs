import os from 'node:os';
import { readFile, stat, access } from 'node:fs/promises';
import { constants } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
export function assessRuntime({ nodeVersion, platform, arch, memoryBytes }) {
  const checks = [];
  const major = Number(nodeVersion.split('.')[0]);
  checks.push({ name: 'Node.js', level: major >= 20 ? 'pass' : 'error', detail: `${nodeVersion}；最低要求20` });
  checks.push({ name: '系统', level: platform === 'linux' ? 'pass' : 'warning', detail: platform === 'linux' ? 'Linux；仍需实板验证' : `${platform}仅作开发/仿真，不是树莓派部署验收` });
  checks.push({ name: '架构', level: arch === 'arm64' ? 'pass' : 'warning', detail: `${arch}；树莓派推荐64位arm64` });
  checks.push({ name: '内存', level: memoryBytes >= 1024 ** 3 ? 'pass' : 'warning', detail: `${(memoryBytes / 1024 ** 3).toFixed(2)} GiB；不是视觉模型性能保证` });
  return checks;
}
export async function inspectHost(root = ROOT, { dataDir = process.env.ROBOT_DATA_DIR ?? path.join(root, 'web', '.dual-data') } = {}) {
  const checks = assessRuntime({ nodeVersion: process.versions.node, platform: process.platform, arch: process.arch, memoryBytes: os.totalmem() });
  const required = ['web/dual-server.mjs', 'web/navigation-service.mjs', 'web/server.mjs', 'web/public/dual.html', 'web/public/dual.js', 'web/public/dual.css', 'web/public/core/config.js', 'web/public/core/geometry.js', 'web/public/core/planner.js', 'web/public/core/simulation.js', 'nodes/m10_client.py'];
  for (const name of required) {
    try { if (!(await stat(path.join(root, name))).isFile()) throw new Error(); }
    catch { checks.push({ name: '文件', level: 'error', detail: `${name} 缺失或不是普通文件` }); }
  }
  try {
    if (typeof dataDir !== 'string' || !dataDir.trim() || /[\x00-\x1f]/.test(dataDir)) throw new Error('invalid data path');
    let parent = path.resolve(dataDir);
    while (true) {
      try { if (!(await stat(parent)).isDirectory()) throw new Error('not directory'); break; }
      catch (error) {
        if (error.code !== 'ENOENT' || path.dirname(parent) === parent) throw error;
        parent = path.dirname(parent);
      }
    }
    await access(parent, constants.W_OK);
    checks.push({ name: '数据目录', level: 'pass', detail: '所选数据目录或最近现有父目录可写；自检不创建数据' });
  } catch { checks.push({ name: '数据目录', level: 'error', detail: '所选数据路径无效或不可写；请使用自己拥有的独立数据目录' }); }
  let osRelease = null;
  if (process.platform === 'linux') {
    try {
      const raw = await readFile('/etc/os-release', 'utf8');
      osRelease = raw.split('\n').find(line => line.startsWith('PRETTY_NAME='))?.slice(12).replace(/^"|"$/g, '') || '未知Linux';
    } catch { osRelease = '未能读取系统版本'; }
  }
  const interfaces = Object.entries(os.networkInterfaces()).flatMap(([name, values]) => (values || []).filter(v => !v.internal && v.family === 'IPv4').map(v => ({ name, address: v.address, netmask: v.netmask, linkLocal: v.address.startsWith('169.254.') })));
  if (interfaces.some(v => v.linkLocal)) checks.push({ name: '链路本地地址', level: 'warning', detail: '发现169.254地址；不能直接按192.168示例启动，先配置两板独立车内网段' });
  checks.push({ name: '网络隔离', level: 'warning', detail: '自检不能证明网卡隔离；不能把校园Wi-Fi当作隔离明文联调网络' });
  return { version: 1, simulationOnly: true, hardwareEnabled: false, osRelease, checks, interfaces, ok: !checks.some(c => c.level === 'error') };
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv.slice(2).some(a => a !== '--json')) throw new Error('仅支持 --json');
  const result = await inspectHost();
  if (process.argv.includes('--json')) console.log(JSON.stringify(result, null, 2));
  else {
    console.log('Robot Nav 只读部署自检（不安装、不改IP、不读密钥、不启用硬件）');
    if (result.osRelease) console.log(result.osRelease);
    for (const c of result.checks) console.log(`[${c.level.toUpperCase()}] ${c.name}: ${c.detail}`);
    for (const i of result.interfaces) console.log(`网卡 ${i.name}: ${i.address} / ${i.netmask}`);
  }
  process.exitCode = result.ok ? 0 : 1;
}
