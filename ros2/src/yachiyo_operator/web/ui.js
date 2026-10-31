// UI pieces shared by the control page and the status board (Preact + htm, vendor/preact-htm.js).
import { html, useEffect, useRef, useState } from '/vendor/preact-htm.js';
import { ICONS } from '/icons.js';
import { stateInfo, chipsOf, fmt } from '/core.js';
import { RobotMap } from '/map.js';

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

export function StatusCard({ s, big = false }) {
  const nav = s.nav, info = stateInfo(nav.state), speed = s.speed;
  return html`
    <section class=${`status tone-${info.tone} ${big ? 'big' : ''}`} aria-live="polite">
      <div class="status-head">
        <span class="state-pill"><span class="pulse"></span>${info.label}</span>
        <span class="muted small">${s.lease ? `控制者：${s.lease.owner}${s.lease.yours ? '（本机）' : ''}` : '无人控制'}</span>
      </div>
      <p class="reason">${nav.reason}</p>
      <div class="chips">${chipsOf(nav).map((c) => html`<span class=${`chip ${c.tone}`}>${c.text}</span>`)}</div>
      <div class="metrics">
        <div><b>${nav.command ? nav.command.linear.toFixed(2) : '—'}</b><span>速度 m/s</span></div>
        <div><b>${nav.command ? nav.command.angular.toFixed(2) : '—'}</b><span>转向 rad/s</span></div>
        <div><b>${speed ? speed.limitMps.toFixed(2) : '—'}</b><span>上限 m/s</span></div>
      </div>
    </section>`;
}

/** Leaflet map kept alive across renders; tools: locate, fit, follow. */
export function MapView({ grid, nav, pendingGoal, pick, onPick, tall = false }) {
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
    <div class=${`mapbox ${tall ? 'tall' : ''}`}>
      <div ref=${el} class="map" aria-label=${onPick ? '地图：点按选择目标' : '地图'}></div>
      <div class="map-tools">
        <button type="button" title="定位到小车" onClick=${() => robot.current.locate()}><${Icon} name="locate-fixed" /></button>
        <button type="button" title="显示全部" onClick=${() => robot.current.fit()}><${Icon} name="scan" /></button>
        <button type="button" title="跟随小车" class=${follow ? 'on' : ''} onClick=${() => setFollow(!follow)}><${Icon} name="navigation" /></button>
      </div>
      ${nav?.target && html`<span class="map-note">目标 ${fmt.pt(nav.target)}</span>`}
    </div>`;
}
