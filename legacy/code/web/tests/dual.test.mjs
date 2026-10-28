import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';
import { NavigationService, defaultNodes } from '../navigation-service.mjs';
import { defaultConfig } from '../public/core/config.js';
import { createDualServer, allowedBind } from '../dual-server.mjs';

function fixture(){let clock=0;const nav=new NavigationService(defaultConfig(),{now:()=>clock});return{nav,set:n=>clock=n,advance:n=>clock+=n};}
function leaseCommands(nav){const l=nav.acquire({owner:'A'});let sequence=0;return {l,send:(action,args=[])=>nav.command({bootId:l.bootId,leaseId:l.leaseId,sequence:++sequence,action,args})};}

test('single authoritative state, explicit clear/plan/start and no takeover',()=>{
 const {nav,advance}=fixture();const {send}=leaseCommands(nav);
 assert.equal(nav.snapshot().simulation.state,'LOCKED');
 assert.throws(()=>nav.acquire({owner:'B'}),/已有控制者/);
 send('clearFaults');send('selectTarget',[[2,1]]);send('plan');send('start');
 for(let i=0;i<10;i++){advance(50);nav.tick();}
 const a=nav.snapshot(),b=nav.snapshot();assert.deepEqual(a,b);assert.ok(a.simulation.pose.x>1);assert.equal(a.hardwareEnabled,false);
});
test('read requests do not renew lease and late heartbeat cannot resume',()=>{
 const {nav,set}=fixture();const {send}=leaseCommands(nav);send('clearFaults');
 set(1499);assert.ok(nav.snapshot().lease);set(1500);assert.equal(nav.snapshot().lease,null);
 assert.equal(nav.snapshot().simulation.state,'LOCKED');assert.throws(()=>send('heartbeat'),/失效/);
 const c=leaseCommands(nav);assert.equal(c.send('start').simulation.state,'LOCKED');
});
test('replay, wrong boot and old lease rejected without extending watchdog',()=>{
 const {nav,set}=fixture();const {l,send}=leaseCommands(nav);send('heartbeat');
 assert.throws(()=>nav.command({bootId:l.bootId,leaseId:l.leaseId,sequence:1,action:'heartbeat'}),/序号/);
 assert.throws(()=>nav.command({bootId:'old',leaseId:l.leaseId,sequence:2,action:'start'}),/失效/);
 set(1500);assert.equal(nav.snapshot().lease,null);
});
test('server scheduling stall revokes lease and avoids catch-up movement',()=>{
 const {nav,advance}=fixture();const {send}=leaseCommands(nav);send('clearFaults');send('selectTarget',[[2,1]]);send('plan');send('start');
 const pose=nav.snapshot().simulation.pose;advance(201);nav.tick();assert.deepEqual(nav.snapshot().simulation.pose,pose);assert.equal(nav.snapshot().lease,null);
 assert.equal(nav.events.filter(e=>e.type==='stall').length,1);
});
test('configuration update revokes control even if persistence subsequently fails',()=>{
 const {nav}=fixture();const {l}=leaseCommands(nav);
 nav.beginConfig({bootId:l.bootId,leaseId:l.leaseId,sequence:1,config:defaultConfig()});
 assert.throws(()=>nav.acquire({owner:'B'}),/保存中/);nav.endConfig();
 assert.equal(nav.snapshot().lease,null);assert.equal(nav.snapshot().simulation.state,'LOCKED');
});
function report(nav,session='11111111-1111-1111-1111-111111111111',sequence=0){return {bootId:nav.bootId,nodeId:'M10-01',session,sequence,uptimeS:100,status:'ok',summary:'真实主机指标，导航仅仿真',metrics:{cpuTempC:null,freeMemoryMb:32}};}
test('eight nodes have distinct roles and replay cannot keep stale node online',()=>{
 const {nav,set}=fixture();assert.equal(nav.snapshot().nodes.length,8);assert.equal(new Set(nav.snapshot().nodes.map(n=>n.role)).size,8);
 nav.report('M10-01',report(nav));set(2999);assert.ok(nav.snapshot().nodes[0].online);
 assert.throws(()=>nav.report('M10-01',report(nav)),/旧节点报告/);set(3000);assert.equal(nav.snapshot().nodes[0].online,false);
 assert.equal(nav.snapshot().simulation.state,'LOCKED');
 const next=report(nav,'22222222-2222-2222-2222-222222222222');nav.report('M10-01',next);
 set(7000);assert.throws(()=>nav.report('M10-01',report(nav)),/旧节点进程/);
 assert.ok(!JSON.stringify(nav.view('M10-01')).includes('leaseId'));
});
test('node identity mismatch, invalid metrics and duplicate active process are rejected',()=>{
 const {nav}=fixture();assert.throws(()=>nav.report('M10-02',report(nav)),/身份/);
 assert.throws(()=>nav.report('M10-01',{...report(nav),metrics:{cpuTempC:Infinity}}),/测量/);
 nav.report('M10-01',report(nav));assert.throws(()=>nav.report('M10-01',report(nav,'22222222-2222-2222-2222-222222222222')),/在线进程/);
});
async function httpFixture(t){
 const directory=await mkdtemp(path.join(os.tmpdir(),'robot-dual-'));t.after(()=>rm(directory,{recursive:true,force:true}));
 const access={controller:'a'.repeat(64),...Object.fromEntries(defaultNodes().map((n,i)=>[n.id,(i+1).toString().repeat(64)]))};
 const app=await createDualServer({dataDir:directory,access,autoTick:false});app.server.listen(0,'127.0.0.1');await once(app.server,'listening');
 t.after(async()=>{app.server.closeAllConnections();await new Promise(r=>app.server.close(r));});
 const base=`http://127.0.0.1:${app.server.address().port}`;
 const request=async(route,{identity='controller',method='GET',body,headers={}}={})=>{
 const r=await fetch(base+route,{method,headers:{Authorization:`Bearer ${access[identity]||'bad'}`,'Content-Type':'application/json','X-Robot-Request':'1',...headers},...(body!==undefined?{body:JSON.stringify(body)}:{})});return{status:r.status,body:await r.json()};};return{...app,request};
}
test('network binding is explicit private IP and plaintext LAN requires acknowledgement',async()=>{
 assert.equal(allowedBind('0.0.0.0'),false);assert.equal(allowedBind('8.8.8.8'),false);assert.equal(allowedBind('192.168.50.1'),true);
 await assert.rejects(createDualServer({bind:'192.168.50.1'}),/隔离/);
});
test('HTTP rejects unauthenticated, cross-origin and node escalation requests',async t=>{
 const {request,nav}=await httpFixture(t);
 assert.equal((await request('/api/state',{identity:'bad'})).status,401);
 assert.equal((await request('/api/state',{headers:{Origin:'https://bad.invalid'}})).status,403);
 for(const route of ['/api/state','/api/config','/api/lease','/api/control'])assert.equal((await request(route,{identity:'M10-01',method:route.includes('lease')||route.includes('control')?'POST':'GET',body:route.includes('lease')||route.includes('control')?{}:undefined})).status,403);
 assert.equal((await request('/api/node/view')).status,403);
 assert.equal((await request('/api/node/view',{identity:'M10-01'})).status,200);
 assert.equal((await request('/api/node/report',{identity:'M10-01',method:'POST',body:report(nav)})).status,200);
});
test('node disable/re-enable preserves replay high-water mark and safe labels',()=>{
 const {nav}=fixture();nav.report('M10-01',report(nav));
 nav.updateNode({id:'M10-01',label:'状态',enabled:false});nav.updateNode({id:'M10-01',label:'状态',enabled:true});
 assert.throws(()=>nav.report('M10-01',report(nav)),/旧节点报告/);
 assert.equal(nav.nodeStates()[0].online,false);
 assert.throws(()=>nav.updateNode({id:'M10-01',label:'状态‮',enabled:true}),/无效/);
});
test('minimum supported timeout runs at 20ms cadence and invalid target/fault fail closed',()=>{
 let now=0;const config=defaultConfig();config.safety.commandTimeoutMs=50;
 const nav=new NavigationService(config,{now:()=>now});const {send}=leaseCommands(nav);
 send('clearFaults');send('selectTarget',[[2,1]]);send('plan');send('start');now=20;nav.tick();assert.equal(nav.snapshot().simulation.state,'RUNNING');
 assert.throws(()=>send('injectFault',['unknown']),/未知/);assert.equal(nav.snapshot().simulation.state,'LOCKED');
 send('clearFaults');assert.throws(()=>send('selectTarget',[new Array(2)]),/目标/);assert.equal(nav.snapshot().simulation.state,'LOCKED');
});
test('restart restores unresolved faults and corrupt configuration requires explicit repair',async t=>{
 const dir=await mkdtemp(path.join(os.tmpdir(),'dual-restart-'));t.after(()=>rm(dir,{recursive:true,force:true}));
 const access={controller:'a'.repeat(64)};
 const first=await createDualServer({dataDir:dir,access,autoTick:false});const c=leaseCommands(first.nav);c.send('injectFault',['estop']);
 const second=await createDualServer({dataDir:dir,access,autoTick:false});const c2=leaseCommands(second.nav);
 assert.ok(second.nav.snapshot().simulation.faults.includes('estop'));assert.equal(c2.send('clearFaults').simulation.state,'LOCKED');
 await writeFile(path.join(dir,'config.json'),'{bad');
 const third=await createDualServer({dataDir:dir,access,autoTick:false});const c3=leaseCommands(third.nav);
 assert.match(third.nav.snapshot().warning,/损坏/);assert.throws(()=>c3.send('clearFaults'),/损坏/);
});

test('old node report cannot cross service boot and pause cannot hide scheduling stall',()=>{
 const first=fixture(); const stale=report(first.nav); const second=fixture();
 assert.throws(()=>second.nav.report('M10-01',stale),/旧服务/);
 const {send}=leaseCommands(first.nav);send('clearFaults');send('selectTarget',[[2,1]]);send('plan');send('start');
 first.advance(201);assert.throws(()=>send('pause'),/失效/);assert.equal(first.nav.snapshot().lease,null);
 assert.equal(first.nav.snapshot().simulation.state,'LOCKED');
});

test('HTTP lease conflict and configuration persistence are transactional and bounded',async t=>{
 const {request}=await httpFixture(t);
 const lease=(await request('/api/lease',{method:'POST',body:{owner:'A'}})).body;
 assert.equal((await request('/api/lease',{method:'POST',body:{owner:'B'}})).status,409);
 const config=(await request('/api/config')).body;
 const saved=await request('/api/config',{method:'PUT',body:{bootId:lease.bootId,leaseId:lease.leaseId,sequence:1,config}});
 assert.equal(saved.status,200);assert.equal(saved.body.revision,1);
 assert.equal((await request('/api/state')).body.lease,null);
 const invalid=await request('/api/nodes',{method:'PUT',body:{id:'M10-01',label:'x',enabled:true,motorEnabled:true}});assert.equal(invalid.status,422);
 const updated=await request('/api/nodes',{method:'PUT',body:{id:'M10-01',label:'车身状态',enabled:false}});assert.equal(updated.status,200);
 assert.equal((await request('/api/node/view',{identity:'M10-01'})).status,403);
});
