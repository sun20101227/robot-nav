// UI pieces shared by the control page and the status board (Preact + htm, uPlot, Leaflet; all in /vendor).
import { html, useEffect, useRef, useState } from '/vendor/preact-htm.js';
import uPlot from '/vendor/uplot.js';
import { ICONS } from '/icons.js';
import { stateInfo, chipsOf, fmt } from '/core.js';
import { RobotMap } from '/map.js';

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export const Icon = ({ name, size = 20, cls = '' }) => html`
  <svg class=${`icon ${cls}`} width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
       stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
       dangerouslySetInnerHTML=${{ __html: ICONS[name] || '' }}></svg>`;

/** Re-render whenever the session publishes new state. */
export function useSession(session) {
  const [, tick] = useState(0);
  useEffect(() => session.subscribe(() => tick((t) => t + 1)), [session]);
  return session;
}

/** Re-render every `ms` (for countdowns that change without new state). */
export function useTicker(ms = 1000) {
  const [, tick] = useState(0);
  useEffect(() => { const id = setInterval(() => tick((t) => t + 1), ms); return () => clearInterval(id); }, [ms]);
}

/** Red bar when the gateway has not answered for a while: the car locks itself when the lease lapses. */
export function ConnectionBanner({ session }) {
  useTicker(500);
  const gone = session.lastOk ? (Date.now() - session.lastOk) / 1000 : 0;
  if (session.online || gone < 1.5) return null;
  return html`<div class="banner" role="alert"><${Icon} name="wifi-off" size=${18} />
    <span>连不上小车 ${gone.toFixed(0)} 秒 · 控制租约到期后小车会自动锁停</span></div>`;
}

/** Compact, sticky status: state, reason, chips, three numbers. Used on the control page. */
export function StatusStrip({ s }) {
  const nav = s.nav, info = stateInfo(nav.state);
  return html`
    <section class=${`strip tone-${info.tone}`} aria-live="polite">
      <div class="strip-row">
        <span class="state-pill"><span class="pulse"></span>${info.label}</span>
        <span class="strip-nums">
          <span><b>${nav.command.linear.toFixed(2)}</b> m/s</span>
          <span><b>${nav.command.angular.toFixed(2)}</b> rad/s</span>
          <span>上限 <b>${s.speed.limitMps.toFixed(2)}</b></span>
        </span>
      </div>
      <p class="reason">${nav.reason}</p>
      <div class="chips scroll">${chipsOf(nav).map((c) => html`<span class=${`chip ${c.tone}`}>${c.text}</span>`)}</div>
    </section>`;
}

/** Big status card (status board). */
export function StatusCard({ s }) {
  const nav = s.nav, info = stateInfo(nav.state), speed = s.speed;
  return html`
    <section class=${`status big tone-${info.tone}`} aria-live="polite">
      <div class="status-head">
        <span class="state-pill"><span class="pulse"></span>${info.label}</span>
        <span class="muted small">${s.lease ? `控制者：${s.lease.owner}` : '无人控制'}</span>
      </div>
      <p class="reason">${nav.reason}</p>
      <div class="chips">${chipsOf(nav).map((c) => html`<span class=${`chip ${c.tone}`}>${c.text}</span>`)}</div>
      <div class="metrics">
        <div><b>${nav.command.linear.toFixed(2)}</b><span>速度 m/s</span></div>
        <div><b>${nav.command.angular.toFixed(2)}</b><span>转向 rad/s</span></div>
        <div><b>${speed.limitMps.toFixed(2)}</b><span>上限 m/s</span></div>
      </div>
    </section>`;
}

/** Last `seconds` of speed (actual command after every limit), the speed limit and the nearest obstacle. */
export function TrendChart({ session, seconds = 60, height = 170 }) {
  const box = useRef(null), plot = useRef(null);
  useEffect(() => {
    const make = () => {
      plot.current?.destroy();
      const width = box.current.clientWidth || 320;
      plot.current = new uPlot({
        width, height, cursor: { show: false }, legend: { show: true, live: false },
        scales: { x: { time: true, range: () => { const now = Date.now() / 1000; return [now - seconds, now]; } }, v: { range: (u, lo, hi) => [Math.min(0, lo), Math.max(0.15, hi * 1.1)] },
                  d: { range: (u, lo, hi) => [0, Math.max(1, Math.min(5, hi * 1.1))] } },
        axes: [
          { stroke: css('--muted'), grid: { stroke: css('--line'), width: 1 }, values: (u, ts) => ts.map((t) => `${Math.round(t - Date.now() / 1000)}s`) },
          { scale: 'v', stroke: css('--muted'), grid: { stroke: css('--line'), width: 1 }, size: 42, values: (u, vs) => vs.map((v) => v.toFixed(2)) },
          { scale: 'd', side: 1, stroke: css('--muted'), grid: { show: false }, size: 34, values: (u, vs) => vs.map((v) => `${v}m`) },
        ],
        series: [{}, { label: '速度 m/s', scale: 'v', stroke: css('--accent'), width: 2, points: { show: false } },
                 { label: '上限', scale: 'v', stroke: css('--wait'), width: 1, dash: [6, 4], points: { show: false } },
                 { label: '最近障碍 m', scale: 'd', stroke: css('--go'), width: 1.5, points: { show: false } }],
      }, [[], [], [], []], box.current);
    };
    make();
    const ro = new ResizeObserver(() => { if (plot.current && box.current.clientWidth && Math.abs(plot.current.width - box.current.clientWidth) > 4) plot.current.setSize({ width: box.current.clientWidth, height }); });
    ro.observe(box.current);
    const mq = matchMedia('(prefers-color-scheme: dark)'); mq.addEventListener('change', make);
    const id = setInterval(() => {
      const cut = Date.now() / 1000 - seconds, h = session.history.filter((p) => p.t >= cut);
      plot.current?.setData([h.map((p) => p.t), h.map((p) => p.v), h.map((p) => p.lim), h.map((p) => p.clr)]);
    }, 500);
    return () => { clearInterval(id); ro.disconnect(); mq.removeEventListener('change', make); plot.current?.destroy(); };
  }, [session]);
  return html`<div class="trend" ref=${box} aria-label="最近 ${seconds} 秒的速度与最近障碍"></div>`;
}

/** Leaflet map kept alive across renders; tools: locate, fit, follow. */
export function MapView({ grid, nav, pendingGoal, pick, onPick, cls = '' }) {
  const el = useRef(null), robot = useRef(null), pickRef = useRef(onPick);
  const [follow, setFollow] = useState(false);
  pickRef.current = onPick;
  useEffect(() => {
    robot.current = new RobotMap(el.current, { onPick: onPick ? (p) => pickRef.current?.(p) : null });
    const mq = matchMedia('(prefers-color-scheme: dark)');
    const restyle = () => robot.current.restyle();
    mq.addEventListener('change', restyle);
    return () => { mq.removeEventListener('change', restyle); robot.current.map.remove(); };
  }, []);
  useEffect(() => { robot.current.follow = follow; });
  useEffect(() => { robot.current?.update(grid, nav, pendingGoal, pick); });
  return html`
    <div class=${`mapbox ${cls}`}>
      <div ref=${el} class="map" aria-label=${onPick ? '地图：点按选择目标' : '地图'}></div>
      <div class="map-tools">
        <button type="button" title="定位到小车" aria-label="定位到小车" onClick=${() => robot.current.locate()}><${Icon} name="locate-fixed" /></button>
        <button type="button" title="显示全部" aria-label="显示全部" onClick=${() => robot.current.fit()}><${Icon} name="scan" /></button>
        <button type="button" title="跟随小车" aria-label="跟随小车" class=${follow ? 'on' : ''} onClick=${() => setFollow(!follow)}><${Icon} name="navigation" /></button>
      </div>
      ${nav?.target && html`<span class="map-note">目标 ${fmt.pt(nav.target)}</span>`}
    </div>`;
}
