import { edges, inside, intersects, isPoint, polygonError } from './geometry.js';

export const LIMITS = Object.freeze({ cells: 40000, vertices: 512, gridEdgeWork: 2000000, obstacles: 64, polygonVertices: 128 });

export function defaultConfig() {
  return {
    schemaVersion: 1, revision: 0,
    map: {
      version: 1, mapId: 'SIMULATION-6x5-v1', calibrationId: 'SIMULATION-NOT-CALIBRATED', simulationOnly: true,
      resolutionM: 0.05, boundary: [[0, 0], [6, 0], [6, 5], [0, 5]],
      obstacles: [[[2.7, 1.5], [3.3, 1.5], [3.3, 3], [2.7, 3]]],
      vehicle: { radiusM: 0.35, safetyMarginM: 0.1, maxSpeedMps: 0.1, maxYawRateRadps: 0.3, maxAccelMps2: 0.1 }, tags: [],
    },
    safety: { stopDistanceM: 0.5, slowDistanceM: 0.8, criticalDistanceM: 0.25, slowSpeedMps: 0.08,
      commandTimeoutMs: 250, sensorFreshnessMs: 400, sensorSlotMs: 60, localizationFreshnessMs: 150 },
    camera: { source: 'unconfigured', width: 640, height: 480, tagFamily: 'tag36h11', calibrated: false },
    voice: { enabled: false, language: 'zh-CN', rate: 1, localOnly: true },
    chat: { enabled: false, model: '', provider: 'openai', systemPrompt: '你是导航教学助手，不控制车辆。' },
    power: { displayW: 30, computerW: 15, motorW: 20, otherW: 5, efficiency: 0.9, usableFraction: 0.8, targetHours: 2, batteryWh: 0 },
    budget: { limitCny: 1000, items: [] },
  };
}

function validator() {
  const errors = [];
  const fail = message => { if (errors.length < 80) errors.push(message); };
  function object(value, fields, path) {
    if (value === null || typeof value !== 'object' || Array.isArray(value) ||
        ![Object.prototype, null].includes(Object.getPrototypeOf(value))) { fail(`${path} 必须为普通对象`); return false; }
    let valid = true;
    for (const key of Reflect.ownKeys(value)) {
      const descriptor = Object.getOwnPropertyDescriptor(value, key);
      if (!fields.includes(key)) { fail(`${path}.${String(key)} 为未知字段，不允许导入`); valid = false; }
      if (!Object.hasOwn(descriptor, 'value') || !descriptor.enumerable) {
        fail(`${path}.${String(key)} 必须为普通可枚举数据字段，禁止访问器或隐藏字段`); valid = false;
      }
    }
    for (const key of fields) if (!Object.hasOwn(value, key)) { fail(`${path}.${key} 缺失`); valid = false; }
    return valid;
  }
  function number(value, min, max, path, integer = false) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < min || value > max || (integer && !Number.isSafeInteger(value))) {
      fail(`${path} 必须是 ${min}～${max} 的${integer ? '整数' : '有限数字'}（不能使用字符串数字）`); return false;
    }
    return true;
  }
  function text(value, max, path, empty = false) {
    if (typeof value !== 'string' || value.length > max || (!empty && !value.trim()) || /[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(value)) {
      fail(`${path} 必须为${empty ? '' : '非空'}文本，长度不超过 ${max}`); return false;
    }
    return true;
  }
  function flag(value, path, required) {
    if (typeof value !== 'boolean' || (required !== undefined && value !== required)) fail(`${path} 必须为 ${required === undefined ? '布尔值' : required}`);
  }
  function choice(value, values, path) { if (!values.includes(value)) fail(`${path} 仅允许 ${values.join('、')}`); }
  function list(value, max, path) {
    if (!Array.isArray(value) || value.length > max || Object.getPrototypeOf(value) !== Array.prototype) {
      fail(`${path} 必须为普通数组，最多 ${max} 项`); return false;
    }
    const keys = Reflect.ownKeys(value);
    if (keys.length !== value.length + 1) { fail(`${path} 禁止稀疏数组或数组附加字段`); return false; }
    for (let i = 0; i < value.length; i++) {
      const descriptor = Object.getOwnPropertyDescriptor(value, String(i));
      if (!descriptor || !Object.hasOwn(descriptor, 'value') || !descriptor.enumerable) {
        fail(`${path}[${i}] 必须为普通数组元素，禁止空缺或访问器`); return false;
      }
    }
    return true;
  }
  function polygon(value, path) {
    if (!list(value, LIMITS.polygonVertices, path)) return false;
    if (value.length < 3) { fail(`${path} 至少需要3个顶点`); return false; }
    if (!value.every((p, i) => list(p, 2, `${path}[${i}]`) && isPoint(p) && p.every(n => Math.abs(n) <= 1000))) { fail(`${path} 顶点必须为两个有限数字，坐标绝对值不超过1000米`); return false; }
    const error = polygonError(value);
    if (error) { fail(`${path} ${error}`); return false; }
    return true;
  }
  function map(value) {
    if (!object(value, ['version', 'mapId', 'calibrationId', 'simulationOnly', 'resolutionM', 'boundary', 'obstacles', 'vehicle', 'tags'], 'map')) return;
    choice(value.version, [1], 'map.version');
    text(value.mapId, 80, 'map.mapId'); text(value.calibrationId, 80, 'map.calibrationId');
    flag(value.simulationOnly, 'map.simulationOnly', true);
    const resolutionValid = number(value.resolutionM, 0.02, 0.2, 'map.resolutionM');
    const boundaryValid = polygon(value.boundary, 'map.boundary');
    let vertices = boundaryValid ? value.boundary.length : 0;
    if (list(value.obstacles, LIMITS.obstacles, 'map.obstacles')) value.obstacles.forEach((p, i) => {
      vertices += Array.isArray(p) ? p.length : 0;
      if (!polygon(p, `map.obstacles[${i}]`) || !boundaryValid) return;
      if (!p.every(v => inside(v, value.boundary)) || edges(p).some(([a, b]) => edges(value.boundary).some(([c, d]) => intersects(a, b, c, d))))
        fail(`map.obstacles[${i}] 必须严格位于边界内部，不能穿越或接触边界`);
    });
    if (vertices > LIMITS.vertices) fail(`map 总顶点数超过 ${LIMITS.vertices}，可能造成阻塞`);
    if (boundaryValid && resolutionValid) {
      const xs = value.boundary.map(p => p[0]), ys = value.boundary.map(p => p[1]);
      const cells = Math.ceil((Math.max(...xs) - Math.min(...xs)) / value.resolutionM) * Math.ceil((Math.max(...ys) - Math.min(...ys)) / value.resolutionM);
      if (cells > LIMITS.cells) fail(`map 栅格数 ${cells} 超过上限 ${LIMITS.cells}`);
      if (cells * vertices > LIMITS.gridEdgeWork) fail(`map 栅格×边数超过计算上限 ${LIMITS.gridEdgeWork}，请简化地图或增大分辨率`);
    }
    const v = value.vehicle;
    if (object(v, ['radiusM', 'safetyMarginM', 'maxSpeedMps', 'maxYawRateRadps', 'maxAccelMps2'], 'map.vehicle')) {
      number(v.radiusM, 0.05, 2, 'map.vehicle.radiusM'); number(v.safetyMarginM, 0.01, 1, 'map.vehicle.safetyMarginM');
      number(v.maxSpeedMps, 0.001, 0.1, 'map.vehicle.maxSpeedMps');
      number(v.maxYawRateRadps, 0.001, 0.3, 'map.vehicle.maxYawRateRadps'); number(v.maxAccelMps2, 0.001, 0.1, 'map.vehicle.maxAccelMps2');
    }
    if (list(value.tags, 128, 'map.tags')) {
      const ids = new Set();
      value.tags.forEach((tag, i) => {
        const path = `map.tags[${i}]`;
        if (!object(tag, ['id', 'sizeM', 'x', 'y', 'z', 'roll', 'pitch', 'yaw'], path)) return;
        if (number(tag.id, 0, 2147483647, `${path}.id`, true)) {
          if (ids.has(tag.id)) fail(`${path}.id 重复`); ids.add(tag.id);
        }
        number(tag.sizeM, 0.001, 2, `${path}.sizeM`);
        for (const key of ['x', 'y', 'z']) number(tag[key], -1000, 1000, `${path}.${key}`);
        for (const key of ['roll', 'pitch', 'yaw']) number(tag[key], -Math.PI, Math.PI, `${path}.${key}`);
      });
    }
  }
  return { errors, fail, object, number, text, flag, choice, list, map };
}

export function validateMap(map) {
  const check = validator();
  try { check.map(map); } catch { check.fail('map 结构无法读取，请使用标准JSON数据'); }
  return { valid: check.errors.length === 0, errors: check.errors };
}

export function validateConfig(config) {
  const c = validator();
  try {
    if (!c.object(config, ['schemaVersion', 'revision', 'map', 'safety', 'camera', 'voice', 'chat', 'power', 'budget'], 'config')) return { valid: false, errors: c.errors };
    c.choice(config.schemaVersion, [1], 'schemaVersion'); c.number(config.revision, 0, Number.MAX_SAFE_INTEGER - 1, 'revision', true);
    c.map(config.map);
    const s = config.safety;
    if (c.object(s, ['stopDistanceM', 'slowDistanceM', 'criticalDistanceM', 'slowSpeedMps', 'commandTimeoutMs', 'sensorFreshnessMs', 'sensorSlotMs', 'localizationFreshnessMs'], 'safety')) {
      c.number(s.criticalDistanceM, 0.05, 0.5, 'safety.criticalDistanceM'); c.number(s.stopDistanceM, 0.5, 2, 'safety.stopDistanceM');
      c.number(s.slowDistanceM, 0.3, 3, 'safety.slowDistanceM'); c.number(s.slowSpeedMps, 0.001, 0.1, 'safety.slowSpeedMps');
      if (!(s.criticalDistanceM < s.stopDistanceM && s.stopDistanceM < s.slowDistanceM)) c.fail('safety 距离必须满足：危险距离 < 停止距离 < 减速距离');
      c.number(s.commandTimeoutMs, 50, 250, 'safety.commandTimeoutMs', true); c.number(s.sensorFreshnessMs, 100, 400, 'safety.sensorFreshnessMs', true);
      c.number(s.sensorSlotMs, 20, 100, 'safety.sensorSlotMs', true); c.number(s.localizationFreshnessMs, 50, 150, 'safety.localizationFreshnessMs', true);
      if (s.sensorSlotMs * 5 >= s.sensorFreshnessMs) c.fail('safety 五个传感器时隙总时长必须小于传感器有效期');
    }
    const camera = config.camera;
    if (c.object(camera, ['source', 'width', 'height', 'tagFamily', 'calibrated'], 'camera')) {
      c.choice(camera.source, ['unconfigured', 'simulation', 'device'], 'camera.source');
      c.number(camera.width, 160, 3840, 'camera.width', true); c.number(camera.height, 120, 2160, 'camera.height', true);
      c.choice(camera.tagFamily, ['tag36h11', 'tag25h9', 'tag16h5'], 'camera.tagFamily'); c.flag(camera.calibrated, 'camera.calibrated');
    }
    const voice = config.voice;
    if (c.object(voice, ['enabled', 'language', 'rate', 'localOnly'], 'voice')) {
      c.flag(voice.enabled, 'voice.enabled'); c.text(voice.language, 32, 'voice.language');
      if (typeof voice.language === 'string' && !/^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$/.test(voice.language)) c.fail('voice.language 必须为语言标识，例如 zh-CN');
      c.number(voice.rate, 0.5, 2, 'voice.rate'); c.flag(voice.localOnly, 'voice.localOnly', true);
    }
    const chat = config.chat;
    if (c.object(chat, ['enabled', 'model', 'provider', 'systemPrompt'], 'chat')) {
      c.flag(chat.enabled, 'chat.enabled'); c.text(chat.model, 100, 'chat.model', true);
      c.choice(chat.provider, ['openai'], 'chat.provider'); c.text(chat.systemPrompt, 4000, 'chat.systemPrompt');
    }
    const power = config.power;
    if (c.object(power, ['displayW', 'computerW', 'motorW', 'otherW', 'efficiency', 'usableFraction', 'targetHours', 'batteryWh'], 'power')) {
      for (const key of ['displayW', 'computerW', 'motorW', 'otherW']) c.number(power[key], 0, 10000, `power.${key}`);
      c.number(power.efficiency, 0.01, 1, 'power.efficiency'); c.number(power.usableFraction, 0.01, 1, 'power.usableFraction');
      c.number(power.targetHours, 2, 168, 'power.targetHours'); c.number(power.batteryWh, 0, 1000000, 'power.batteryWh');
    }
    const budget = config.budget;
    if (c.object(budget, ['limitCny', 'items'], 'budget')) {
      c.number(budget.limitCny, 0, 1000, 'budget.limitCny');
      if (c.list(budget.items, 200, 'budget.items')) {
        const ids = new Set();
        budget.items.forEach((item, i) => {
          const path = `budget.items[${i}]`;
          if (!c.object(item, ['id', 'name', 'quantity', 'unitPriceCny', 'owned', 'verified', 'url'], path)) return;
          if (c.text(item.id, 80, `${path}.id`)) { if (ids.has(item.id)) c.fail(`${path}.id 重复`); ids.add(item.id); }
          c.text(item.name, 200, `${path}.name`); c.number(item.quantity, 1, 10000, `${path}.quantity`, true);
          c.number(item.unitPriceCny, 0, 1000000, `${path}.unitPriceCny`); c.flag(item.owned, `${path}.owned`); c.flag(item.verified, `${path}.verified`);
          if (c.text(item.url, 2000, `${path}.url`, true) && item.url !== '') {
            try { const url = new URL(item.url); if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) c.fail(`${path}.url 仅支持不含凭据的HTTP(S)链接`); }
            catch { c.fail(`${path}.url 无效`); }
          }
        });
      }
    }
  } catch { c.fail('配置结构无法读取，请使用标准JSON数据'); }
  return { valid: c.errors.length === 0, errors: c.errors };
}
