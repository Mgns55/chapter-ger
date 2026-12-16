"""Look and behaviour of the setup web app (Franz / Franz Pro).

Kept apart from ``setup_server`` so the styles and the script are plain text
(no ``str.format`` brace doubling). ``setup_server`` renders the markup.

Design: purple body and yellow knobs of the logo; dark "now playing" stage,
light or dark everything else (follows the phone); bottom dock with five
sections; settings save the moment they change.
"""

from __future__ import annotations

# 24 x 24 stroke icons (round caps), drawn for this page.
ICON_PATHS = {
    "now": '<path d="M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3"/>',
    "listening": '<path d="M3 3v18h18"/><path d="M8 17v-4"/><path d="M13 17V7"/><path d="M18 17v-7"/>',
    "settings": '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
    "connections": '<path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><path d="M12 20h.01"/>',
    "system": '<rect x="4" y="4" width="16" height="16" rx="2.5"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 1.5v2.5M15 1.5v2.5M9 20v2.5M15 20v2.5M20 9h2.5M20 15h2.5M1.5 9H4M1.5 15H4"/>',
    "back30": '<path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1L3.5 8.5"/><path d="M3.5 3.5v5h5"/>',
    "fwd30": '<path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1l2.6 2.6"/><path d="M20.5 3.5v5h-5"/>',
    "vol-low": '<path d="M11 5 6 9H2.5v6H6l5 4V5z"/>',
    "vol-high": '<path d="M11 5 6 9H2.5v6H6l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M19 5a10 10 0 0 1 0 14"/>',
    "moon": '<path d="M20.5 14.5A8.5 8.5 0 1 1 9.5 3.5a7 7 0 0 0 11 11z"/>',
    "speaker": '<rect x="5" y="2.5" width="14" height="19" rx="2.5"/><circle cx="12" cy="14.5" r="3.5"/><path d="M12 6.5h.01"/>',
    "headphones": '<path d="M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "wifi": '<path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><path d="M12 20h.01"/>',
    "server": '<rect x="3" y="3.5" width="18" height="7" rx="2"/><rect x="3" y="13.5" width="18" height="7" rx="2"/><path d="M7 7h.01M7 17h.01"/>',
    "bluetooth": '<path d="m7 7 10 10-5 5V2l5 5L7 17"/>',
    "battery": '<rect x="2" y="7" width="17" height="10" rx="2.5"/><path d="M22 11v2"/>',
    "home": '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "speed": '<path d="M12 14l4-4"/><path d="M3.3 17a9.5 9.5 0 1 1 17.4 0"/>',
    "stack": '<path d="m12 3 9 5-9 5-9-5 9-5z"/><path d="m3 13 9 5 9-5"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "sort": '<path d="M3 6h13M3 12h9M3 18h5"/><path d="M18 9v12M15 18l3 3 3-3"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "screen": '<rect x="2.5" y="4" width="19" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
    "click": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5"/>',
    "voice": '<path d="M12 2.5a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0v-6a3 3 0 0 0-3-3z"/><path d="M19 10.5v1a7 7 0 0 1-14 0v-1M12 18.5V22"/>',
    "podcast": '<circle cx="12" cy="11" r="2"/><path d="M8.5 15.5a5 5 0 1 1 7 0"/><path d="M5.6 18.4a9 9 0 1 1 12.8 0"/><path d="M12 13v8"/>',
    "download": '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
    "power": '<path d="M12 2.5v9"/><path d="M18.4 6.6a9 9 0 1 1-12.8 0"/>',
    "reset": '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/>',
    "disk": '<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    "chip": '<rect x="4" y="4" width="16" height="16" rx="2.5"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 1.5v2.5M15 1.5v2.5M9 20v2.5M15 20v2.5M20 9h2.5M20 15h2.5M1.5 9H4M1.5 15H4"/>',
    "chevron": '<path d="m6 9 6 6 6-6"/>',
    "book": '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V2.5H6.5A2.5 2.5 0 0 0 4 5v14.5z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>',
    "close": '<path d="M18 6 6 18M6 6l12 12"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "share": '<path d="M12 3v12"/><path d="m7 8 5-5 5 5"/><path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7"/>',
}

FILLED_ICONS = {
    "play": '<path d="M8 5.2v13.6a1 1 0 0 0 1.53.85l10.9-6.8a1 1 0 0 0 0-1.7L9.53 4.35A1 1 0 0 0 8 5.2z"/>',
    "pause": '<rect x="6" y="4.5" width="4.2" height="15" rx="1.3"/><rect x="13.8" y="4.5" width="4.2" height="15" rx="1.3"/>',
}


def icon(name: str, css_class: str = "icon") -> str:
    if name in FILLED_ICONS:
        return (
            f'<svg class="{css_class}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" '
            f'data-icon="{name}">{FILLED_ICONS[name]}</svg>'
        )
    return (
        f'<svg class="{css_class}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICON_PATHS[name]}</svg>'
    )


STYLES = r"""
:root {
  color-scheme: light dark;
  --bg: #f4f1f9;
  --bg-elev: #ffffff;
  --bg-sunken: #ebe6f3;
  --text: #19131f;
  --text-2: #5d5470;
  --text-3: #8d84a0;
  --line: rgba(45, 20, 80, 0.10);
  --purple: #7c4db8;
  --purple-deep: #4a2878;
  --purple-ink: #5d33a0;
  --purple-soft: rgba(124, 77, 184, 0.12);
  --yellow: #f7c928;
  --yellow-ink: #2a1f00;
  --ok: #1d9a68;
  --warn: #c98a00;
  --bad: #d2443a;
  --bad-soft: rgba(210, 68, 58, 0.12);
  --shadow-s: 0 1px 2px rgba(35, 15, 70, 0.06);
  --shadow-m: 0 1px 2px rgba(35, 15, 70, 0.05), 0 10px 30px rgba(35, 15, 70, 0.08);
  --glass: rgba(255, 255, 255, 0.74);
  --glass-line: rgba(45, 20, 80, 0.08);
  --r-xl: 28px;
  --r-l: 20px;
  --r-m: 14px;
  --r-s: 10px;
  --ease: cubic-bezier(.2, .8, .2, 1);
  --font: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", "Segoe UI", Roboto, "Helvetica Neue", system-ui, sans-serif;
  --font-display: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", "Segoe UI", Roboto, system-ui, sans-serif;
  --safe-top: env(safe-area-inset-top, 0px);
  --safe-bottom: env(safe-area-inset-bottom, 0px);
  --dock-h: 63px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0e0916;
    --bg-elev: #19122a;
    --bg-sunken: #130d20;
    --text: #f3eefb;
    --text-2: #b6a9ca;
    --text-3: #85799b;
    --line: rgba(255, 255, 255, 0.075);
    --purple: #a77bf3;
    --purple-ink: #c8a8ff;
    --purple-soft: rgba(167, 123, 243, 0.16);
    --bad: #ff6b5e;
    --bad-soft: rgba(255, 107, 94, 0.14);
    --ok: #3fd39a;
    --shadow-s: none;
    --shadow-m: 0 0 0 1px rgba(255, 255, 255, 0.04), 0 12px 32px rgba(0, 0, 0, 0.35);
    --glass: rgba(26, 18, 40, 0.72);
    --glass-line: rgba(255, 255, 255, 0.08);
  }
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
html { -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }
body {
  margin: 0;
  min-height: 100vh;
  background: var(--bg);
  color: var(--text);
  font: 16px/1.45 var(--font);
  -webkit-font-smoothing: antialiased;
  -webkit-tap-highlight-color: transparent;
  overflow-x: hidden;
}
button, input, select { font: inherit; color: inherit; }
button { cursor: pointer; }
a { color: var(--purple-ink); }
code {
  font: 0.88em ui-monospace, "SF Mono", Menlo, monospace;
  background: var(--bg-sunken);
  border-radius: 6px;
  padding: 1px 6px;
  overflow-wrap: anywhere;
}
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
}
.icon { width: 22px; height: 22px; flex: none; }
:focus-visible { outline: 3px solid var(--yellow); outline-offset: 2px; border-radius: 10px; }

/* ---------- top bar ---------- */
.topbar {
  position: sticky; top: 0; z-index: 20;
  padding: calc(var(--safe-top) + 10px) 20px 10px;
  display: flex; align-items: center; gap: 12px;
  background: color-mix(in srgb, var(--bg) 82%, transparent);
  -webkit-backdrop-filter: saturate(180%) blur(20px);
  backdrop-filter: saturate(180%) blur(20px);
  transition: box-shadow .2s var(--ease);
}
.topbar.is-scrolled { box-shadow: 0 1px 0 var(--line); }
.app-brand { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
.app-logo { display: block; flex: none; line-height: 0; }
.app-logo img { height: 38px; width: auto; display: block; }
.pro-badge { display: inline-flex; align-items: center; height: 22px; padding: 0 9px; border-radius: 999px; background: var(--yellow); color: #2E1946; font-size: 12px; font-weight: 800; letter-spacing: .04em; }
.device-name { font-size: 13px; font-weight: 600; color: var(--text-3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.status-pills { display: flex; gap: 6px; flex: none; }
.pill {
  display: inline-flex; align-items: center; gap: 5px;
  height: 28px; padding: 0 10px;
  border-radius: 999px;
  background: var(--bg-elev);
  box-shadow: var(--shadow-s), inset 0 0 0 1px var(--line);
  font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums;
  color: var(--text-2);
}
.pill .icon { width: 16px; height: 16px; }
.pill .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 0 3px color-mix(in srgb, var(--ok) 22%, transparent); }
.pill.is-bad .dot { background: var(--bad); box-shadow: 0 0 0 3px var(--bad-soft); }
.battery-glyph { position: relative; width: 24px; height: 12px; border-radius: 3.5px; border: 1.6px solid currentColor; opacity: .9; }
.battery-glyph::after { content: ""; position: absolute; right: -4px; top: 3px; width: 2px; height: 4px; border-radius: 0 2px 2px 0; background: currentColor; }
.battery-glyph i { position: absolute; left: 1.5px; top: 1.5px; bottom: 1.5px; border-radius: 1.5px; background: currentColor; width: calc((100% - 3px) * var(--level, .5)); }
.pill.is-low { color: var(--bad); }
.pill.is-charging { color: var(--ok); }

/* ---------- layout ---------- */
main.app-main {
  width: min(100%, 600px);
  margin: 0 auto;
  padding: 4px 16px calc(var(--dock-h) + var(--safe-bottom) + 92px);
}
.tab-panel { animation: panel-in .32s var(--ease); }
.tab-panel[hidden] { display: none; }
@keyframes panel-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
.page-title {
  margin: 10px 4px 18px;
  font: 700 32px/1.1 var(--font-display);
  letter-spacing: -0.025em;
}
.section-label {
  margin: 26px 16px 8px;
  font-size: 13px; font-weight: 600; letter-spacing: .02em;
  text-transform: uppercase;
  color: var(--text-3);
}
.section-foot { margin: 8px 16px 0; font-size: 13px; color: var(--text-3); }
.notice {
  display: flex; gap: 12px; align-items: flex-start;
  margin: 8px 0 14px; padding: 14px 16px;
  border-radius: var(--r-m);
  background: var(--purple-soft); color: var(--text);
  font-size: 15px;
}
.notice.error { background: var(--bad-soft); }
.notice > div { flex: 1; overflow-wrap: anywhere; }
.notice button { border: 0; background: none; padding: 2px; color: var(--text-3); }

/* ---------- now playing stage ---------- */
.stage {
  position: relative; isolation: isolate; overflow: hidden;
  border-radius: var(--r-xl);
  padding: 26px 22px 22px;
  color: #fff;
  background: radial-gradient(120% 80% at 50% 0%, #4a2878 0%, #26143f 55%, #150c24 100%);
  box-shadow: 0 24px 60px rgba(40, 14, 80, .35);
  text-align: center;
}
.stage-backdrop {
  position: absolute; inset: -40px; z-index: -2;
  background-position: center; background-size: cover;
  filter: blur(40px) saturate(160%);
  opacity: 0; transform: scale(1.15);
  transition: opacity .8s var(--ease);
}
.stage-backdrop.is-visible { opacity: .75; }
.stage::after {
  content: ""; position: absolute; inset: 0; z-index: -1;
  background: linear-gradient(180deg, rgba(14, 6, 26, .10) 0%, rgba(14, 6, 26, .55) 55%, rgba(14, 6, 26, .82) 100%);
}
.cover {
  position: relative;
  width: min(68vw, 270px); aspect-ratio: 1;
  margin: 4px auto 22px;
  border-radius: 18px; overflow: hidden;
  background: rgba(255, 255, 255, .06);
  box-shadow: 0 22px 50px rgba(0, 0, 0, .45), 0 0 0 1px rgba(255, 255, 255, .08) inset;
  transition: transform .5s var(--ease);
}
.stage[data-playing="0"] .cover { transform: scale(.92); }
.cover img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; opacity: 0; transition: opacity .5s var(--ease); }
.cover img.is-loaded { opacity: 1; }
.cover-fallback { position: absolute; inset: 0; display: grid; place-items: center; }
.cover-fallback img { position: static; width: 82%; height: auto; opacity: 1; filter: drop-shadow(0 10px 18px rgba(0, 0, 0, .35)); }
.stage[data-has-session="1"] .franz-idle, .stage[data-has-session="0"] .franz-play { display: none; }
.cover-fallback img.franz-idle { width: 100%; height: 100%; object-fit: cover; filter: none; }
/* nothing playing: the stage takes the colour of the standby animation, so Franz floats freely */
.stage[data-has-session="0"] { background: #410D50; }
.stage[data-has-session="0"]::after { background: none; }
.stage[data-has-session="0"] .cover { background: #410D50; box-shadow: none; transform: none; }
.mini-art img.mini-franz { position: absolute; inset: 3px; width: calc(100% - 6px); height: auto; top: 50%; transform: translateY(-50%); }
.notice-franz { width: 54px; height: auto; flex: none; margin: -6px 0 -6px -4px; }
.empty-franz { width: 150px; height: auto; display: block; margin: 0 auto 6px; }
.eyebrow {
  margin: 0 0 6px;
  font-size: 12px; font-weight: 700; letter-spacing: .09em; text-transform: uppercase;
  color: var(--yellow);
  min-height: 1em;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.stage-title {
  margin: 0;
  font: 700 24px/1.2 var(--font-display);
  letter-spacing: -0.02em;
  text-wrap: balance;
  overflow-wrap: anywhere;
}
.stage-author { margin: 6px 0 0; color: rgba(255, 255, 255, .72); font-size: 16px; }
.stage-hint { margin: 10px auto 0; max-width: 30ch; color: rgba(255, 255, 255, .7); font-size: 15px; }
.progress { margin: 22px 2px 6px; }
.progress-track { position: relative; height: 6px; border-radius: 3px; background: rgba(255, 255, 255, .18); overflow: hidden; }
.progress-fill { position: absolute; inset: 0 auto 0 0; width: 0; border-radius: 3px; background: linear-gradient(90deg, #ffe07a, var(--yellow)); transition: width 1s linear; }
.progress-times { display: flex; justify-content: space-between; margin-top: 8px; font-size: 12.5px; font-variant-numeric: tabular-nums; color: rgba(255, 255, 255, .66); }
.transport { display: flex; align-items: center; justify-content: center; gap: 26px; margin: 14px 0 18px; }
.transport form { margin: 0; }
.seek-button {
  position: relative; width: 56px; height: 56px; border: 0; border-radius: 50%;
  display: grid; place-items: center;
  background: rgba(255, 255, 255, .10); color: #fff;
  transition: transform .15s var(--ease), background .2s;
}
.seek-button .icon { width: 30px; height: 30px; stroke-width: 1.8; }
.seek-button b { position: absolute; font-size: 10px; font-weight: 800; top: 50%; left: 50%; transform: translate(-50%, -40%); }
.seek-button:active { transform: scale(.9); background: rgba(255, 255, 255, .18); }
.play-button {
  width: 80px; height: 80px; border: 0; border-radius: 50%;
  display: grid; place-items: center;
  background: var(--yellow); color: var(--yellow-ink);
  box-shadow: 0 10px 30px rgba(247, 201, 40, .38), inset 0 -3px 0 rgba(0, 0, 0, .12);
  transition: transform .15s var(--ease), box-shadow .2s;
}
.play-button .icon { width: 34px; height: 34px; }
.play-button [data-icon="play"] { transform: translateX(2px); }
.play-button:active { transform: scale(.93); }
.play-button:disabled { opacity: .7; }
.play-button.is-pending { animation: pulse 1s ease-in-out infinite; }
@keyframes pulse { 50% { box-shadow: 0 10px 40px rgba(247, 201, 40, .65); } }
.volume-form { display: flex; align-items: center; gap: 12px; margin: 0; padding: 0 4px; }
.volume-form .icon { width: 20px; height: 20px; color: rgba(255, 255, 255, .7); }
.volume-percent { min-width: 44px; text-align: right; font-size: 14px; font-weight: 700; font-variant-numeric: tabular-nums; color: rgba(255, 255, 255, .85); }
input[type="range"].volume-slider {
  --value: 50%;
  flex: 1; height: 28px; margin: 0; background: transparent;
  -webkit-appearance: none; appearance: none;
}
.volume-slider::-webkit-slider-runnable-track {
  height: 6px; border-radius: 3px;
  background: linear-gradient(90deg, #fff var(--value), rgba(255, 255, 255, .2) var(--value));
}
.volume-slider::-moz-range-track { height: 6px; border-radius: 3px; background: rgba(255, 255, 255, .2); }
.volume-slider::-moz-range-progress { height: 6px; border-radius: 3px; background: #fff; }
.volume-slider::-webkit-slider-thumb {
  -webkit-appearance: none; width: 24px; height: 24px; margin-top: -9px; border-radius: 50%;
  background: #fff; box-shadow: 0 2px 10px rgba(0, 0, 0, .35); border: 0;
}
.volume-slider::-moz-range-thumb { width: 24px; height: 24px; border-radius: 50%; background: #fff; border: 0; box-shadow: 0 2px 10px rgba(0, 0, 0, .35); }
.stage .hidden, .hidden { display: none !important; }

/* ---------- quick controls ---------- */
.quick { display: grid; gap: 12px; margin-top: 16px; }
.quick-card {
  background: var(--bg-elev); border-radius: var(--r-l);
  box-shadow: var(--shadow-m);
  padding: 14px 14px 14px 16px;
}
.quick-head { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.quick-head strong { font-size: 15px; font-weight: 600; flex: 1; }
.quick-head .meta { font-size: 13px; color: var(--purple-ink); font-weight: 600; font-variant-numeric: tabular-nums; }
.tile-icon {
  width: 30px; height: 30px; border-radius: 9px; flex: none;
  display: grid; place-items: center;
  background: var(--purple); color: #fff;
}
.tile-icon .icon { width: 18px; height: 18px; }
.tile-icon.yellow { background: var(--yellow); color: var(--yellow-ink); }
.tile-icon.green { background: #24a36f; }
.tile-icon.blue { background: #3a7bea; }
.tile-icon.grey { background: #8e88a0; }
.tile-icon.red { background: #e0473c; }
.tile-icon.night { background: #2c2350; color: var(--yellow); }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip {
  flex: 1 1 auto; min-height: 40px; padding: 0 14px;
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  border: 0; border-radius: 12px;
  background: var(--bg-sunken); color: var(--text);
  font-size: 14.5px; font-weight: 600;
  transition: background .2s var(--ease), color .2s, transform .12s;
}
.chip .icon { width: 17px; height: 17px; }
.chip:active { transform: scale(.96); }
.chip.is-active { background: var(--purple); color: #fff; box-shadow: 0 6px 16px color-mix(in srgb, var(--purple) 35%, transparent); }
.status-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 12px; }
.status-tile {
  background: var(--bg-elev); border-radius: var(--r-l); box-shadow: var(--shadow-m);
  padding: 14px; min-width: 0;
  display: flex; flex-direction: column; gap: 10px;
}
.status-tile .label { font-size: 13px; color: var(--text-3); font-weight: 600; }
.status-tile .value { font-size: 15px; font-weight: 600; line-height: 1.3; overflow-wrap: anywhere; }
.status-tile .value strong { font-weight: 600; }
.status-tile .ok, .ok { color: var(--ok); }
.status-tile .bad, .bad { color: var(--bad); }

/* ---------- grouped lists (settings) ---------- */
.group {
  background: var(--bg-elev); border-radius: var(--r-l); box-shadow: var(--shadow-m);
  overflow: hidden;
}
.row {
  position: relative;
  display: flex; align-items: center; gap: 12px;
  min-height: 56px; padding: 11px 16px;
}
.group > :not(:first-child).row::before, .group > details:not(:first-child)::before, details > .row::before {
  content: ""; position: absolute; top: 0; left: 58px; right: 0; height: 1px; background: var(--line);
}
.row.stack { flex-direction: column; align-items: stretch; gap: 12px; }
.row.stack > .row-head { display: flex; align-items: center; gap: 12px; }
.row-text { flex: 1; min-width: 0; }
.row-title { font-size: 16px; font-weight: 500; line-height: 1.3; }
.row-sub { font-size: 13.5px; color: var(--text-3); margin-top: 2px; overflow-wrap: anywhere; }
.row form { margin: 0; }
.row-sub.ok { color: var(--ok); }
.row-sub.bad { color: var(--bad); }
.row-value { color: var(--text-3); font-size: 15px; text-align: right; }

/* switch */
.toggle-button {
  position: relative; flex: none;
  width: 51px; height: 31px; padding: 0; border: 0; border-radius: 999px;
  background: color-mix(in srgb, var(--text-3) 38%, transparent);
  transition: background .25s var(--ease);
}
.toggle-button::after {
  content: ""; position: absolute; top: 2px; left: 2px;
  width: 27px; height: 27px; border-radius: 50%;
  background: #fff; box-shadow: 0 3px 8px rgba(0, 0, 0, .18), 0 1px 1px rgba(0, 0, 0, .12);
  transition: transform .25s var(--ease);
}
.toggle-button.is-on { background: var(--purple); }
.toggle-button.is-on::after { transform: translateX(20px); }

/* segmented control */
.segmented {
  display: flex; padding: 3px; gap: 2px;
  border-radius: 11px; background: var(--bg-sunken);
}
.segmented label { flex: 1; position: relative; margin: 0; }
.segmented input { position: absolute; opacity: 0; inset: 0; margin: 0; cursor: pointer; }
.segmented span {
  display: flex; align-items: center; justify-content: center;
  min-height: 34px; padding: 0 6px; border-radius: 8px;
  font-size: 14px; font-weight: 600; color: var(--text-2);
  text-align: center; line-height: 1.15;
  transition: background .2s var(--ease), color .2s, box-shadow .2s;
}
.segmented input:checked + span { background: var(--bg-elev); color: var(--purple-ink); box-shadow: 0 2px 8px rgba(30, 10, 60, .14); }
@media (prefers-color-scheme: dark) { .segmented input:checked + span { background: #2d2242; color: #fff; } }
.segmented input:focus-visible + span { outline: 3px solid var(--yellow); }

select.select, input.field, .field {
  width: 100%; min-height: 44px; padding: 10px 12px;
  border: 1px solid var(--line); border-radius: 12px;
  background: var(--bg-sunken); color: var(--text);
  font-size: 16px;
  -webkit-appearance: none; appearance: none;
}
select.select {
  padding-right: 34px;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%238d84a0' stroke-width='2.4' stroke-linecap='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
  background-repeat: no-repeat; background-position: right 10px center; background-size: 16px;
}
.select.compact { width: auto; min-width: 104px; min-height: 36px; padding: 6px 30px 6px 12px; font-size: 15px; font-weight: 600; color: var(--purple-ink); background-color: var(--purple-soft); border: 0; }
.field:focus, select.select:focus { outline: none; border-color: var(--purple); box-shadow: 0 0 0 3px var(--purple-soft); }
label.field-label { display: block; margin: 14px 0 6px; font-size: 13.5px; font-weight: 600; color: var(--text-2); }
.stepper { display: inline-flex; align-items: center; gap: 8px; }
.stepper input { width: 72px; text-align: center; font-weight: 600; }

/* buttons */
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 8px;
  min-height: 48px; width: 100%; padding: 0 18px;
  border: 0; border-radius: 14px;
  background: var(--purple); color: #fff;
  font-size: 16px; font-weight: 600;
  transition: transform .12s var(--ease), filter .2s;
}
.btn:active { transform: scale(.98); filter: brightness(.95); }
.btn .icon { width: 19px; height: 19px; }
.btn.secondary { background: var(--purple-soft); color: var(--purple-ink); }
.btn.danger { background: var(--bad-soft); color: var(--bad); }
.btn.danger.solid { background: var(--bad); color: #fff; }
.btn.yellow { background: var(--yellow); color: var(--yellow-ink); }
.btn.small { width: auto; min-height: 36px; padding: 0 14px; border-radius: 10px; font-size: 14.5px; }
.btn-row { display: flex; gap: 10px; margin-top: 12px; }
.btn-row > * { flex: 1; }
.card-body { padding: 16px; }
.card-body p { margin: 0 0 12px; color: var(--text-2); font-size: 15px; }
.card-body p:last-child { margin-bottom: 0; }

/* disclosure */
details.disclosure > summary {
  list-style: none; cursor: pointer;
  display: flex; align-items: center; gap: 12px;
  min-height: 56px; padding: 11px 16px;
}
details.disclosure > summary::-webkit-details-marker { display: none; }
details.disclosure > summary .chev { margin-left: auto; color: var(--text-3); transition: transform .25s var(--ease); }
details.disclosure[open] > summary .chev { transform: rotate(180deg); }
details.disclosure { position: relative; }
.disclosure-body { padding: 0 16px 16px; }
.badge {
  display: inline-flex; align-items: center; height: 22px; padding: 0 8px;
  border-radius: 999px; font-size: 12px; font-weight: 700;
  background: var(--purple-soft); color: var(--purple-ink);
}
.badge.ok { background: color-mix(in srgb, var(--ok) 16%, transparent); color: var(--ok); }
.badge.bad { background: var(--bad-soft); color: var(--bad); }

/* confirmations */
.confirmation-panel {
  margin: 0 16px 16px; padding: 14px;
  border-radius: var(--r-m); background: var(--bg-sunken);
  animation: panel-in .25s var(--ease);
}
.confirmation-panel strong { display: block; margin-bottom: 4px; }
.confirmation-panel p { margin: 0 0 12px; color: var(--text-2); font-size: 14.5px; }
.confirmation-actions { display: flex; gap: 10px; }
.confirmation-actions > * { flex: 1; }
.confirmation-actions form { margin: 0; }
.confirmation-actions .btn { width: 100%; }

/* listening */
.listen-card { background: var(--bg-elev); border-radius: var(--r-l); box-shadow: var(--shadow-m); padding: 18px 18px 16px; margin-bottom: 14px; }
.listen-head { display: flex; align-items: center; gap: 12px; }
.avatar {
  width: 44px; height: 44px; border-radius: 50%; flex: none;
  display: grid; place-items: center;
  background: linear-gradient(145deg, #9b6cd6, #4a2878); color: var(--yellow);
  font: 700 19px/1 var(--font-display);
}
.listen-head h3 { margin: 0; font: 650 19px/1.2 var(--font-display); letter-spacing: -0.01em; }
.listen-head p { margin: 2px 0 0; font-size: 13.5px; color: var(--text-3); }
.listen-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 16px 0 6px; }
.stat { background: var(--bg-sunken); border-radius: 14px; padding: 10px 12px; }
.stat b { display: block; white-space: nowrap; font: 700 20px/1.1 var(--font-display); font-variant-numeric: tabular-nums; letter-spacing: -0.01em; }
.stat span { font-size: 12px; color: var(--text-3); font-weight: 600; }
.bars { display: grid; grid-template-columns: repeat(7, 1fr); gap: 8px; align-items: end; height: 120px; margin: 18px 2px 4px; }
.bar { display: flex; flex-direction: column; align-items: center; gap: 6px; height: 100%; justify-content: flex-end; }
.bar i {
  display: block; width: 100%; max-width: 30px; min-height: 4px; border-radius: 7px;
  background: color-mix(in srgb, var(--purple) 55%, transparent);
  transform-origin: bottom; animation: grow .7s var(--ease) both;
}
.bar.is-today i { background: var(--yellow); }
.bar span { font-size: 11.5px; color: var(--text-3); font-weight: 600; }
.bar.is-today span { color: var(--text); }
@keyframes grow { from { transform: scaleY(0); } }
.top-books { list-style: none; margin: 14px 0 0; padding: 0; counter-reset: rank; }
.top-books li { display: flex; align-items: baseline; gap: 10px; padding: 9px 0; border-top: 1px solid var(--line); font-size: 15px; }
.top-books li::before { counter-increment: rank; content: counter(rank); width: 18px; font-weight: 700; color: var(--purple-ink); }
.top-books li span:first-child { flex: 1; min-width: 0; }
.top-books li span:last-child { color: var(--text-3); font-size: 13.5px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.empty { text-align: center; padding: 36px 20px; color: var(--text-3); }
.empty .icon { width: 40px; height: 40px; color: var(--purple); margin-bottom: 8px; }

/* podcasts */
.podcast-row { display: flex; gap: 10px; align-items: flex-start; padding: 12px 16px; position: relative; }
.podcast-row + .podcast-row::before { content: ""; position: absolute; top: 0; left: 16px; right: 0; height: 1px; background: var(--line); }
.podcast-row > div { flex: 1; min-width: 0; }
.podcast-meta { margin-top: 6px; font-size: 13px; color: var(--text-3); overflow-wrap: anywhere; }
.icon-button {
  width: 44px; height: 44px; flex: none; border: 0; border-radius: 12px;
  display: grid; place-items: center; background: var(--bg-sunken); color: var(--text-3);
}
.icon-button .icon { width: 18px; height: 18px; }

/* system */
.version-hero { display: flex; align-items: center; gap: 14px; padding: 18px 16px; }
.version-hero img { width: 54px; height: 54px; border-radius: 13px; box-shadow: 0 6px 16px rgba(40, 14, 80, .3); }
.version-hero strong { display: block; font: 700 22px/1.1 var(--font-display); letter-spacing: -0.01em; }
.system-update-status { display: block; margin-top: 3px; font-size: 14px; color: var(--text-3); }
.system-update-description { margin: 0 16px 14px; font-size: 14px; color: var(--text-2); }
.update-action { padding: 0 16px; }
.update-action .btn { margin-bottom: 16px; }
.footer-note { margin: 32px 0 0; text-align: center; font-size: 13px; color: var(--text-3); }
.footer-note svg { width: 22px; height: auto; vertical-align: -6px; margin-right: 6px; }

/* ---------- tab bar: fixed across the full width (like VinylPilot) ---------- */
.dock {
  position: fixed; z-index: 40;
  left: 0; right: 0; bottom: 0;
  display: grid; grid-template-columns: repeat(5, 1fr);
  padding: 6px 8px calc(6px + var(--safe-bottom));
  background: var(--glass);
  -webkit-backdrop-filter: saturate(180%) blur(20px);
  backdrop-filter: saturate(180%) blur(20px);
  border-top: 1px solid var(--glass-line);
}
.tab-button {
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px;
  min-width: 0; min-height: 50px; border: 0; background: none; padding: 6px 2px;
  color: var(--text-3);
  font-size: 10.5px; font-weight: 600; letter-spacing: .01em;
  border-radius: 12px;
  transition: color .2s var(--ease);
}
.tab-button .dock-icon { display: grid; place-items: center; }
.tab-button .icon { width: 24px; height: 24px; stroke-width: 1.8; }
.tab-button.is-active { color: var(--purple-ink); }
.tab-button.is-active .icon { stroke-width: 2.2; }
.tab-button span:last-child { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
@media (min-width: 700px) {
  .dock { padding-left: calc(50% - 300px); padding-right: calc(50% - 300px); }
}

/* ---------- mini player ---------- */
.mini-player {
  position: fixed; z-index: 39;
  left: 50%; transform: translateX(-50%) translateY(0);
  bottom: calc(var(--safe-bottom) + var(--dock-h) + 10px);
  width: min(calc(100% - 28px), 500px);
  display: flex; align-items: center; gap: 12px;
  padding: 8px 8px 8px 8px;
  border-radius: 18px;
  background: rgba(30, 18, 48, .88); color: #fff;
  -webkit-backdrop-filter: saturate(180%) blur(20px);
  backdrop-filter: saturate(180%) blur(20px);
  box-shadow: 0 12px 30px rgba(20, 6, 40, .35);
  transition: opacity .25s var(--ease), transform .25s var(--ease);
}
.mini-player.is-hidden { opacity: 0; pointer-events: none; transform: translateX(-50%) translateY(12px); visibility: hidden; }
.mini-open { flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; border: 0; background: none; color: inherit; text-align: left; padding: 0; }
.mini-art { width: 42px; height: 42px; border-radius: 9px; flex: none; overflow: hidden; background: rgba(255, 255, 255, .08); position: relative; }
.mini-art img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.mini-text { min-width: 0; }
.mini-text strong, .mini-text span { display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mini-text strong { font-size: 14.5px; font-weight: 600; }
.mini-text span { font-size: 12.5px; color: rgba(255, 255, 255, .65); }
.mini-play { width: 42px; height: 42px; flex: none; border: 0; border-radius: 50%; display: grid; place-items: center; background: var(--yellow); color: var(--yellow-ink); }
.mini-play .icon { width: 20px; height: 20px; }
.mini-play [data-icon="play"] { transform: translateX(1px); }

/* ---------- toast ---------- */
.toast {
  position: fixed; z-index: 60; left: 50%;
  top: calc(var(--safe-top) + 12px);
  transform: translate(-50%, -20px); opacity: 0; pointer-events: none;
  display: flex; align-items: center; gap: 8px;
  padding: 10px 16px; border-radius: 999px;
  background: rgba(25, 16, 40, .92); color: #fff;
  font-size: 14.5px; font-weight: 600;
  box-shadow: 0 10px 30px rgba(0, 0, 0, .25);
  transition: opacity .25s var(--ease), transform .25s var(--ease);
  max-width: calc(100% - 32px);
}
.toast .icon { width: 18px; height: 18px; color: var(--yellow); }
.toast.is-visible { opacity: 1; transform: translate(-50%, 0); }
.toast.is-error .icon { color: #ff8a80; }

@media (min-width: 700px) {
  .page-title { font-size: 36px; }
  .status-grid { grid-template-columns: repeat(4, 1fr); }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; }
}
"""


SCRIPT = r"""
(function () {
  "use strict";
  var T = JSON.parse(document.getElementById("ui-texts").textContent);
  var csrfToken = document.querySelector('meta[name="chapter-csrf-token"]').getAttribute("content");
  var tabButtons = Array.prototype.slice.call(document.querySelectorAll("[data-tab-target]"));
  var tabPanels = document.querySelectorAll("[data-tab-panel]");
  var tabStorageKey = "chapter-admin-tab";
  var latest = null;
  var pendingPlaybackAction = null;
  var volumeTimer = null;
  var volumeTouchedAt = 0;
  var lastCoverId = null;
  var toastTimer = null;

  if (window.location.pathname !== "/" && window.history && window.history.replaceState) {
    window.history.replaceState(null, "", "/");   // a reload never sends a form again
  }

  function $(selector, root) { return (root || document).querySelector(selector); }
  function $all(selector, root) { return Array.prototype.slice.call((root || document).querySelectorAll(selector)); }
  function haptic() { if (navigator.vibrate) { try { navigator.vibrate(8); } catch (error) {} } }

  function showToast(text, isError) {
    var toast = $("[data-toast]");
    if (!toast) { return; }
    toast.querySelector("span").textContent = text;
    toast.classList.toggle("is-error", Boolean(isError));
    toast.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () { toast.classList.remove("is-visible"); }, isError ? 3600 : 1800);
  }

  /* ---------- tabs (bottom dock) ---------- */
  function tabExists(tabName) { return Boolean($('[data-tab-target="' + tabName + '"]')); }
  function activateTab(tabName, moveFocus) {
    if (!tabExists(tabName)) { tabName = "overview"; }
    tabButtons.forEach(function (button) {
      var active = button.getAttribute("data-tab-target") === tabName;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
      button.setAttribute("tabindex", active ? "0" : "-1");
      if (active && moveFocus) { button.focus(); }
    });
    tabPanels.forEach(function (panel) { panel.hidden = panel.getAttribute("data-tab-panel") !== tabName; });
    document.body.setAttribute("data-tab", tabName);
    try { window.localStorage.setItem(tabStorageKey, tabName); } catch (error) {}
    updateMiniPlayer();
  }
  function savedTab() {
    try { return window.localStorage.getItem(tabStorageKey) || "overview"; } catch (error) { return "overview"; }
  }
  tabButtons.forEach(function (button, index) {
    button.addEventListener("click", function () {
      haptic();
      activateTab(button.getAttribute("data-tab-target"), false);
      window.scrollTo({top: 0, behavior: "smooth"});
    });
    button.addEventListener("keydown", function (event) {
      var nextIndex = index;
      if (event.key === "ArrowRight") { nextIndex = (index + 1) % tabButtons.length; }
      else if (event.key === "ArrowLeft") { nextIndex = (index - 1 + tabButtons.length) % tabButtons.length; }
      else if (event.key === "Home") { nextIndex = 0; }
      else if (event.key === "End") { nextIndex = tabButtons.length - 1; }
      else { return; }
      event.preventDefault();
      activateTab(tabButtons[nextIndex].getAttribute("data-tab-target"), true);
    });
  });
  $all("[data-open-tab]").forEach(function (element) {
    element.addEventListener("click", function () { activateTab(element.getAttribute("data-open-tab"), false); window.scrollTo(0, 0); });
  });

  var topbar = $(".topbar");
  window.addEventListener("scroll", function () {
    if (topbar) { topbar.classList.toggle("is-scrolled", window.scrollY > 4); }
  }, {passive: true});

  /* ---------- talking to the player ---------- */
  function encodeForm(fields) {
    var parts = [];
    for (var key in fields) {
      if (Object.prototype.hasOwnProperty.call(fields, key)) {
        parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(fields[key]));
      }
    }
    return parts.join("&");
  }
  function post(url, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {"Content-Type": "application/x-www-form-urlencoded", "X-Requested-With": "fetch"},
      body: body
    }).then(function (response) {
      if (response.status === 403) {          // player restarted: fresh page, fresh token
        window.location.reload();
        throw new Error("expired");
      }
      if (!response.ok) { throw new Error("HTTP " + response.status); }
      return response;
    });
  }
  function postPlayer(fields) {
    fields["csrf_token"] = csrfToken;
    return post("/player", encodeForm(fields)).then(function () {
      window.setTimeout(refreshPlayerStatus, 300);
      window.setTimeout(refreshPlayerStatus, 1200);
    }).catch(function (error) {
      if (error.message !== "expired") { showToast(T.unreachable, true); }
    });
  }

  /* ---------- now playing ---------- */
  function twoDigit(value) { value = String(value); return value.length < 2 ? "0" + value : value; }
  function formatDuration(seconds) {
    seconds = Math.max(0, Math.floor(seconds || 0));
    var hours = Math.floor(seconds / 3600);
    var minutes = Math.floor((seconds % 3600) / 60);
    var secs = seconds % 60;
    if (hours) { return hours + ":" + twoDigit(minutes) + ":" + twoDigit(secs); }
    return minutes + ":" + twoDigit(secs);
  }
  function livePosition(status) {
    var currentTime = Number(status.currentTime || 0);
    if (status.isPlaying && Number(status.updatedAt || 0) > 0) {
      currentTime += Math.max(0, Date.now() / 1000 - Number(status.updatedAt));
    }
    var duration = Number(status.duration || 0);
    return duration > 0 ? Math.min(currentTime, duration) : currentTime;
  }
  function renderLivePlayerTime() {
    if (!latest || !latest.hasSession) { return; }
    var position = livePosition(latest);
    var duration = Number(latest.duration || 0);
    var elapsed = $("[data-time-elapsed]");
    var remaining = $("[data-time-remaining]");
    var fill = $("[data-progress-fill]");
    var meta = $("[data-now-playing-meta]");
    if (elapsed) { elapsed.textContent = formatDuration(position); }
    if (remaining) { remaining.textContent = duration > 0 ? "-" + formatDuration(duration - position) : ""; }
    if (fill) { fill.style.width = duration > 0 ? (100 * position / duration).toFixed(2) + "%" : "0%"; }
    if (meta) { meta.textContent = duration > 0 ? formatDuration(position) + " / " + formatDuration(duration) : formatDuration(position); }
    var sleepMeta = $("[data-sleep-meta]");
    if (sleepMeta && latest.sleepTimer && latest.sleepTimer !== "chapter" && latest.isPlaying) {
      var left = Math.max(0, Number(latest.sleepRemaining || 0) - Math.max(0, Date.now() / 1000 - Number(latest.updatedAt || 0)));
      sleepMeta.textContent = T.minutesLeft.replace("{n}", String(Math.max(1, Math.ceil(left / 60))));
    }
  }
  function setPlayIcon(button, playing) {
    if (!button) { return; }
    var use = playing ? "pause" : "play";
    var template = document.getElementById("icon-" + use);
    var current = button.querySelector("svg");
    if (template && current && current.getAttribute("data-icon") !== use) {
      current.replaceWith(template.content.firstElementChild.cloneNode(true));
    }
    button.setAttribute("aria-label", playing ? T.pause : T.play);
  }
  function setCover(status) {
    var itemId = status.hasSession ? (status.itemId || "") : "";
    if (itemId === lastCoverId) { return; }
    lastCoverId = itemId;
    var url = status.hasSession ? (status.coverUrl || "") : "";
    var image = $("[data-cover]");
    var backdrop = $("[data-cover-backdrop]");
    var mini = $("[data-mini-cover]");
    if (image) { image.classList.remove("is-loaded"); }
    if (backdrop) { backdrop.classList.remove("is-visible"); }
    if (mini) { mini.hidden = true; }
    if (!url) {
      if (image) { image.removeAttribute("src"); }
      return;
    }
    var probe = new Image();
    probe.onload = function () {
      if (lastCoverId !== itemId) { return; }
      if (image) { image.src = url; image.classList.add("is-loaded"); }
      if (backdrop) { backdrop.style.backgroundImage = "url('" + url + "')"; backdrop.classList.add("is-visible"); }
      if (mini) { mini.src = url; mini.hidden = false; }
    };
    probe.src = url;
  }
  function setChoice(group, value) {
    $all("[data-" + group + "]").forEach(function (chip) {
      var active = chip.getAttribute("data-" + group) === value;
      chip.classList.toggle("is-active", active);
      chip.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }
  function applyPlayerStatus(status) {
    latest = status;
    var stage = $("[data-now-playing]");
    var title = $("[data-now-playing-title]");
    var author = $("[data-now-playing-author]");
    var chapter = $("[data-now-playing-chapter]");
    var actionInput = $("[data-playback-action]");
    var actionButton = $("[data-playback-button]");
    var slider = $("[data-volume-slider]");
    var percent = $("[data-volume-percent]");
    if (stage) {
      stage.setAttribute("data-has-session", status.hasSession ? "1" : "0");
      stage.setAttribute("data-playing", status.isPlaying ? "1" : "0");
    }
    $all("[data-session-only]").forEach(function (element) { element.classList.toggle("hidden", !status.hasSession); });
    var standby = $("[data-standby]");
    if (standby && !status.hasSession && !standby.getAttribute("src")) {
      standby.setAttribute("src", standby.getAttribute("data-src"));     // loaded only when nothing plays
    }
    $all("[data-idle-only]").forEach(function (element) { element.classList.toggle("hidden", Boolean(status.hasSession)); });
    if (title) { title.textContent = status.hasSession ? status.title : T.nothingPlaying; }
    if (author) { author.textContent = status.hasSession ? (status.author || "") : ""; }
    if (chapter) { chapter.textContent = status.hasSession ? (status.chapter || "") : ""; }
    setCover(status);
    if (status.hasSession && actionInput && actionButton) {
      if (pendingPlaybackAction) {
        var reached = pendingPlaybackAction === "play" ? status.isPlaying : !status.isPlaying;
        if (reached) { pendingPlaybackAction = null; }
      }
      if (!pendingPlaybackAction) {
        actionInput.value = status.isPlaying ? "pause" : "play";
        actionButton.disabled = false;
        actionButton.classList.remove("is-pending");
        setPlayIcon(actionButton, status.isPlaying);
      }
    } else {
      pendingPlaybackAction = null;
    }
    if (slider && document.activeElement !== slider && Date.now() - volumeTouchedAt > 1500) {
      slider.value = status.volumePercent;
      paintVolume();
    }
    if (percent && document.activeElement !== slider && Date.now() - volumeTouchedAt > 1500) {
      percent.textContent = status.volumePercent + "%";
    }
    setChoice("sleep-choice", status.sleepTimer || "");
    var sleepMeta = $("[data-sleep-meta]");
    if (sleepMeta) {
      sleepMeta.textContent = status.sleepTimer === "chapter" ? T.atChapterEnd : (status.sleepTimer ? "" : "");
    }
    setChoice("output-choice", status.output || "speaker");
    setChoice("profile-choice", status.profile || "");
    var battery = $("[data-battery]");
    if (battery) {
      var level = Number(status.batteryPercent);
      battery.hidden = !(level >= 0);
      if (level >= 0) {
        battery.querySelector("[data-battery-text]").textContent = level + " %";
        battery.style.setProperty("--level", String(Math.max(0.06, level / 100)));
        battery.classList.toggle("is-low", level <= 15 && !status.charging);
        battery.classList.toggle("is-charging", Boolean(status.charging));
        battery.setAttribute("aria-label", T.battery + " " + level + " %" + (status.charging ? ", " + T.charging : ""));
      }
    }
    renderLivePlayerTime();
    updateMiniPlayer();
  }
  function updateMiniPlayer() {
    var mini = $("[data-mini-player]");
    if (!mini) { return; }
    var onNow = document.body.getAttribute("data-tab") === "overview";
    var show = Boolean(latest && latest.hasSession) && !onNow;
    mini.classList.toggle("is-hidden", !show);
    mini.setAttribute("aria-hidden", show ? "false" : "true");
    if (!latest || !latest.hasSession) { return; }
    $("[data-mini-title]").textContent = latest.title;
    $("[data-mini-sub]").textContent = latest.chapter || latest.author || "";
    setPlayIcon($("[data-mini-play]"), latest.isPlaying);
  }
  function togglePlayback() {
    if (!latest || !latest.hasSession) { return; }
    var action = latest.isPlaying ? "pause" : "play";
    haptic();
    pendingPlaybackAction = action;
    var button = $("[data-playback-button]");
    if (button) { button.classList.add("is-pending"); setPlayIcon(button, action === "play"); }
    latest.isPlaying = action === "play";
    latest.updatedAt = Date.now() / 1000;
    latest.currentTime = livePosition(latest);
    updateMiniPlayer();
    postPlayer({action: action});
  }
  var playbackForm = $("[data-playback-form]");
  if (playbackForm) {
    playbackForm.addEventListener("submit", function (event) { event.preventDefault(); togglePlayback(); });
  }
  var miniPlay = $("[data-mini-play]");
  if (miniPlay) { miniPlay.addEventListener("click", togglePlayback); }
  $all("[data-seek]").forEach(function (button) {
    button.addEventListener("click", function () {
      if (!latest || !latest.hasSession) { return; }
      haptic();
      var seconds = Number(button.getAttribute("data-seek"));
      latest.currentTime = Math.max(0, livePosition(latest) + seconds);
      latest.updatedAt = Date.now() / 1000;
      renderLivePlayerTime();
      postPlayer({action: "seek", seconds: seconds});
    });
  });

  var slider = $("[data-volume-slider]");
  var volumePercent = $("[data-volume-percent]");
  function paintVolume() {
    if (slider) { slider.style.setProperty("--value", slider.value + "%"); }
  }
  if (slider) {
    paintVolume();
    slider.addEventListener("input", function () {
      volumeTouchedAt = Date.now();
      paintVolume();
      if (volumePercent) { volumePercent.textContent = slider.value + "%"; }
      window.clearTimeout(volumeTimer);
      volumeTimer = window.setTimeout(function () { postPlayer({action: "volume", volume: slider.value}); }, 120);
    });
    slider.addEventListener("change", function () {
      volumeTouchedAt = Date.now();
      window.clearTimeout(volumeTimer);
      postPlayer({action: "volume", volume: slider.value});
    });
  }

  $all("[data-sleep-choice]").forEach(function (chip) {
    chip.addEventListener("click", function () {
      if (!latest || !latest.hasSession) { showToast(T.startFirst, true); return; }
      haptic();
      var choice = chip.getAttribute("data-sleep-choice");
      setChoice("sleep-choice", choice);
      latest.sleepTimer = choice;
      latest.sleepRemaining = choice === "15" || choice === "30" ? Number(choice) * 60 : 0;
      latest.updatedAt = Date.now() / 1000;
      postPlayer({action: "sleep_timer", choice: choice}).then(function () {
        showToast(choice ? T.sleepSet : T.sleepOff);
      });
      renderLivePlayerTime();
    });
  });
  $all("[data-output-choice]").forEach(function (chip) {
    chip.addEventListener("click", function () {
      haptic();
      var output = chip.getAttribute("data-output-choice");
      setChoice("output-choice", output);
      postPlayer({action: "output", output: output});
    });
  });
  $all("[data-profile-choice]").forEach(function (chip) {
    chip.addEventListener("click", function () {
      haptic();
      var name = chip.getAttribute("data-profile-choice");
      setChoice("profile-choice", name);
      postPlayer({action: "profile", name: name}).then(function () {
        showToast(T.switchingProfile.replace("{name}", name));
      });
    });
  });
  var miniOpen = $("[data-mini-open]");
  if (miniOpen) { miniOpen.addEventListener("click", function () { activateTab("overview", false); window.scrollTo({top: 0, behavior: "smooth"}); }); }

  function refreshPlayerStatus() {
    fetch("/player/status?_=" + Date.now(), {credentials: "same-origin", cache: "no-store"})
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (status) { if (status) { applyPlayerStatus(status); } })
      .catch(function () {});
  }
  var fallbackPollTimer = null;
  var sseStatusReceived = false;
  function startFallbackPolling() {
    if (fallbackPollTimer) { return; }
    fallbackPollTimer = window.setInterval(refreshPlayerStatus, 1500);
    refreshPlayerStatus();
  }
  function startPlayerEventStream() {
    if (!window.EventSource) { startFallbackPolling(); return; }
    try {
      var source = new EventSource("/player/events");
      source.onmessage = function (event) {
        try { applyPlayerStatus(JSON.parse(event.data)); sseStatusReceived = true; } catch (error) {}
      };
      source.onerror = function () {
        window.setTimeout(function () { if (!sseStatusReceived) { startFallbackPolling(); } }, 4000);
      };
    } catch (error) {
      startFallbackPolling();
    }
  }
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") { refreshPlayerStatus(); }
  });

  /* ---------- settings save on change ---------- */
  function flipToggle(form, on) {
    var button = form.querySelector(".toggle-button");
    var input = form.querySelector('input[name="enabled"]');
    if (button) { button.classList.toggle("is-on", on); button.setAttribute("aria-pressed", on ? "true" : "false"); }
    if (input) { input.value = on ? "0" : "1"; }
  }
  function submitAsync(form) {
    var isToggle = form.classList.contains("toggle-form") && form.querySelector('input[name="enabled"]');
    var turningOn = isToggle ? form.querySelector('input[name="enabled"]').value === "1" : false;
    var body = new URLSearchParams(new FormData(form)).toString();
    if (isToggle) { haptic(); flipToggle(form, turningOn); }
    post(form.getAttribute("action"), body).then(function () {
      if (form.hasAttribute("data-reload")) { window.location.reload(); return; }
      showToast(form.getAttribute("data-done") || T.saved);
    }).catch(function (error) {
      if (isToggle) { flipToggle(form, !turningOn); }
      if (error.message !== "expired") { showToast(T.notSaved, true); }
    });
  }
  $all("form[data-async]").forEach(function (form) {
    form.addEventListener("submit", function (event) { event.preventDefault(); submitAsync(form); });
    if (form.hasAttribute("data-autosave")) {
      form.addEventListener("change", function () { submitAsync(form); });
    }
  });

  /* ---------- confirmations ---------- */
  function closeConfirmation(panelName, restoreFocus) {
    var panel = $('[data-confirm-panel="' + panelName + '"]');
    var trigger = $('[data-confirm-trigger="' + panelName + '"]');
    if (panel) { panel.hidden = true; }
    if (trigger) {
      trigger.setAttribute("aria-expanded", "false");
      if (restoreFocus) { trigger.focus(); }
    }
  }
  $all("[data-confirm-trigger]").forEach(function (trigger) {
    trigger.addEventListener("click", function () {
      var panelName = trigger.getAttribute("data-confirm-trigger");
      $all("[data-confirm-panel]").forEach(function (panel) { closeConfirmation(panel.getAttribute("data-confirm-panel"), false); });
      var panel = $('[data-confirm-panel="' + panelName + '"]');
      if (!panel) { return; }
      panel.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      var cancelButton = panel.querySelector("[data-confirm-cancel]");
      if (cancelButton) { cancelButton.focus(); }
    });
  });
  $all("[data-confirm-cancel]").forEach(function (button) {
    button.addEventListener("click", function () {
      var panel = button.closest("[data-confirm-panel]");
      if (panel) { closeConfirmation(panel.getAttribute("data-confirm-panel"), true); }
    });
  });
  $all("[data-dismiss]").forEach(function (button) {
    button.addEventListener("click", function () { var box = button.closest(".notice"); if (box) { box.remove(); } });
  });

  /* ---------- podcasts ---------- */
  var podcastRows = $("[data-podcast-rows]");
  function attachPodcastRemoveButtons() {
    $all("[data-remove-podcast-row]").forEach(function (button) {
      if (button.getAttribute("data-bound") === "1") { return; }
      button.setAttribute("data-bound", "1");
      button.addEventListener("click", function () {
        var row = button.closest(".podcast-row");
        if (row) { row.remove(); }
        if (podcastRows && !podcastRows.querySelector(".podcast-row")) { addPodcastRow(""); }
      });
    });
  }
  function addPodcastRow(value) {
    if (!podcastRows) { return; }
    var template = document.getElementById("podcast-row-template");
    var row = template.content.firstElementChild.cloneNode(true);
    var input = row.querySelector("input");
    input.value = value || "";
    podcastRows.appendChild(row);
    attachPodcastRemoveButtons();
    input.focus();
  }
  var addPodcastRowButton = $("[data-add-podcast-row]");
  if (addPodcastRowButton) { addPodcastRowButton.addEventListener("click", function () { addPodcastRow(""); }); }
  attachPodcastRemoveButtons();

  /* ---------- software update ---------- */
  var systemUpdatePollTimer = null;
  var softwareUpdateWasInstalling = false;
  function applySystemUpdateStatus(status) {
    var statusText = $("[data-system-update-status]");
    var description = $("[data-system-update-description]");
    var trigger = $("[data-system-update-trigger]");
    var versionText = $("[data-system-update-version]");
    var badge = $("[data-update-badge]");
    var latestVersion = status.latestVersion ? "v" + status.latestVersion : "";
    if (!statusText || !description) { return; }
    if (status.phase === "installing") { softwareUpdateWasInstalling = true; }
    if (softwareUpdateWasInstalling && (status.phase === "completed" || (status.phase === "current" && !status.updateAvailable))) {
      softwareUpdateWasInstalling = false;
      window.location.replace("/");
      return;
    }
    var updateServiceIsRestarting = softwareUpdateWasInstalling && status.phase === "available" && status.updateAvailable;
    if (status.phase === "installing") {
      statusText.textContent = latestVersion ? "Installing " + latestVersion + "..." : "Installing update...";
      description.textContent = status.message || "Installing the latest stable release. Chapter will restart its services when ready.";
    } else if (updateServiceIsRestarting) {
      statusText.textContent = "Finishing update...";
      description.textContent = "Chapter is restarting with the newly installed version.";
    } else if (status.phase === "failed") {
      softwareUpdateWasInstalling = false;
      statusText.textContent = "Update failed";
      description.textContent = status.message || "The software update did not finish.";
    } else if (status.phase === "error") {
      statusText.textContent = softwareUpdateWasInstalling ? "Finishing update..." : "Update check needs attention";
      description.textContent = softwareUpdateWasInstalling
        ? "Waiting for the Chapter web service to restart."
        : (status.message || "Chapter could not check for software updates.");
    } else if (status.updateAvailable) {
      statusText.textContent = latestVersion + " available";
      description.textContent = "A newer stable version of Chapter is ready to install.";
    } else {
      statusText.textContent = "Up to date";
      description.textContent = "";
    }
    description.hidden = !description.textContent.trim();
    if (badge) { badge.hidden = !(status.updateAvailable && !softwareUpdateWasInstalling); }
    if (versionText) { versionText.textContent = latestVersion || "the latest release"; }
    if (trigger) {
      trigger.hidden = softwareUpdateWasInstalling || !status.updateAvailable;
      var label = trigger.querySelector("span");
      if (label) { label.textContent = latestVersion ? "Update to " + latestVersion : "Update"; }
      if (trigger.hidden) { closeConfirmation("update", false); }
    }
    window.clearTimeout(systemUpdatePollTimer);
    systemUpdatePollTimer = window.setTimeout(
      refreshSystemUpdateStatus,
      softwareUpdateWasInstalling ? 2000 : (status.phase === "error" ? 5000 : 900000)
    );
  }
  function refreshSystemUpdateStatus() {
    fetch("/system/update/status", {credentials: "same-origin", cache: "no-store"})
      .then(function (response) { if (!response.ok) { throw new Error(); } return response.json(); })
      .then(applySystemUpdateStatus)
      .catch(function () {
        applySystemUpdateStatus({
          phase: "error",
          latestVersion: "",
          updateAvailable: false,
          message: "Chapter could not check for software updates. It will try again automatically."
        });
      });
  }

  /* ---------- start ---------- */
  var initial = document.getElementById("initial-status");
  if (initial) { try { applyPlayerStatus(JSON.parse(initial.textContent)); } catch (error) {} }
  activateTab(savedTab(), false);
  refreshSystemUpdateStatus();
  startPlayerEventStream();
  refreshPlayerStatus();
  window.setInterval(renderLivePlayerTime, 1000);
  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("/sw.js").catch(function () {});
  }
})();
"""


def script(csrf_field_name: str) -> str:
    return SCRIPT.replace("__CSRF_FIELD__", csrf_field_name)


# Texts the script shows itself (translated by setup_server before sending).
SCRIPT_TEXTS = {
    "nothingPlaying": "Nothing playing",
    "play": "Play",
    "pause": "Pause",
    "saved": "Saved",
    "notSaved": "Not saved – is the player on?",
    "unreachable": "The player does not answer",
    "minutesLeft": "{n} min left",
    "atChapterEnd": "at the end of the chapter",
    "sleepSet": "Night timer set",
    "sleepOff": "Night timer off",
    "startFirst": "Start a book first",
    "switchingProfile": "Switching to {name}",
    "battery": "Battery",
    "charging": "charging",
}
