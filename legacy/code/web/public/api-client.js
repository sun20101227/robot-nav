import { defaultConfig, validateConfig } from './core/config.js';

const bridge = () => globalThis.RobotNative;
const headers = { 'Content-Type': 'application/json', 'X-Robot-Request': '1' };
let speechGeneration = 0;

function checked(value) {
  const result = validateConfig(value);
  if (!result.valid) throw new Error(`配置无效：${result.errors.join('；')}`);
  if (value.safety.stopDistanceM < 0.5) throw new Error('停车距离不能低于 0.50 m 基线。');
  if (value.safety.sensorSlotMs * 5 >= value.safety.sensorFreshnessMs) throw new Error('五路扫描时隙总和必须小于测距有效期。');
  if (value.power.targetHours < 2) throw new Error('续航目标不能低于两小时。');
  if (value.budget.limitCny > 1000) throw new Error('新增硬件预算不能超过 1000 元。');
  return value;
}
function nativeJson(raw) {
  let value;
  try { value = JSON.parse(raw); } catch { throw new Error('Android 本地接口返回格式错误，未确认操作成功。'); }
  if (value?.error) throw new Error(value.error);
  return value;
}
async function request(url, options = {}) {
  let response;
  try { response = await fetch(url, { ...options, headers: { ...headers, ...options.headers }, signal: AbortSignal.timeout(25000), cache: 'no-store' }); }
  catch { throw new Error('无法连接本机服务，请确认工作台仍在运行。未自动切换到其他存储。'); }
  let result;
  try { result = await response.json(); } catch { throw new Error('服务响应不是有效 JSON。'); }
  if (!response.ok) {
    const error = new Error([result.error || `请求失败 (${response.status})`, ...(result.details || [])].join('；'));
    error.status = response.status;
    throw error;
  }
  return result;
}

export async function loadConfig() {
  if (bridge()) {
    const raw = bridge().loadConfig();
    if (!raw) return checked(nativeJson(bridge().saveConfig(JSON.stringify(defaultConfig()))));
    return checked(nativeJson(raw));
  }
  return checked(await request('/api/config'));
}
export async function saveConfig(config) {
  checked(config);
  if (bridge()) return checked(nativeJson(bridge().saveConfig(JSON.stringify(config))));
  return checked(await request('/api/config', { method: 'PUT', body: JSON.stringify(config) }));
}
export async function getSystemStatus() {
  if (bridge()) return nativeJson(bridge().status());
  return request('/api/status');
}
export async function getLogs() {
  if (bridge()) return { logs: [], note: 'Android 本地模式：浏览器操作记录仅保存在当前界面。' };
  return request('/api/logs');
}
export async function reportStop() {
  if (bridge()) return { recorded: false, hardwareStop: false };
  return request('/api/stop', { method: 'POST', body: '{}' });
}
export async function setChatCredential(apiKey) {
  if (bridge()) throw new Error('Android 离线原型不保存云端密钥；请使用安全中转服务。');
  return request('/api/credentials', { method: 'POST', body: JSON.stringify({ apiKey }) });
}
export function boundedChatHistory(history) {
  const selected = history.slice(-12).map(item => ({ role: item.role, content: item.content }));
  const encoder = new TextEncoder();
  while (selected.length && encoder.encode(JSON.stringify(selected)).length > 160 * 1024) selected.shift();
  return selected;
}
export async function sendChat(message, history = []) {
  if (bridge()) throw new Error('Android 离线原型未接入安全云端中转，对话当前不可用；导航仿真不受影响。');
  return request('/api/chat', { method: 'POST', body: JSON.stringify({ message, history: boundedChatHistory(history) }) });
}
export function exportConfig(config) {
  checked(config);
  return JSON.stringify(config, null, 2);
}

async function localVoice(language) {
  const synth = globalThis.speechSynthesis;
  const choose = () => synth.getVoices().find(voice => voice.localService && voice.lang.toLowerCase() === language.toLowerCase()) ||
    synth.getVoices().find(voice => voice.localService && voice.lang.toLowerCase().split('-')[0] === language.toLowerCase().split('-')[0]);
  let voice = choose();
  if (voice) return voice;
  await new Promise(resolve => {
    const done = () => { clearTimeout(timer); synth.removeEventListener('voiceschanged', done); resolve(); };
    const timer = setTimeout(done, 1500);
    synth.addEventListener('voiceschanged', done, { once: true });
  });
  return choose();
}
export async function speak(text, voiceConfig) {
  if (!voiceConfig?.enabled) throw new Error('请先在语音设置中启用本地语音。');
  if (typeof text !== 'string' || !text.trim() || text.length > 2000) throw new Error('朗读内容应为 1～2000 字。');
  if (!Number.isFinite(voiceConfig.rate) || voiceConfig.rate < 0.5 || voiceConfig.rate > 2) throw new Error('朗读速度应在 0.5～2 之间。');
  if (bridge()) return nativeJson(bridge().speak(text, voiceConfig.rate));
  if (!globalThis.speechSynthesis || !globalThis.SpeechSynthesisUtterance) throw new Error('当前浏览器没有语音引擎；可继续使用文字界面。');
  stopSpeech();
  const generation = speechGeneration;
  const voice = await localVoice(voiceConfig.language || 'zh-CN');
  if (generation !== speechGeneration) return { cancelled: true };
  if (!voice) throw new Error('未找到系统标记为本地的中文音色；不会自动改用云端语音。请安装离线中文语音包后重试。');
  return new Promise((resolve, reject) => {
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.voice = voice;
    utterance.lang = voice.lang;
    utterance.rate = voiceConfig.rate;
    utterance.onend = () => resolve({ spoken: true, engine: voice.name, local: true, offlineVerified: false });
    utterance.onerror = event => {
      if (['canceled', 'interrupted'].includes(event.error)) resolve({ cancelled: true });
      else reject(new Error('本地语音播放失败，请检查系统语音包与音频输出。'));
    };
    speechSynthesis.speak(utterance);
  });
}
export function stopSpeech() {
  speechGeneration += 1;
  if (bridge()) bridge().stopSpeech();
  else globalThis.speechSynthesis?.cancel();
}
