import { createInterface } from 'node:readline/promises';
import { stdin, stdout } from 'node:process';
import { writeFile, readFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { loadAccess, allowedBind, resolveDataDir } from '../web/dual-server.mjs';

const DUAL_DATA = resolveDataDir();

const args = process.argv.slice(2);
const access = await loadAccess(DUAL_DATA);
if (args[0] === '--show-token') {
  const id = args[1] || 'controller';
  if (!Object.hasOwn(access,id)) throw new Error('未知身份，应为controller或M10-01..08');
  console.log(access[id]);
} else if (args[0] === '--export-node') {
  const id = args[1];
  if (!/^M10-0[1-8]$/.test(id || '')) throw new Error('节点ID无效');
  const dir = path.join(DUAL_DATA,'node-tokens'); await mkdir(dir,{recursive:true});
  const file = path.join(dir,`${id}.token`);
  await writeFile(file,access[id]+'\n',{flag:'wx',mode:0o600});
  console.log(`已导出单节点凭据 ${file}；只安全复制到对应板，不分发access.json。`);
} else if (args.length) throw new Error('支持 --show-token [身份]、--export-node M10-01，或无参数交互配置');
else {
  if (!stdin.isTTY) throw new Error('请在交互终端运行配置向导；无需手改文件。');
  const rl = createInterface({input:stdin,output:stdout});
  try {
    console.log('仅仿真部署向导；不配置系统网卡、不安装服务、不连接电机。');
    const bind = (await rl.question('监听本机/车内私网IPv4 [127.0.0.1]: ')).trim() || '127.0.0.1';
    if (!allowedBind(bind)) throw new Error('禁止公共地址或0.0.0.0');
    const port = Number((await rl.question('端口 [8766]: ')).trim() || 8766);
    if(!Number.isInteger(port)||port<1024||port>65535)throw new Error('端口无效');
    const cert = (await rl.question('TLS证书路径（留空为明文仿真）: ')).trim();
    const key = cert ? (await rl.question('TLS私钥路径: ')).trim() : '';
    if(cert) { await readFile(cert); await readFile(key); }
    let insecure=false;
    if(!bind.startsWith('127.')&&!cert){
      const confirm=await rl.question('仅限隔离车内仿真，明文token可被窃听。确认无真实动力/无共享校园网，输入 ISOLATED-SIM: ');
      if(confirm!=='ISOLATED-SIM')throw new Error('未确认隔离明文风险，不保存');
      insecure=true;
    }
    await writeFile(path.join(DUAL_DATA,'launch.json'),JSON.stringify({bind,port,insecure,cert:cert?path.resolve(cert):'',key:key?path.resolve(key):''},null,2)+'\n',{mode:0o600});
    console.log('已保存本机启动设置；运行 node tools/start-dual.mjs。');
    console.log('控制端令牌仅在需要时运行 node tools/dual-setup.mjs --show-token controller 查看，不贴入公共日志。');
  } finally {rl.close();}
}
