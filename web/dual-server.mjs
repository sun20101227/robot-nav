import http from 'node:http';
import https from 'node:https';
import { writeFileSync, renameSync, openSync, fsyncSync, closeSync } from 'node:fs';
import { readFile, mkdir, writeFile, rename, realpath, stat } from 'node:fs/promises';
import { randomBytes, timingSafeEqual } from 'node:crypto';
import { isIP } from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { ConfigStore } from './server.mjs';
import { NavigationService, ServiceError, defaultNodes } from './navigation-service.mjs';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
export const DUAL_DATA = path.join(ROOT, '.dual-data');
export function resolveDataDir(value, env = process.env) {
  const directory = value ?? env.ROBOT_DATA_DIR ?? DUAL_DATA;
  if (typeof directory !== 'string' || !directory.trim() || /[\x00-\x1f]/.test(directory)) throw new Error('数据目录必须是有效路径');
  return path.resolve(directory);
}
export function capabilities(role) {
  const operations = {
    assistant: ['get_navigation_state', 'propose_navigation_goal', 'stop_navigation'],
    controller: ['read_state', 'read_config', 'save_config', 'acquire_control', 'control', 'manage_nodes', 'read_logs'],
    node: ['read_own_view', 'report_own_status'],
  };
  return { apiVersion: '1.0', mode: 'network-simulation', hardwareEnabled: false, role,
    operations: operations[role].slice(), units: { position: 'm', angle: 'rad', duration: 'ms' },
    limits: { proposalTtlMs: 30000, controlLeaseMs: 1500 }, requiresHumanApproval: true };
}
export function allowedBind(host) {
  if (isIP(host) !== 4) return false;
  const [a,b] = host.split('.').map(Number);
  return a === 127 || a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
}
export async function loadAccess(directory) {
  await mkdir(directory, { recursive: true });
  const filename = path.join(directory, 'access.json');
  try {
    const value = JSON.parse(await readFile(filename, 'utf8'));
    const keys = ['controller', ...defaultNodes().map(n => n.id)];
    if (!value || Object.keys(value).length !== 9 || keys.some(k => typeof value[k] !== 'string' || !/^[a-f0-9]{64}$/.test(value[k])) || new Set(Object.values(value)).size !== 9) throw new Error('Invalid access file');
    return value;
  } catch (error) {
    if (error.code !== 'ENOENT') throw new Error('配对凭据文件损坏，拒绝启动；请保留文件并人工恢复');
    const value = Object.fromEntries(['controller', ...defaultNodes().map(n=>n.id)].map(k => [k, randomBytes(32).toString('hex')]));
    await writeFile(filename, `${JSON.stringify(value, null, 2)}\n`, { flag: 'wx', mode: 0o600 });
    return value;
  }
}
export async function loadAssistantToken(directory) {
  await mkdir(directory, { recursive: true });
  const filename = path.join(directory, 'assistant.token');
  try {
    const token = (await readFile(filename, 'utf8')).trim();
    if (!/^[a-f0-9]{64}$/.test(token)) throw new Error('Invalid assistant token');
    return token;
  } catch (error) {
    if (error.code !== 'ENOENT') throw new Error('助手凭据损坏，拒绝启动；请保留文件并人工恢复');
    const token = randomBytes(32).toString('hex');
    await writeFile(filename, `${token}\n`, { flag: 'wx', mode: 0o600 });
    return token;
  }
}
function sameToken(a, b) {
  return typeof a === 'string' && typeof b === 'string' && a.length === b.length && timingSafeEqual(Buffer.from(a), Buffer.from(b));
}
async function readJson(req) {
  if (!/^application\/json(?:\s*;|$)/i.test(req.headers['content-type'] || '')) throw new ServiceError(415, '需要JSON请求');
  if (Number(req.headers['content-length'] || 0) > 262144) throw new ServiceError(413, '请求过大');
  const chunks = []; let size = 0;
  for await (const chunk of req) { size += chunk.length; if (size > 262144) throw new ServiceError(413, '请求过大'); chunks.push(chunk); }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw new ServiceError(400, 'JSON无效'); }
}
function json(res, code, body) { res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' }); res.end(JSON.stringify(body)); }

export async function createDualServer({ dataDir, bind = '127.0.0.1', insecure = false, tls = null, access, now, autoTick = true } = {}) {
  dataDir = resolveDataDir(dataDir);
  if (!allowedBind(bind)) throw new Error('只能显式绑定车内私网IPv4或回环地址，禁止0.0.0.0');
  if (!bind.startsWith('127.') && !tls && !insecure) throw new Error('车内明文仿真需明确允许隔离联调；否则配置TLS');
  const credentials = access || await loadAccess(dataDir);
  const assistantToken = await loadAssistantToken(dataDir);
  if (Object.values(credentials).some(token => sameToken(token, assistantToken))) throw new Error('助手凭据必须独立于控制及节点凭据');
  const store = new ConfigStore(dataDir); await store.load();
  let metadata = defaultNodes();
  const metaFile = path.join(dataDir, 'nodes.json');
  try {
    const stored = JSON.parse(await readFile(metaFile, 'utf8'));
    if (!Array.isArray(stored) || stored.length !== 8) throw new Error('节点设置损坏');
    metadata = metadata.map(n => {
      const v = stored.find(s => s.id === n.id);
      if (!v || Object.keys(v).some(k=>!['id','label','enabled'].includes(k)) || typeof v.label !== 'string' || !v.label.trim() || v.label.length > 40 || /[\p{C}\p{Zl}\p{Zp}]/u.test(v.label) || typeof v.enabled !== 'boolean') throw new Error('节点设置损坏');
      return {...n,label:v.label,enabled:v.enabled};
    });
  } catch (error) { if (error.code !== 'ENOENT') throw error; }
  const nav = new NavigationService(store.get(), { ...(now ? {now} : {}), nodes: metadata });
  nav.configurationWarning = store.warning;
  const faultFile = path.join(dataDir,'faults.json');
  await mkdir(dataDir,{recursive:true});
  try {
    const prior = JSON.parse(await readFile(faultFile,'utf8'));
    if (!Array.isArray(prior.faults) || prior.faults.length>5 || prior.faults.some(f=>!['obstacle','localization','sensor','communication','estop'].includes(f))) throw new Error('fault record invalid');
    for(const f of prior.faults) nav.sim.injectFault(f);
  } catch(error) { if(error.code!=='ENOENT'){nav.storageError=true;nav.sim.stop('故障记录损坏，需维护后启动');} }
  let lastFaults = null;
  nav.persist = snapshot => {
    const content=JSON.stringify({faults:snapshot.faults});
    if(content===lastFaults)return;
    const temp=faultFile+'.tmp';
    const fd=openSync(temp,'w',0o600);try{writeFileSync(fd,content);fsyncSync(fd);}finally{closeSync(fd);}
    renameSync(temp,faultFile);lastFaults=content;
  };
  let mutation = false;
  const rates = new Map();
  const root = await realpath(path.join(ROOT, 'public'));
  const staticFiles = new Set(['/dual.html','/dual.js','/dual.css','/styles.css','/core/config.js','/core/geometry.js']);
  const handler = async (req, res) => {
    res.setHeader('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'");
    res.setHeader('X-Content-Type-Options','nosniff'); res.setHeader('Referrer-Policy','no-referrer'); res.setHeader('X-Frame-Options','DENY');
    try {
      const port = server.address()?.port, protocol = tls ? 'https' : 'http';
      const allowed = [`${bind}:${port}`, ...(bind === '127.0.0.1' ? [`localhost:${port}`] : [])];
      if (!allowed.includes(req.headers.host)) throw new ServiceError(403,'Host不允许');
      const origin = `${protocol}://${req.headers.host}`;
      if (req.headers.origin && req.headers.origin !== origin || req.headers['sec-fetch-site'] === 'cross-site') throw new ServiceError(403,'不允许跨源请求');
      const url = new URL(req.url, origin);
      if (url.origin !== origin || url.search) throw new ServiceError(400,'地址不能含凭据或查询参数');
      const route = url.pathname === '/' ? '/dual.html' : url.pathname;
      if (!route.startsWith('/api/')) {
        if (req.method !== 'GET' || !staticFiles.has(route)) throw new ServiceError(404,'资源不存在');
        const file = await realpath(path.join(root, route.slice(1)));
        if (!file.startsWith(root + path.sep) || !(await stat(file)).isFile()) throw new ServiceError(404,'资源不存在');
        const body = await readFile(file);
        const mime = route.endsWith('.css') ? 'text/css' : route.endsWith('.js') ? 'text/javascript' : 'text/html';
        res.writeHead(200, {'Content-Type':`${mime}; charset=utf-8`,'Cache-Control':'no-cache'}); res.end(body); return;
      }
      const token = req.headers.authorization?.match(/^Bearer ([a-f0-9]{64})$/)?.[1];
      const identity = sameToken(token, assistantToken) ? 'assistant' : Object.entries(credentials).find(([,v])=>sameToken(token,v))?.[0];
      if (!identity) throw new ServiceError(401,'请输入有效配对令牌');
      const nodeRoute = route.startsWith('/api/node/');
      const assistantRoute = route.startsWith('/api/assistant/');
      const role = identity === 'assistant' ? 'assistant' : identity === 'controller' ? 'controller' : 'node';
      const capabilityRoute = route === '/api/capabilities' && req.method === 'GET';
      if (!capabilityRoute && ((role === 'assistant' && !assistantRoute) || (role !== 'assistant' && assistantRoute) ||
          (role === 'node' && !nodeRoute) || (role === 'controller' && nodeRoute))) throw new ServiceError(403,'该身份没有接口权限');
      // Ordinary assistant traffic must not consume permission to stop.
      const assistantStop = role === 'assistant' && route === '/api/assistant/stop' && req.method === 'POST';
      if (!assistantStop) {
        const time = Date.now(), rate = rates.get(identity);
        if (!rate || time - rate.start > 1000) rates.set(identity,{start:time,count:1});
        else if (++rate.count > (identity === 'controller' ? 40 : 6)) throw new ServiceError(429,'请求过于频繁');
      }
      if (!['GET','POST','PUT'].includes(req.method)) throw new ServiceError(405,'方法不支持');
      if (req.method !== 'GET' && req.headers['x-robot-request'] !== '1') throw new ServiceError(403,'缺少操作标识');
      if (capabilityRoute) return json(res,200,capabilities(role));
      if (assistantRoute) {
        if (route === '/api/assistant/state' && req.method === 'GET') return json(res,200,nav.assistantState());
        if (route === '/api/assistant/goal' && req.method === 'POST') return json(res,200,nav.proposeGoal(await readJson(req)));
        if (route === '/api/assistant/stop' && req.method === 'POST') return json(res,200,nav.assistantStop(await readJson(req)));
        throw new ServiceError(404,'助手接口不存在');
      }
      if (nodeRoute) {
        if (route === '/api/node/view' && req.method === 'GET') return json(res,200,nav.view(identity));
        if (route === '/api/node/report' && req.method === 'POST') return json(res,200,nav.report(identity,await readJson(req)));
        throw new ServiceError(404,'节点接口不存在');
      }
      if (route === '/api/state' && req.method === 'GET') return json(res,200,nav.snapshot());
      if (route === '/api/config' && req.method === 'GET') return json(res,200,store.get());
      if (route === '/api/nodes' && req.method === 'GET') return json(res,200,{nodes:nav.nodeStates()});
      if (route === '/api/logs' && req.method === 'GET') return json(res,200,{logs:nav.events});
      if (route === '/api/lease' && req.method === 'POST') return json(res,200,nav.acquire(await readJson(req)));
      if (route === '/api/control' && req.method === 'POST') return json(res,200,nav.command(await readJson(req)));
      if (route === '/api/config' && req.method === 'PUT') {
        const value = await readJson(req);
        if (mutation) throw new ServiceError(409,'另一设置保存中');
        nav.beginConfig(value); mutation = true;
        try { const saved = await store.save(value.config); nav.endConfig(saved); nav.configurationWarning=null; return json(res,200,saved); }
        finally { nav.endConfig(); mutation = false; }
      }
      if (route === '/api/nodes' && req.method === 'PUT') {
        const value = nav.validateNodeUpdate(await readJson(req));
        if (mutation) throw new ServiceError(409,'另一设置保存中');
        mutation = true; nav.configBusy = true;
        try {
          const next = nav.nodeStates().map(n=>({id:n.id,label:n.id===value.id?value.label:n.label,enabled:n.id===value.id?value.enabled:n.enabled}));
          await mkdir(dataDir,{recursive:true});
          await writeFile(metaFile+'.tmp',JSON.stringify(next),{mode:0o600});
          await rename(metaFile+'.tmp',metaFile);
          return json(res,200,{nodes:nav.updateNode(value)});
        } finally { mutation = false; nav.configBusy = false; }
      }
      throw new ServiceError(404,'接口不存在');
    } catch (error) {
      if (!res.headersSent) json(res,error.status || 500,{error:error.status ? error.message : '服务处理失败，未授予运动许可'});
      else res.end();
    }
  };
  const server = tls ? https.createServer(tls, handler) : http.createServer(handler);
  server.requestTimeout=5000; server.headersTimeout=5000; server.keepAliveTimeout=2000; server.maxHeadersCount=30;
  const timer = autoTick ? setInterval(()=>{try{nav.tick();}catch{nav.shutdown();}},20) : null;
  timer?.unref();
  server.on('close',()=>{if(timer)clearInterval(timer);nav.shutdown();});
  return {server,nav,store,bind};
}

export function resolveLaunchOptions(options = {}, env = process.env) {
  if (!options || typeof options !== 'object' || Array.isArray(options) || Object.keys(options).some(k => !['bind','port','cert','key','insecure','dataDir'].includes(k))) throw new Error('启动设置字段无效，请重新运行配置向导');
  if (Object.hasOwn(options,'insecure') && typeof options.insecure !== 'boolean') throw new Error('insecure必须为布尔值，字符串不代表安全确认');
  for (const k of ['bind','cert','key']) if (Object.hasOwn(options,k) && typeof options[k] !== 'string') throw new Error(`${k}必须为字符串`);
  if (Object.hasOwn(options,'port') && (!Number.isInteger(options.port) || options.port<1024 || options.port>65535)) throw new Error('端口须在1024..65535');
  const bind = options.bind ?? env.ROBOT_BIND ?? '127.0.0.1';
  if (!allowedBind(bind)) throw new Error('监听地址必须为明确私网IPv4或回环地址');
  const portValue = options.port ?? env.PORT ?? 8766;
  if (typeof portValue === 'string' && !/^\d+$/.test(portValue)) throw new Error('环境端口必须是十进制整数');
  const port = Number(portValue);
  if (!Number.isInteger(port) || port<1024 || port>65535) throw new Error('端口须在1024..65535');
  const cert = options.cert ?? env.ROBOT_TLS_CERT ?? '', key = options.key ?? env.ROBOT_TLS_KEY ?? '';
  if (Boolean(cert)!==Boolean(key)) throw new Error('TLS证书与密钥必须同时设置');
  const insecure = options.insecure ?? env.ROBOT_ALLOW_INSECURE === '1';
  if (!bind.startsWith('127.') && !cert && !insecure) throw new Error('私网明文仿真必须明确确认隔离风险');
  if (Object.hasOwn(options,'dataDir') && typeof options.dataDir !== 'string') throw new Error('数据目录必须是有效路径');
  const dataDir = resolveDataDir(options.dataDir, env);
  return {bind,port,cert,key,insecure,dataDir};
}
export async function launchDual(options = {}) {
  const {bind,port,cert,key,insecure,dataDir} = resolveLaunchOptions(options);
  const tls = cert ? {cert:await readFile(cert),key:await readFile(key)} : null;
  const app = await createDualServer({bind,tls,insecure,dataDir});
  app.server.listen(port,bind,()=>console.log(`双主控权威仿真 ${tls?'https':'http'}://${bind}:${port}/dual.html；无真实动力。配对材料请运行 tools/dual-setup.mjs 查看。`));
  app.server.on('error',error=>{console.error(`启动失败 ${error.code || error.name}`);app.server.close();process.exitCode=1;});
  return app;
}
export function handleCliSignals(app) {
  const stop = () => { app.nav.shutdown(); app.server.close(); app.server.closeAllConnections(); };
  for (const signal of ['SIGINT','SIGTERM']) process.once(signal, stop);
  app.server.once('close', () => {
    for (const signal of ['SIGINT','SIGTERM']) process.removeListener(signal, stop);
  });
}
if(process.argv[1] && path.resolve(process.argv[1])===fileURLToPath(import.meta.url)) handleCliSignals(await launchDual());
