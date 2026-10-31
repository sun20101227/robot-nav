// Read-only status board (observer token): the big screen or any spectator device. Sends nothing but GETs.
import { html, render, useState, useEffect, useMemo } from '/vendor/preact-htm.js';
import { Session, store, isToken, fmt } from '/core.js';
import { Icon, useSession, StatusCard, MapView, TrendChart, ConnectionBanner } from '/ui.js';

const TOKEN_KEY = 'yachiyoObserver';

function Board({ session }) {
  useSession(session);
  const s = session.state;
  if (!s) return html`<div class="splash"><div class="spinner"></div><p>正在连接小车…</p></div>`;
  return html`
    <header class="topbar">
      <div class="logo small"><${Icon} name="bot" size=${20} /></div>
      <b>八千代 · 状态</b><span class=${`badge ${s.mode === 'network-simulation' ? 'sim' : 'real'}`}>${s.mode === 'network-simulation' ? '仿真' : '实车'}</span>
      <span class="grow"></span>
      <span class=${`link ${session.online ? 'on' : 'off'}`}><${Icon} name=${session.online ? 'wifi' : 'wifi-off'} size=${18} /></span>
    </header>
    <${ConnectionBanner} session=${session} />
    <main class="board-grid">
      <div class="stack">
        <${StatusCard} s=${s} />
        <section class="card stack"><h2><${Icon} name="gauge" size=${18} /> 最近 2 分钟</h2><${TrendChart} session=${session} seconds=${120} height=${200} /></section>
        ${s.pendingGoal && html`<section class="card callout"><${Icon} name="radio" /> 语音助手提议去 <b>${fmt.pt(s.pendingGoal.target)}</b>，等待车上屏或手机采纳。</section>`}
      </div>
      <section class="card flush"><${MapView} grid=${session.map} nav=${s.nav} pendingGoal=${s.pendingGoal?.target} cls="tall" /></section>
    </main>`;
}

function App() {
  const [token, setToken] = useState(store.get(TOKEN_KEY));
  const [input, setInput] = useState(''), [err, setErr] = useState('');
  const session = useMemo(() => token && new Session(token, {
    onSignedOut: () => { store.set(TOKEN_KEY, null); setToken(null); setErr('令牌无效'); },
  }), [token]);
  useEffect(() => { if (!session) return undefined; session.start(500); return () => session.stopPolling(); }, [session]);
  if (session) return html`<${Board} session=${session} />`;
  const go = (e) => {
    e.preventDefault();
    const v = input.trim(); setInput('');
    if (!isToken(v)) return setErr('令牌格式不对（应为 64 位十六进制）');
    store.set(TOKEN_KEY, v); setToken(v);
  };
  return html`
    <main class="signin">
      <div class="brand-hero"><div class="logo"><${Icon} name="monitor" size=${34} /></div><h1>只读状态屏</h1><p class="muted">这个页面不能控制小车</p></div>
      <form class="card stack" onSubmit=${go}>
        <label>只读令牌（observer）<input type="password" autocomplete="off" placeholder="64 位十六进制" value=${input} onInput=${(e) => setInput(e.target.value)} /></label>
        <button class="primary big" type="submit">进入</button>
      </form>
      ${err && html`<p class="error-text" role="alert"><${Icon} name="circle-alert" size=${16} />${err}</p>`}
    </main>`;
}

const root = document.getElementById('app');
root.replaceChildren();   // drop the static splash so Preact does not adopt (and later strand) it
render(html`<${App} />`, root);
