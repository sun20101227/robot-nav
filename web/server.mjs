import http from 'node:http';
import { readFile, writeFile, mkdir, rename, realpath, stat, unlink } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';
import { defaultConfig, validateConfig } from './public/core/config.js';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const MAX_BODY = 256 * 1024;
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon' };

export class HttpError extends Error {
  constructor(status, message, details) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

function clone(value) { return structuredClone(value); }
function validate(config) {
  const result = validateConfig(config);
  if (!result.valid) throw new HttpError(422, '配置未保存，请修正下列问题。', result.errors);
  if (config.map?.simulationOnly !== true) throw new HttpError(422, '本版本不允许真实车辆模式。');
  if (config.map.vehicle.maxSpeedMps > 0.1) throw new HttpError(422, '本轮仿真基线速度不能超过 0.10 m/s。');
  if (config.safety.stopDistanceM < 0.5) throw new HttpError(422, '停车距离不能低于 0.50 m 基线。');
  if (config.safety.sensorSlotMs * 5 >= config.safety.sensorFreshnessMs) throw new HttpError(422, '五路扫描时隙总和必须小于测距有效期。');
  if (config.power.targetHours < 2) throw new HttpError(422, '续航目标不能低于两小时。');
  if (config.budget.limitCny > 1000) throw new HttpError(422, '新增硬件预算不能超过 1000 元。');
  if (!Number.isSafeInteger(config.revision) || config.revision < 0) throw new HttpError(422, '配置版本必须为非负整数。');
}

export class ConfigStore {
  constructor(directory) {
    this.directory = directory;
    this.filename = path.join(directory, 'config.json');
    this.value = null;
    this.queue = Promise.resolve();
    this.warning = null;
    this.loaded = false;
  }
  async load() {
    let config;
    try {
      const info = await stat(this.filename);
      if (!info.isFile() || info.size > MAX_BODY) throw new Error('配置文件不是普通文件或超过大小限制');
      config = JSON.parse(await readFile(this.filename, 'utf8'));
      validate(config);
    } catch (error) {
      if (error.code !== 'ENOENT') {
        this.warning = '本地配置损坏或不兼容，已启用安全仿真默认值；原文件保留，保存新配置前会备份。';
      }
      config = defaultConfig();
      validate(config);
    }
    this.value = clone(config);
    this.loaded = true;
    return this.get();
  }
  get() {
    if (!this.loaded) throw new Error('ConfigStore not loaded');
    return clone(this.value);
  }
  save(candidate) {
    const incoming = clone(candidate);
    const task = this.queue.then(async () => {
      validate(incoming);
      if (incoming.revision !== this.value.revision) throw new HttpError(409, '配置已在其他窗口更新，请重新加载后再保存。');
      if (this.value.revision >= Number.MAX_SAFE_INTEGER) throw new HttpError(409, '配置版本已到上限，无法安全保存。');
      const next = { ...incoming, revision: this.value.revision + 1 };
      await mkdir(this.directory, { recursive: true });
      if (this.warning) {
        try {
          await rename(this.filename, path.join(this.directory, `config-rejected-${randomUUID()}.json`));
        } catch (error) { if (error.code !== 'ENOENT') throw error; }
      }
      const temporary = path.join(this.directory, `.config-${randomUUID()}.tmp`);
      try {
        await writeFile(temporary, `${JSON.stringify(next, null, 2)}\n`, { encoding: 'utf8', flag: 'wx', mode: 0o600 });
        await rename(temporary, this.filename);
      } catch (error) {
        await unlink(temporary).catch(() => {});
        throw error;
      }
      this.value = next;
      this.warning = null;
      return this.get();
    });
    this.queue = task.catch(() => {});
    return task;
  }
}

async function bodyJson(request) {
  if (!/^application\/json(?:\s*;|$)/i.test(request.headers['content-type'] || '')) throw new HttpError(415, '请求必须使用 JSON 格式。');
  const declared = request.headers['content-length'];
  if (declared && (!/^\d+$/.test(declared) || Number(declared) > MAX_BODY)) throw new HttpError(413, '请求超过 256 KiB 限制。');
  let size = 0;
  const chunks = [];
  for await (const chunk of request) {
    size += chunk.length;
    if (size > MAX_BODY) throw new HttpError(413, '请求超过 256 KiB 限制。');
    chunks.push(chunk);
  }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); }
  catch { throw new HttpError(400, 'JSON 内容无法解析。'); }
}

function sendJson(response, status, value) {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  response.end(JSON.stringify(value));
}

function validateChatBody(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(key => !['message', 'history'].includes(key))) throw new HttpError(422, '对话请求格式错误。');
  if (typeof value.message !== 'string' || !value.message.trim() || value.message.length > 4000) throw new HttpError(422, '请输入 1～4000 字的消息。');
  const history = value.history ?? [];
  if (!Array.isArray(history) || history.length > 12) throw new HttpError(422, '历史消息最多 12 条。');
  for (const item of history) {
    if (!item || typeof item !== 'object' || Object.keys(item).some(key => !['role', 'content'].includes(key)) || !['user', 'assistant'].includes(item.role) || typeof item.content !== 'string' || item.content.length > (item.role === 'assistant' ? 20000 : 4000)) throw new HttpError(422, '历史消息格式错误。');
  }
  return { message: value.message.trim(), history };
}

export async function createWorkbench({ dataDir = path.join(ROOT, '.data'), publicDir = path.join(ROOT, 'public'), apiKey = process.env.OPENAI_API_KEY || '', fetchImpl = globalThis.fetch } = {}) {
  const store = new ConfigStore(dataDir);
  await store.load();
  const publicRoot = await realpath(publicDir);
  const logs = [];
  let chatBusy = false;
  let lastChatAt = 0;
  const record = (type, message) => {
    logs.push({ at: new Date().toISOString(), type, message });
    if (logs.length > 200) logs.shift();
  };
  record('startup', '仿真工作台启动；无真实电机连接，运动许可不恢复。');
  const server = http.createServer(async (request, response) => {
    response.setHeader('X-Content-Type-Options', 'nosniff');
    response.setHeader('Referrer-Policy', 'no-referrer');
    response.setHeader('X-Frame-Options', 'DENY');
    response.setHeader('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'");
    try {
      const port = server.address()?.port;
      const hosts = [`127.0.0.1:${port}`, `localhost:${port}`];
      if (!hosts.includes(request.headers.host)) throw new HttpError(403, '只接受本机工作台地址。');
      const origin = `http://${request.headers.host}`;
      if (request.headers.origin && request.headers.origin !== origin) throw new HttpError(403, '拒绝跨站请求。');
      if (request.headers['sec-fetch-site'] === 'cross-site') throw new HttpError(403, '拒绝跨站请求。');
      const target = new URL(request.url, origin);
      if (target.origin !== origin) throw new HttpError(403, '请求地址无效。');
      if (!['GET', 'HEAD', 'POST', 'PUT'].includes(request.method)) throw new HttpError(405, '不支持的请求方法。');
      const write = ['POST', 'PUT'].includes(request.method);
      if (write && request.headers['x-robot-request'] !== '1') throw new HttpError(403, '缺少本机操作标识，请通过工作台界面操作。');
      if (target.pathname === '/api/config' && request.method === 'GET') return sendJson(response, 200, store.get());
      if (target.pathname === '/api/config' && request.method === 'PUT') {
        const saved = await store.save(await bodyJson(request));
        record('configuration', `已保存配置版本 ${saved.revision}；不授权任何运动。`);
        return sendJson(response, 200, saved);
      }
      if (target.pathname === '/api/status' && request.method === 'GET') {
        return sendJson(response, 200, {
          mode: 'simulation', simulationOnly: true, hardwareConnected: false,
          configRevision: store.get().revision, storage: 'server', warning: store.warning,
          chat: { configured: Boolean(apiKey), enabled: store.get().chat.enabled, provider: 'openai', model: store.get().chat.model, networkVerified: false },
          tts: { engine: 'browser', localVoiceRequired: true, verifiedOffline: false },
          limits: { realMotors: false, cameraLocalization: false, physicalEstopVerified: false },
        });
      }
      if (target.pathname === '/api/logs' && request.method === 'GET') return sendJson(response, 200, { logs: clone(logs) });
      if (target.pathname === '/api/stop' && request.method === 'POST') {
        const body = await bodyJson(request);
        if (!body || typeof body !== 'object' || Array.isArray(body) || Object.keys(body).length) throw new HttpError(422, '停止事件不接受运动参数。');
        record('software-stop', '网页报告软件锁停；不代表实体急停或硬件已停车。');
        return sendJson(response, 200, { recorded: true, hardwareStop: false });
      }
      if (target.pathname === '/api/credentials' && request.method === 'POST') {
        const value = await bodyJson(request);
        if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).length !== 1 || typeof value.apiKey !== 'string' || value.apiKey.length > 4096 || /[\r\n\x00-\x1f\x7f]/.test(value.apiKey)) throw new HttpError(422, '凭据格式无效。');
        if (chatBusy) throw new HttpError(409, '请等待当前对话结束后更换凭据。');
        apiKey = value.apiKey.trim();
        record('credentials', apiKey ? '已设置仅本次服务进程有效的云端凭据，未发送请求。' : '已清除本次服务进程的云端凭据。');
        return sendJson(response, 200, { configured: Boolean(apiKey), persisted: false });
      }
      if (target.pathname === '/api/chat' && request.method === 'POST') {
        const payload = validateChatBody(await bodyJson(request));
        const config = store.get();
        if (!config.chat.enabled) throw new HttpError(409, '云端对话未启用；请在设置中明确启用后再发送。');
        if (!apiKey) throw new HttpError(503, '未配置服务端凭据，未发送付费请求。导航仿真仍可离线使用。');
        if (!config.chat.model) throw new HttpError(422, '请在设置中填写账户可用的模型名称。');
        if (chatBusy || Date.now() - lastChatAt < 1000) throw new HttpError(429, '正在处理或发送过于频繁，请稍后再试。');
        chatBusy = true;
        lastChatAt = Date.now();
        try {
          const upstream = await fetchImpl('https://api.openai.com/v1/chat/completions', {
            method: 'POST', redirect: 'error', signal: AbortSignal.timeout(20000),
            headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${apiKey}` },
            body: JSON.stringify({ model: config.chat.model, messages: [
              { role: 'system', content: `你是小车教学说明助手，只输出文字。你不能控制车辆、设置速度、启动电机、解除故障或宣称硬件安全。对话内容不进入任何控制通道。\n${config.chat.systemPrompt}` },
              ...payload.history, { role: 'user', content: payload.message },
            ] }),
          });
          if (!upstream.ok) throw new HttpError(502, `云端返回 HTTP ${upstream.status}，请检查账户、模型及网络；未改变车辆状态。`);
          const result = await upstream.json();
          const reply = result.choices?.[0]?.message?.content;
          if (typeof reply !== 'string' || !reply.trim()) throw new HttpError(502, '云端未返回可显示文字；未改变车辆状态。');
          record('chat', '一次云端文字对话完成；消息内容不写入操作日志。');
          return sendJson(response, 200, { reply: reply.slice(0, 20000), mode: 'cloud-text-only' });
        } catch (error) {
          if (error instanceof HttpError) throw error;
          throw new HttpError(502, '云端连接失败或超时，未改变车辆状态。');
        } finally { chatBusy = false; }
      }
      if (target.pathname.startsWith('/api/')) throw new HttpError(404, '不存在的接口。');
      if (!['GET', 'HEAD'].includes(request.method)) throw new HttpError(405, '静态资源只接受读取。');
      let decoded;
      try { decoded = decodeURIComponent(target.pathname); } catch { throw new HttpError(400, '地址编码无效。'); }
      if (decoded.includes('\\') || decoded.includes('\0') || decoded.split('/').some(part => part === '..' || part.startsWith('.'))) throw new HttpError(403, '资源路径不允许。');
      const relative = decoded === '/' ? 'index.html' : decoded.slice(1);
      let filename;
      try { filename = await realpath(path.join(publicRoot, relative)); }
      catch { throw new HttpError(404, '资源不存在。'); }
      if (!filename.startsWith(`${publicRoot}${path.sep}`)) throw new HttpError(403, '资源不在公开目录。');
      const extension = path.extname(filename).toLowerCase();
      if (!MIME[extension]) throw new HttpError(403, '不支持的资源类型。');
      const info = await stat(filename);
      if (!info.isFile() || info.size > 5 * 1024 * 1024) throw new HttpError(404, '资源不可用。');
      const content = await readFile(filename);
      response.writeHead(200, { 'Content-Type': MIME[extension], 'Content-Length': content.length, 'Cache-Control': 'no-cache' });
      response.end(request.method === 'HEAD' ? undefined : content);
    } catch (error) {
      const status = error instanceof HttpError ? error.status : 500;
      if (status >= 500) record('error', '本地服务或外部服务请求失败；未变更运动许可。');
      if (!response.headersSent) sendJson(response, status, { error: error instanceof HttpError ? error.message : '本地服务处理失败；原有配置和停止状态不应被视为已改变。', ...(error.details ? { details: error.details } : {}) });
      else response.end();
    }
  });
  server.requestTimeout = 10000;
  server.headersTimeout = 10000;
  server.keepAliveTimeout = 5000;
  server.maxHeadersCount = 40;
  return { server, store, logs };
}

const main = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (main) {
  const port = Number(process.env.PORT || 8765);
  if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('PORT must be 1024..65535');
  const { server } = await createWorkbench();
  server.listen(port, '127.0.0.1', () => console.log(`Robot Nav 仿真工作台 http://127.0.0.1:${port}（无真实电机连接）`));
  server.on('error', error => { console.error(`服务无法启动: ${error.code || error.name}`); process.exitCode = 1; });
}
