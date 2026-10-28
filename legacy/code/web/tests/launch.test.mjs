import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveLaunchOptions, resolveDataDir, DUAL_DATA } from '../dual-server.mjs';
import path from 'node:path';

test('launch settings reject corrupted values rather than silently changing exposure', () => {
  for (const value of [null, [], { insecure: 'false' }, { port: 0 }, { port: '8766' }, { bind: '' }, { unknown: true }, { cert: 7 }]) {
    assert.throws(() => resolveLaunchOptions(value, {}));
  }
  assert.throws(() => resolveLaunchOptions({bind:'192.168.50.1',insecure:'false'}, {}));
  assert.throws(() => resolveLaunchOptions({bind:'192.168.50.1',insecure:false}, {ROBOT_ALLOW_INSECURE:'1'}));
});

test('explicit local settings override ambient environment including disabled TLS fields', () => {
  const result = resolveLaunchOptions({bind:'127.0.0.1',port:8766,cert:'',key:'',insecure:false},
    {ROBOT_BIND:'192.168.1.1',PORT:'8767',ROBOT_TLS_CERT:'stray.pem',ROBOT_TLS_KEY:'stray.key',ROBOT_ALLOW_INSECURE:'1'});
  assert.deepEqual(result,{bind:'127.0.0.1',port:8766,cert:'',key:'',insecure:false,dataDir:DUAL_DATA});
});

test('data directory resolves once with explicit precedence and rejects invalid values', () => {
  assert.equal(resolveDataDir(undefined, {}), DUAL_DATA);
  assert.equal(resolveLaunchOptions({dataDir:'测试 data'}, {ROBOT_DATA_DIR:'other'}).dataDir, path.resolve('测试 data'));
  assert.equal(resolveDataDir(undefined, {ROBOT_DATA_DIR:'env data'}), path.resolve('env data'));
  for (const dataDir of ['', '  ', 42, false, '\u0000']) assert.throws(() => resolveLaunchOptions({dataDir}, {}));
  assert.throws(() => resolveLaunchOptions({dataDir:null}, {}));
});

test('valid isolated or TLS private settings accepted and malformed env ports rejected', () => {
  assert.equal(resolveLaunchOptions({bind:'192.168.50.1',insecure:true},{}).port,8766);
  assert.equal(resolveLaunchOptions({bind:'192.168.50.1',cert:'server.pem',key:'server.key'},{}).insecure,false);
  for(const port of ['', '0', '1e4', '8766x', '65536'])assert.throws(()=>resolveLaunchOptions({}, {PORT:port}));
});
