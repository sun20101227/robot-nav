import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { resolveDataDir, launchDual, handleCliSignals } from '../web/dual-server.mjs';
import { inspectHost } from './preflight.mjs';

const dataDir = resolveDataDir();
const preflight = await inspectHost(undefined, { dataDir });
if (!preflight.ok) throw new Error(preflight.checks.filter(c => c.level === 'error').map(c => c.detail).join('；'));

let options={};
try { options=JSON.parse(await readFile(path.join(dataDir,'launch.json'),'utf8')); }
catch(error){if(error.code!=='ENOENT')throw new Error('启动设置损坏，请重新运行dual-setup向导');}
if (!options || typeof options !== 'object' || Array.isArray(options) || Object.hasOwn(options, 'dataDir')) throw new Error('启动设置不能重定向数据目录；使用ROBOT_DATA_DIR');
handleCliSignals(await launchDual({...options, dataDir}));
