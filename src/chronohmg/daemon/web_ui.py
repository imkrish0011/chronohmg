"""Zero-dependency Neural Mission Control Console HTML5 UI for ``chronohmgd`` (``/ui``).

Renders a single self-contained editorial document inspired by ChronoHMG's
visual identity (Obsidian dark default ``#0B0B0B`` and Limestone light
``#ECE8E1`` with ``#FF5D1F`` burnt-orange accents, drafting dot-grid backdrop,
frosted glass panels, corner L-bracket ticks, animated SVG Neural Constellation,
baton-pass Relay Stage, radial SVG telemetry rings, and vertical timeline feed).

Loads zero external assets, builds all dynamic HTML and SVG nodes via
``document.createElement`` / ``document.createElementNS`` and ``.textContent``
(strict XSS safety), and stores optional Bearer tokens in ``sessionStorage`` only.
"""

from __future__ import annotations

import html

_FAVICON_DATA_URI = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='6' fill='%230B0B0B'/%3E"
    "%3Cpath d='M8 23L13.5 9h3.4L11.4 23zm9 0L22.5 9h3.4L20.4 23z' fill='%23FF5D1F'/%3E"
    "%3C/svg%3E"
)

_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>/*c*/chronohmgd — Neural Mission Control</title>
<link rel="icon" type="image/svg+xml" href="__FAVICON__">
<script>
(function(){try{var t=localStorage.getItem("chronohmg_theme");if(t==="light"||t==="dark"){document.documentElement.setAttribute("data-theme",t);}}catch(_e){}})();
</script>
<style>
:root,
html[data-theme="dark"] {
  --bg: #0B0B0B;
  --surface: rgba(19, 19, 19, 0.72);
  --surface-solid: #141414;
  --surface-2: rgba(29, 29, 29, 0.78);
  --surface-well: rgba(8, 8, 8, 0.72);
  --border: rgba(237, 235, 228, 0.09);
  --border-strong: rgba(237, 235, 228, 0.20);
  --bracket: rgba(255, 93, 31, 0.55);
  --ink: #EDEBE4;
  --muted: #9A968D;
  --dim: #5D5A53;
  --accent: #FF5D1F;
  --accent-hover: #FF7640;
  --accent-soft: rgba(255, 93, 31, 0.14);
  --accent-glow: rgba(255, 93, 31, 0.34);
  --ok: #22C55E;
  --ok-soft: rgba(34, 197, 94, 0.14);
  --ok-glow: rgba(34, 197, 94, 0.38);
  --warn: #F59E0B;
  --warn-soft: rgba(245, 158, 11, 0.14);
  --err: #FB7185;
  --err-soft: rgba(251, 113, 133, 0.14);
  --grid-dot: rgba(237, 235, 228, 0.085);
  --nebula-a: rgba(255, 93, 31, 0.17);
  --nebula-b: rgba(237, 235, 228, 0.05);
  --core-fill: #0E0E0E;
  --node-fill: #151515;
  --ring-track: rgba(237, 235, 228, 0.12);
  --cold-bar: rgba(237, 235, 228, 0.26);
  --panel-shadow: 0 18px 46px rgba(0, 0, 0, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.04);
  --sans: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, Roboto, Helvetica, Arial, sans-serif;
  --serif: "Iowan Old Style", "Palatino Linotype", "Book Antiqua", Georgia, serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
}
html[data-theme="light"] {
  --bg: #ECE8E1;
  --surface: rgba(247, 244, 238, 0.78);
  --surface-solid: #F5F2EC;
  --surface-2: rgba(255, 253, 249, 0.88);
  --surface-well: rgba(234, 229, 220, 0.75);
  --border: rgba(17, 17, 17, 0.10);
  --border-strong: rgba(17, 17, 17, 0.22);
  --bracket: rgba(255, 93, 31, 0.72);
  --ink: #111111;
  --muted: #5A554C;
  --dim: #656057;
  --accent: #FF5D1F;
  --accent-hover: #E04B12;
  --accent-soft: rgba(255, 93, 31, 0.12);
  --accent-glow: rgba(255, 93, 31, 0.22);
  --ok: #15803D;
  --ok-soft: rgba(21, 128, 61, 0.12);
  --ok-glow: rgba(21, 128, 61, 0.28);
  --warn: #B45309;
  --warn-soft: rgba(180, 83, 9, 0.12);
  --err: #BE123C;
  --err-soft: rgba(190, 18, 60, 0.11);
  --grid-dot: rgba(17, 17, 17, 0.095);
  --nebula-a: rgba(255, 93, 31, 0.14);
  --nebula-b: rgba(17, 17, 17, 0.045);
  --core-fill: #F8F5EF;
  --node-fill: #FDFBF7;
  --ring-track: rgba(17, 17, 17, 0.11);
  --cold-bar: rgba(17, 17, 17, 0.24);
  --panel-shadow: 0 12px 32px rgba(17, 17, 17, 0.06), inset 0 1px 0 rgba(255, 255, 255, 0.75);
}

*, *::before, *::after { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  min-height: 100%;
  background-color: var(--bg);
  color: var(--ink);
  font-family: var(--sans);
  font-size: 14px;
  line-height: 1.48;
  overflow-x: clip;
  -webkit-font-smoothing: antialiased;
}
.mono { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.hidden { display: none !important; }

/* Atmospheric Backdrop (pure CSS, zero external assets) */
.backdrop {
  position: fixed;
  inset: 0;
  pointer-events: none;
  z-index: 0;
  overflow: hidden;
}
.backdrop-grid {
  position: absolute;
  inset: 0;
  background-image: radial-gradient(var(--grid-dot) 1px, transparent 1px);
  background-size: 28px 28px;
  -webkit-mask-image: radial-gradient(ellipse 92% 85% at 50% 24%, #000 38%, transparent 100%);
  mask-image: radial-gradient(ellipse 92% 85% at 50% 24%, #000 38%, transparent 100%);
}
.orb {
  position: absolute;
  border-radius: 50%;
  filter: blur(86px);
  will-change: transform;
}
.orb-a {
  width: 560px;
  height: 560px;
  top: -180px;
  left: -120px;
  background: radial-gradient(circle, var(--nebula-a) 0%, transparent 70%);
  animation: driftA 28s ease-in-out infinite alternate;
}
.orb-b {
  width: 480px;
  height: 480px;
  top: 22%;
  right: -140px;
  background: radial-gradient(circle, var(--nebula-b) 0%, transparent 70%);
  animation: driftB 34s ease-in-out infinite alternate;
}
@keyframes driftA {
  0% { transform: translate3d(0, 0, 0) scale(1); }
  50% { transform: translate3d(16vw, 8vh, 0) scale(1.08); }
  100% { transform: translate3d(28vw, -4vh, 0) scale(0.95); }
}
@keyframes driftB {
  0% { transform: translate3d(0, 0, 0) scale(1); }
  50% { transform: translate3d(-12vw, 12vh, 0) scale(1.06); }
  100% { transform: translate3d(-22vw, -6vh, 0) scale(0.96); }
}
@keyframes spinSlow {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
@keyframes corePulse {
  0%, 100% { opacity: 0.34; transform: scale(1); }
  50% { opacity: 0.72; transform: scale(1.07); }
}
@keyframes dotPulse {
  0%, 100% { transform: scale(1); opacity: 1; }
  50% { transform: scale(1.18); opacity: 0.8; }
}
@keyframes flowWrite {
  from { stroke-dashoffset: 24; }
  to { stroke-dashoffset: 0; }
}
@keyframes flowRead {
  from { stroke-dashoffset: 0; }
  to { stroke-dashoffset: 24; }
}
@keyframes batonFlow {
  from { background-position: 0 0; }
  to { background-position: 18px 0; }
}

.shell {
  position: relative;
  z-index: 1;
  width: 100%;
  max-width: 1380px;
  margin: 0 auto;
  padding: 14px 18px 44px;
}

/* Frosted Glass Panel + Corner L-Bracket Ticks */
.glass {
  position: relative;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  box-shadow: var(--panel-shadow);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  min-width: 0;
}
.brackets {
  background-image:
    linear-gradient(var(--bracket), var(--bracket)),
    linear-gradient(var(--bracket), var(--bracket)),
    linear-gradient(var(--bracket), var(--bracket)),
    linear-gradient(var(--bracket), var(--bracket)),
    linear-gradient(var(--bracket), var(--bracket)),
    linear-gradient(var(--bracket), var(--bracket)),
    linear-gradient(var(--bracket), var(--bracket)),
    linear-gradient(var(--bracket), var(--bracket));
  background-repeat: no-repeat;
  background-size: 13px 1.5px, 1.5px 13px, 13px 1.5px, 1.5px 13px, 13px 1.5px, 1.5px 13px, 13px 1.5px, 1.5px 13px;
  background-position:
    top left, top left,
    top right, top right,
    bottom left, bottom left,
    bottom right, bottom right;
}

/* Top Bar */
.topbar {
  position: relative;
  z-index: 10;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 14px;
  padding: 10px 16px;
  margin-bottom: 14px;
  border-radius: 12px;
}
.brand-group {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex-wrap: wrap;
}
.wordmark {
  font-family: var(--mono);
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.045em;
  color: var(--ink);
  white-space: nowrap;
}
.wordmark-mark { color: var(--accent); margin-right: 2px; }
.ver-pill {
  font-family: var(--mono);
  font-size: 10.5px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--muted);
}
.subtitle {
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--dim);
  border-left: 1px solid var(--border-strong);
  padding-left: 10px;
  white-space: nowrap;
}
.controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 6px 11px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--ink);
  font-family: var(--mono);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, transform 0.12s ease, box-shadow 0.16s ease;
  white-space: nowrap;
}
.btn:hover { border-color: var(--accent); transform: translateY(-0.5px); }
.btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; transform: none; }
.btn-accent {
  background: var(--accent);
  border-color: var(--accent);
  color: #0B0B0B;
  font-weight: 700;
  box-shadow: 0 0 20px var(--accent-glow);
}
.btn-accent:hover { background: var(--accent-hover); border-color: var(--accent-hover); color: #0B0B0B; box-shadow: 0 0 26px var(--accent-glow); }
.btn-sm { padding: 4px 10px; font-size: 11px; }
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  display: inline-block;
  flex-shrink: 0;
}
.dot-live { background: var(--ok); box-shadow: 0 0 0 3px var(--ok-soft), 0 0 10px var(--ok-glow); animation: dotPulse 2s ease-in-out infinite; }
.dot-paused { background: var(--warn); box-shadow: 0 0 0 3px var(--warn-soft); }
.dot-err { background: var(--err); box-shadow: 0 0 0 3px var(--err-soft); }
.dot-idle { background: var(--dim); opacity: 0.65; }

/* Auth & Toast Banners */
.auth-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  background: var(--warn-soft);
  border: 1px solid var(--warn);
  border-radius: 10px;
  margin-bottom: 14px;
}
.auth-bar-label { font-family: var(--mono); font-size: 11.5px; color: var(--ink); font-weight: 600; }
.toast {
  padding: 9px 14px;
  border-radius: 10px;
  font-family: var(--mono);
  font-size: 12px;
  margin-bottom: 14px;
  border: 1px solid var(--border-strong);
  background: var(--surface-solid);
  color: var(--ink);
  word-break: break-word;
  box-shadow: var(--panel-shadow);
}
.toast-ok { border-color: var(--ok); background: var(--ok-soft); }
.toast-err { border-color: var(--err); background: var(--err-soft); }
.toast-warn { border-color: var(--warn); background: var(--warn-soft); }

/* Section Common */
.section {
  padding: 16px 18px;
  margin-bottom: 14px;
}
.section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  margin-bottom: 12px;
}
.section-title {
  margin: 0;
  font-family: var(--mono);
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.12em;
  color: var(--muted);
  display: flex;
  align-items: center;
  gap: 8px;
}
.section-slash { color: var(--accent); font-weight: 700; }
.badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  font-family: var(--mono);
  font-size: 10.5px;
  font-weight: 600;
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--muted);
  max-width: 100%;
  overflow-wrap: anywhere;
}
.badge-accent { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); }
.badge-ok { border-color: var(--ok); background: var(--ok-soft); color: var(--ok); }
.badge-warn { border-color: var(--warn); background: var(--warn-soft); color: var(--warn); }
.badge-err { border-color: var(--err); background: var(--err-soft); color: var(--err); }
.badge-btn { cursor: pointer; background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
.badge-btn:hover { background: var(--accent); color: #0B0B0B; }

/* Hero Mission Grid */
.hero-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.12fr) minmax(0, 0.88fr);
  gap: 14px;
  align-items: start;
  margin-bottom: 14px;
}
.hero-panel {
  display: flex;
  flex-direction: column;
  padding: 16px 18px;
}

/* Constellation SVG */
.constellation-stage {
  position: relative;
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 360px;
  border-radius: 10px;
  background: radial-gradient(circle at 50% 50%, var(--accent-soft) 0%, transparent 56%), var(--surface-well);
  border: 1px solid var(--border);
  overflow: hidden;
  padding: 4px;
}
.constellation-svg {
  width: 100%;
  height: auto;
  max-width: 680px;
  display: block;
  overflow: visible;
}
.c-orbit-outer {
  fill: none;
  stroke: var(--border-strong);
  stroke-width: 1;
  stroke-dasharray: 2 7;
  transform-origin: 340px 210px;
  animation: spinSlow 95s linear infinite;
}
.c-orbit-mid {
  fill: none;
  stroke: var(--border);
  stroke-width: 1;
}
.c-core-halo {
  fill: var(--accent-soft);
  transform-origin: 340px 210px;
  animation: corePulse 3.8s ease-in-out infinite;
}
.c-core-bypass-track {
  fill: none;
  stroke: var(--ring-track);
  stroke-width: 2.5;
}
.c-core-bypass-arc {
  fill: none;
  stroke: var(--accent);
  stroke-width: 2.5;
  stroke-linecap: round;
  transition: stroke-dashoffset 0.45s ease;
}
.c-core-disk {
  fill: var(--core-fill);
  stroke: var(--accent);
  stroke-width: 1.6;
}
.c-synapse {
  fill: none;
  stroke: var(--border-strong);
  stroke-width: 1.25;
  stroke-dasharray: 3 5;
  opacity: 0.45;
  transition: stroke 0.25s ease, opacity 0.25s ease, stroke-width 0.25s ease;
}
.c-synapse.syn-idle {
  stroke: var(--warn);
  stroke-dasharray: 4 4;
  opacity: 0.65;
  stroke-width: 1.4;
}
.c-synapse.syn-live-write {
  stroke: var(--accent);
  stroke-dasharray: 7 5;
  stroke-width: 2;
  opacity: 0.92;
  animation: flowWrite 1.4s linear infinite;
}
.c-synapse.syn-live-read {
  stroke: var(--ok);
  stroke-dasharray: 7 5;
  stroke-width: 2;
  opacity: 0.92;
  animation: flowRead 1.4s linear infinite;
}
.c-synapse.syn-selected {
  stroke-width: 2.8;
  opacity: 1;
}
.c-pulse-dot { opacity: 0; transition: opacity 0.2s ease; }
.c-pulse-dot.active { opacity: 1; }
.c-node-group { cursor: pointer; outline: none; }
.c-node-ring-sel {
  fill: none;
  stroke: var(--accent);
  stroke-width: 1.8;
  stroke-dasharray: 3 3;
  opacity: 0;
  transition: opacity 0.2s ease;
}
.c-node-group.is-selected .c-node-ring-sel { opacity: 1; }
.c-node-disk {
  fill: var(--node-fill);
  stroke: var(--border-strong);
  stroke-width: 1.4;
  transition: stroke 0.2s ease, fill 0.2s ease, transform 0.2s ease;
}
.c-node-group:hover .c-node-disk,
.c-node-group:focus-visible .c-node-disk { stroke: var(--accent); }
.c-node-group.is-live .c-node-disk { stroke: var(--ok); stroke-width: 1.9; }
.c-node-group.is-idle .c-node-disk { stroke: var(--warn); stroke-width: 1.6; }
.c-node-dot { fill: var(--dim); opacity: 0.55; }
.c-node-group.is-live .c-node-dot { fill: var(--ok); opacity: 1; }
.c-node-group.is-idle .c-node-dot { fill: var(--warn); opacity: 1; }
.c-node-label-bg {
  fill: var(--surface-solid);
  stroke: var(--border);
  stroke-width: 1;
}
.c-node-group.is-selected .c-node-label-bg { stroke: var(--accent); }
.c-node-label {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 10.5px;
  font-weight: 600;
  fill: var(--muted);
}
.c-node-group.is-live .c-node-label,
.c-node-group.is-idle .c-node-label,
.c-node-group.is-selected .c-node-label { fill: var(--ink); }
.c-node-count {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 9.5px;
  font-weight: 600;
  fill: var(--dim);
  paint-order: stroke;
  stroke: var(--surface-solid);
  stroke-width: 3.5px;
  stroke-linejoin: round;
}
.c-node-group.is-live .c-node-count { fill: var(--ok); }
.c-node-group.is-idle .c-node-count { fill: var(--warn); }
.c-core-title {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 14px;
  font-weight: 700;
  fill: var(--ink);
  letter-spacing: -0.04em;
}
.c-core-mark { fill: var(--accent); }
.c-core-stat {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 10.5px;
  font-weight: 700;
  fill: var(--ink);
}
.c-core-sub {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 9px;
  fill: var(--muted);
  letter-spacing: 0.06em;
}
.constellation-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 10px;
  font-family: var(--mono);
  font-size: 10.5px;
  color: var(--muted);
}
.legend-items { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.legend-item { display: inline-flex; align-items: center; gap: 5px; }
.extra-agents {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 9px;
}
.agent-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--ink);
  font-family: var(--mono);
  font-size: 11px;
  cursor: pointer;
  max-width: 100%;
  overflow-wrap: anywhere;
  transition: border-color 0.15s ease, background 0.15s ease;
}
.agent-pill:hover, .agent-pill.is-selected { border-color: var(--accent); background: var(--accent-soft); }
.agent-pill-meta { color: var(--muted); font-size: 10px; }

/* Editorial Relay-Stage Handoff Card */
.scope-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.relay-track {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 28px auto 28px minmax(0, 1fr);
  align-items: center;
  gap: 6px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--surface-well);
  border: 1px solid var(--border);
  margin-bottom: 12px;
}
.relay-node {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 5px 8px;
  border-radius: 7px;
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  font-family: var(--mono);
  font-size: 11px;
  font-weight: 600;
  color: var(--ink);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.relay-node-active { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); }
.relay-core {
  padding: 5px 10px;
  border-radius: 999px;
  background: var(--core-fill);
  border: 1.4px solid var(--accent);
  font-family: var(--mono);
  font-size: 11px;
  font-weight: 700;
  color: var(--ink);
  white-space: nowrap;
  box-shadow: 0 0 14px var(--accent-glow);
}
.relay-core span { color: var(--accent); }
.relay-wire {
  height: 2px;
  position: relative;
  background: repeating-linear-gradient(90deg, var(--accent) 0 6px, transparent 6px 10px);
  background-size: 18px 2px;
  animation: batonFlow 1.2s linear infinite;
}
.relay-wire::after {
  content: "";
  position: absolute;
  right: -1px;
  top: -3px;
  border-top: 4px solid transparent;
  border-bottom: 4px solid transparent;
  border-left: 6px solid var(--accent);
}
.handoff-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-bottom: 8px;
}
.handoff-headline {
  margin: 0 0 6px;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 7px;
  line-height: 1.2;
}
.handoff-kicker {
  font-weight: 300;
  font-size: 15px;
  letter-spacing: -0.01em;
  color: var(--muted);
}
.handoff-task {
  font-family: var(--serif);
  font-size: 21px;
  font-weight: 700;
  font-style: italic;
  letter-spacing: -0.015em;
  color: var(--ink);
  overflow-wrap: anywhere;
}
.handoff-summary {
  margin: 0 0 10px;
  color: var(--ink);
  opacity: 0.88;
  font-size: 13px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.detail-row { margin-bottom: 8px; }
.detail-label {
  font-family: var(--mono);
  font-size: 9.5px;
  text-transform: uppercase;
  letter-spacing: 0.1em;
  color: var(--muted);
  margin-bottom: 4px;
}
.chip-list { display: flex; flex-wrap: wrap; gap: 5px; }
.step-list { margin: 0; padding-left: 17px; font-size: 12.5px; color: var(--ink); }
.step-list li { margin-bottom: 2px; overflow-wrap: anywhere; }
.prompt-shell {
  margin-top: auto;
  border-radius: 9px;
  border: 1px solid var(--border-strong);
  background: var(--surface-well);
  overflow: hidden;
}
.prompt-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 10px;
  background: var(--surface-2);
  border-bottom: 1px solid var(--border);
  font-family: var(--mono);
  font-size: 10.5px;
  color: var(--muted);
}
.prompt-box {
  margin: 0;
  padding: 10px 12px;
  font-family: var(--mono);
  font-size: 11px;
  line-height: 1.5;
  color: var(--ink);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 150px;
  overflow-y: auto;
  overflow-x: hidden;
}
details.collapse {
  margin-top: 10px;
  border-top: 1px solid var(--border);
  padding-top: 9px;
}
details.collapse summary {
  cursor: pointer;
  font-family: var(--mono);
  font-size: 11.5px;
  font-weight: 600;
  color: var(--accent);
  list-style: none;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
details.collapse summary::-webkit-details-marker { display: none; }
details.collapse summary::before { content: "+"; font-weight: 700; }
details.collapse[open] summary::before { content: "−"; }

/* Hairline Telemetry Strip */
.telemetry-strip {
  display: grid;
  grid-template-columns: 1.35fr 1fr 1fr 0.95fr 0.95fr;
  margin-bottom: 14px;
  overflow: hidden;
}
.tel-cell {
  padding: 14px 16px;
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  min-width: 0;
}
.tel-cell:last-child { border-right: none; }
.tel-label {
  font-family: var(--mono);
  font-size: 9.5px;
  text-transform: uppercase;
  letter-spacing: 0.11em;
  color: var(--muted);
}
.tel-value {
  font-family: var(--mono);
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.03em;
  color: var(--ink);
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
  word-break: break-word;
}
.tel-value-sm { font-size: 15px; line-height: 1.25; }
.tel-sub {
  font-family: var(--mono);
  font-size: 10.5px;
  color: var(--muted);
  word-break: break-word;
}
.tel-gauge-row {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.ring-svg { width: 52px; height: 52px; flex-shrink: 0; transform: rotate(-90deg); }
.ring-track { fill: none; stroke: var(--ring-track); stroke-width: 4.5; }
.ring-prog {
  fill: none;
  stroke: var(--accent);
  stroke-width: 4.5;
  stroke-linecap: round;
  transition: stroke-dashoffset 0.45s ease;
}
.ring-prog-ok { stroke: var(--ok); }
.tier-pair {
  display: flex;
  align-items: baseline;
  gap: 14px;
  flex-wrap: wrap;
}
.tier-num-lbl {
  font-family: var(--mono);
  font-size: 10px;
  color: var(--muted);
  margin-left: 4px;
}
.tier-bar {
  display: flex;
  height: 6px;
  width: 100%;
  border-radius: 999px;
  overflow: hidden;
  background: var(--ring-track);
  margin-top: 6px;
}
.tier-hot { background: var(--accent); height: 100%; transition: width 0.35s ease; }
.tier-cold { background: var(--cold-bar); height: 100%; transition: width 0.35s ease; }

/* Glowing Vertical Timeline Feed */
.timeline-wrap {
  max-height: 440px;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 6px 4px 6px 2px;
}
.timeline {
  position: relative;
  padding-left: 22px;
}
.timeline::before {
  content: "";
  position: absolute;
  left: 6px;
  top: 8px;
  bottom: 8px;
  width: 1.5px;
  background: linear-gradient(180deg, var(--accent) 0%, var(--border-strong) 45%, transparent 100%);
}
.tl-item {
  position: relative;
  padding: 10px 12px;
  margin-bottom: 8px;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--surface-well);
  transition: border-color 0.16s ease, background 0.16s ease;
  min-width: 0;
}
.tl-item:last-child { margin-bottom: 0; }
.tl-item:hover { border-color: var(--border-strong); background: var(--surface-2); }
.tl-dot {
  position: absolute;
  left: -20px;
  top: 15px;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--ink);
  border: 2px solid var(--bg);
}
.tl-dot-handoff { background: var(--accent); box-shadow: 0 0 10px var(--accent-glow); }
.tl-dot-recall { background: var(--ok); box-shadow: 0 0 10px var(--ok-glow); }
.tl-dot-err { background: var(--err); box-shadow: 0 0 10px var(--err-soft); }
.tl-dot-ingest { background: var(--ink); }
.tl-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 10px;
  margin-bottom: 4px;
}
.tl-left {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.tl-time { font-family: var(--mono); font-size: 11px; color: var(--dim); font-variant-numeric: tabular-nums; }
.tl-op {
  font-family: var(--mono);
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--accent);
}
.tl-op-recall { color: var(--ok); }
.tl-op-err { color: var(--err); }
.tl-op-ingest { color: var(--ink); opacity: 0.85; }
.tl-metrics {
  display: flex;
  align-items: center;
  gap: 10px;
  font-family: var(--mono);
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.tl-bypass { color: var(--ok); font-weight: 700; }
.tl-summary {
  font-family: var(--mono);
  font-size: 12px;
  color: var(--ink);
  opacity: 0.92;
  overflow-wrap: anywhere;
  word-break: break-word;
  line-height: 1.45;
}

/* Forms & Inputs */
.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
  margin-top: 10px;
}
.field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.field-full { grid-column: 1 / -1; }
.field label {
  font-family: var(--mono);
  font-size: 9.5px;
  text-transform: uppercase;
  letter-spacing: 0.09em;
  color: var(--muted);
}
.input, .select, .textarea {
  width: 100%;
  max-width: 100%;
  min-width: 0;
  background: var(--surface-well);
  color: var(--ink);
  border: 1px solid var(--border-strong);
  border-radius: 7px;
  padding: 7px 10px;
  font-family: var(--mono);
  font-size: 12px;
}
.select-inline { width: auto; max-width: 170px; padding: 4px 8px; font-size: 11px; border-radius: 999px; }
.input-inline { width: 122px; padding: 4px 9px; font-size: 11px; border-radius: 999px; }
.textarea { min-height: 66px; resize: vertical; line-height: 1.45; }
.input:focus, .select:focus, .textarea:focus { outline: 2px solid var(--accent); outline-offset: 0; border-color: var(--accent); }
.check-row {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--ink);
  cursor: pointer;
}
.form-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}
.inline-alert {
  margin-top: 8px;
  padding: 8px 11px;
  border-radius: 7px;
  font-family: var(--mono);
  font-size: 11.5px;
  border: 1px solid var(--err);
  background: var(--err-soft);
  color: var(--ink);
  word-break: break-word;
}
.inline-ok { border-color: var(--ok); background: var(--ok-soft); }

/* Segmented Command Dock */
.tabs-dock {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 4px;
  border-radius: 12px;
  background: var(--surface-well);
  border: 1px solid var(--border);
  margin-bottom: 12px;
  max-width: 100%;
}
.tab-btn {
  padding: 6px 12px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: color 0.14s ease, background 0.14s ease, border-color 0.14s ease;
}
.tab-btn:hover { color: var(--ink); }
.tab-btn[aria-selected="true"] {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 700;
}
.tab-panel { min-width: 0; }
.out-shell {
  margin-top: 10px;
  border-radius: 9px;
  border: 1px solid var(--border-strong);
  background: var(--surface-well);
  overflow: hidden;
}
.out-shell-err { border-color: var(--err); background: var(--err-soft); }
.out-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 5px 10px;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--muted);
}
.tool-result {
  margin: 0;
  padding: 11px 13px;
  font-family: var(--mono);
  font-size: 11.5px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 290px;
  overflow-y: auto;
  overflow-x: hidden;
  color: var(--ink);
}
.empty-state {
  font-family: var(--mono);
  font-size: 12px;
  color: var(--muted);
  padding: 14px 12px;
  border: 1px dashed var(--border-strong);
  border-radius: 9px;
  background: var(--surface-well);
}
.footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  font-family: var(--mono);
  font-size: 10.5px;
  color: var(--dim);
  padding: 4px 4px 0;
}

/* Responsive Breakpoints */
@media (max-width: 1180px) {
  .hero-grid { grid-template-columns: minmax(0, 1fr); }
  .telemetry-strip { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .tel-cell { border-bottom: 1px solid var(--border); }
  .tel-cell:nth-child(3n) { border-right: none; }
  .tel-cell:nth-child(n+4) { border-bottom: none; }
}
@media (max-width: 720px) {
  .shell { padding: 10px 10px 30px; }
  .topbar { padding: 10px 12px; }
  .subtitle { display: none; }
  .hero-panel, .section { padding: 13px 12px; }
  .constellation-stage { min-height: 245px; }
  .relay-track { grid-template-columns: minmax(0, 1fr) 16px auto 16px minmax(0, 1fr); padding: 8px; gap: 4px; }
  .relay-node, .relay-core { font-size: 10px; padding: 4px 6px; }
  .handoff-task { font-size: 18px; }
  .telemetry-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .tel-cell:first-child { grid-column: 1 / -1; border-right: none; }
  .tel-cell:nth-child(2n) { border-right: 1px solid var(--border); }
  .tel-cell:nth-child(2n+1) { border-right: none; }
  .tel-cell:nth-child(n+4) { border-bottom: none; }
  .tel-value { font-size: 18px; }
  .ring-svg { width: 44px; height: 44px; }
  .form-grid { grid-template-columns: minmax(0, 1fr); }
  .tabs-dock { display: flex; width: 100%; border-radius: 10px; }
  .tab-btn { font-size: 11px; padding: 5px 9px; }
  .select-inline { max-width: 100%; }
  .input-inline { width: 110px; }
  .btn { font-size: 11px; padding: 5px 9px; }
  .timeline { padding-left: 18px; }
  .tl-dot { left: -16px; }
}
@media (prefers-reduced-motion: reduce) {
  .orb-a, .orb-b, .c-orbit-outer, .c-core-halo, .dot-live, .c-synapse, .relay-wire { animation: none !important; }
}
</style>
</head>
<body>
<div class="backdrop" aria-hidden="true">
  <div class="backdrop-grid"></div>
  <div class="orb orb-a"></div>
  <div class="orb orb-b"></div>
</div>

<div class="shell">
  <header class="glass topbar">
    <div class="brand-group">
      <span class="wordmark"><span class="wordmark-mark">/*c*/</span>chronohmgd</span>
      <span class="ver-pill" id="ver-pill">v__VERSION__</span>
      <span class="subtitle">Neural Mission Control · Local</span>
    </div>
    <div class="controls">
      <button type="button" class="btn" id="btn-live" aria-pressed="true" title="Toggle 2s live polling">
        <span class="dot dot-live" id="live-dot"></span>
        <span id="live-label">Live</span>
      </button>
      <button type="button" class="btn" id="btn-theme" aria-pressed="false" title="Toggle Obsidian Dark / Limestone Light">Light</button>
      <button type="button" class="btn" id="btn-compact">Compact Now</button>
      <button type="button" class="btn" id="btn-refresh">Refresh</button>
    </div>
  </header>

  <section class="auth-bar hidden" id="auth-bar" aria-label="Bearer token authentication">
    <span class="auth-bar-label">401 Unauthorized — Bearer token required (sessionStorage only):</span>
    <input type="password" class="input" id="auth-input" placeholder="CHRONOHMGD_AUTH_TOKEN" style="max-width:250px" autocomplete="off">
    <button type="button" class="btn btn-accent btn-sm" id="btn-auth-save">Save &amp; Retry</button>
    <button type="button" class="btn btn-sm" id="btn-auth-clear">Clear</button>
  </section>

  <div class="toast hidden" id="toast" role="status" aria-live="polite"></div>

  <!-- Hero Mission Control: Neural Constellation + Relay Stage -->
  <div class="hero-grid">
    <!-- Left: Animated SVG Neural Constellation -->
    <section class="glass brackets hero-panel" aria-labelledby="constellation-heading">
      <div class="section-head">
        <h2 class="section-title" id="constellation-heading">
          <span class="section-slash">//</span>
          Agent Hub Map
          <span class="badge" id="agents-count">0 live / 0 seen</span>
        </h2>
        <button type="button" class="badge badge-btn hidden" id="btn-clear-agent">Filter: none ×</button>
      </div>

      <div class="constellation-stage">
        <svg class="constellation-svg" id="constellation-svg" viewBox="0 0 680 420" role="img" aria-label="Interactive orbital agent constellation centered on ChronoHMG Core">
          <g id="c-layer-rings">
            <circle class="c-orbit-outer" cx="340" cy="210" r="172"></circle>
            <circle class="c-orbit-mid" cx="340" cy="210" r="110"></circle>
            <circle class="c-core-halo" cx="340" cy="210" r="68"></circle>
          </g>
          <g id="c-layer-synapses"></g>
          <g id="c-layer-pulses"></g>
          <g id="c-layer-core">
            <circle class="c-core-bypass-track" cx="340" cy="210" r="59"></circle>
            <circle class="c-core-bypass-arc" id="c-core-arc" cx="340" cy="210" r="59" transform="rotate(-90 340 210)" stroke-dasharray="370.71" stroke-dashoffset="370.71"></circle>
            <circle class="c-core-disk" cx="340" cy="210" r="51"></circle>
            <text class="c-core-title" x="340" y="199" text-anchor="middle"><tspan class="c-core-mark">/*c*/</tspan>core</text>
            <text class="c-core-stat" id="c-core-hot" x="340" y="218" text-anchor="middle">0 hot · 0 cold</text>
            <text class="c-core-sub" id="c-core-bypass" x="340" y="233" text-anchor="middle">CNE 0.0%</text>
          </g>
          <g id="c-layer-nodes"></g>
        </svg>
      </div>

      <div class="constellation-legend">
        <div class="legend-items">
          <span class="legend-item"><span class="dot dot-live"></span>Live &lt;60s</span>
          <span class="legend-item"><span class="dot dot-paused"></span>Idle</span>
          <span class="legend-item"><span class="dot dot-idle"></span>Standby</span>
          <span class="legend-item"><span style="color:var(--accent)">●</span> Write → Core</span>
          <span class="legend-item"><span style="color:var(--ok)">●</span> Core → Read</span>
        </div>
        <span>Click node to filter timeline</span>
      </div>

      <div class="extra-agents hidden" id="extra-agents" aria-label="Additional connected agents"></div>
    </section>

    <!-- Right: Editorial Relay-Stage Handoff Card -->
    <section class="glass brackets hero-panel" aria-labelledby="handoff-heading">
      <div class="section-head">
        <h2 class="section-title" id="handoff-heading">
          <span class="section-slash">//</span>
          Relay Stage
        </h2>
        <div class="scope-controls">
          <select class="select select-inline" id="handoff-scope-select" aria-label="Select handoff scope">
            <option value="global">global</option>
          </select>
          <input type="text" class="input input-inline" id="handoff-scope-custom" placeholder="repo:name" aria-label="Custom scope">
          <button type="button" class="btn btn-sm" id="btn-scope-apply">Load</button>
        </div>
      </div>

      <div class="relay-track" aria-label="Cross-agent baton pass status">
        <div class="relay-node" id="relay-prev">standby</div>
        <div class="relay-wire"></div>
        <div class="relay-core"><span>/*c*/</span>core</div>
        <div class="relay-wire"></div>
        <div class="relay-node" id="relay-next">next agent</div>
      </div>

      <div id="handoff-body">
        <div class="empty-state">No handoff checkpoint saved for this scope yet.</div>
      </div>

      <div class="prompt-shell">
        <div class="prompt-bar">
          <span>handoff.prompt · <span id="handoff-tok-count">0</span> tok</span>
          <button type="button" class="btn btn-accent btn-sm" id="btn-copy-prompt">Copy Handoff Prompt</button>
        </div>
        <pre class="prompt-box" id="handoff-prompt">No handoff prompt available yet.</pre>
      </div>

      <details class="collapse" id="handoff-form-details">
        <summary>Save Handoff Checkpoint</summary>
        <form id="handoff-form" class="form-grid" novalidate>
          <div class="field">
            <label for="hf-agent">Agent ID</label>
            <input class="input" id="hf-agent" value="cli" placeholder="codex / claude-code / cli">
          </div>
          <div class="field">
            <label for="hf-scope">Scope</label>
            <input class="input" id="hf-scope" value="global" placeholder="repo:myproj">
          </div>
          <div class="field field-full">
            <label for="hf-task">Task</label>
            <input class="input" id="hf-task" placeholder="What were you working on?" required>
          </div>
          <div class="field field-full">
            <label for="hf-summary">Summary</label>
            <textarea class="textarea" id="hf-summary" placeholder="Key decisions, current state, and exact context for the next agent." required></textarea>
          </div>
          <div class="field">
            <label for="hf-next">Next Steps (comma or newline)</label>
            <textarea class="textarea" id="hf-next" placeholder="Add refresh token test&#10;Run pytest"></textarea>
          </div>
          <div class="field">
            <label for="hf-files">Files Touched (comma or newline)</label>
            <textarea class="textarea" id="hf-files" placeholder="src/auth.py, tests/test_auth.py"></textarea>
          </div>
          <div class="field field-full">
            <label for="hf-blockers">Blockers (optional, comma or newline)</label>
            <input class="input" id="hf-blockers" placeholder="Waiting on API schema confirmation">
          </div>
          <div class="field-full form-actions">
            <button type="submit" class="btn btn-accent btn-sm">Save Checkpoint</button>
            <span class="mono" style="font-size:10.5px;color:var(--muted)">Secret-scanned before write</span>
          </div>
          <div class="field-full inline-alert hidden" id="hf-alert"></div>
        </form>
      </details>
    </section>
  </div>

  <!-- Hairline Telemetry Strip with SVG Radial Gauges -->
  <section class="glass telemetry-strip" aria-label="Memory and efficiency telemetry">
    <div class="tel-cell">
      <div class="tel-label">Hot vs. Cold Tiering</div>
      <div class="tier-pair">
        <span><span class="tel-value" id="kpi-hot">-</span><span class="tier-num-lbl">hot L=0</span></span>
        <span><span class="tel-value" id="kpi-cold">-</span><span class="tier-num-lbl">cold</span></span>
      </div>
      <div class="tier-bar" aria-hidden="true">
        <div class="tier-hot" id="tier-bar-hot" style="width:100%"></div>
        <div class="tier-cold" id="tier-bar-cold" style="width:0%"></div>
      </div>
      <div class="tel-sub"><span id="kpi-hot-sub">act / val / stale</span> · <span id="kpi-cold-sub">hubs / edges</span></div>
    </div>

    <div class="tel-cell">
      <div class="tel-gauge-row">
        <svg class="ring-svg" viewBox="0 0 60 60" aria-hidden="true">
          <circle class="ring-track" cx="30" cy="30" r="24"></circle>
          <circle class="ring-prog" id="ring-cne" cx="30" cy="30" r="24" stroke-dasharray="150.8" stroke-dashoffset="150.8"></circle>
        </svg>
        <div style="min-width:0">
          <div class="tel-label">CNE Bypass</div>
          <div class="tel-value" id="kpi-cne">-</div>
          <div class="tel-sub">0-tok skipped</div>
        </div>
      </div>
    </div>

    <div class="tel-cell">
      <div class="tel-gauge-row">
        <svg class="ring-svg" viewBox="0 0 60 60" aria-hidden="true">
          <circle class="ring-track" cx="30" cy="30" r="24"></circle>
          <circle class="ring-prog ring-prog-ok" id="ring-fill" cx="30" cy="30" r="24" stroke-dasharray="150.8" stroke-dashoffset="150.8"></circle>
        </svg>
        <div style="min-width:0">
          <div class="tel-label">Budget Fill</div>
          <div class="tel-value" id="kpi-fill">-</div>
          <div class="tel-sub" id="kpi-fill-sub">token budget B</div>
        </div>
      </div>
    </div>

    <div class="tel-cell">
      <div class="tel-label">DB + WAL Footprint</div>
      <div class="tel-value" id="kpi-footprint">-</div>
      <div class="tel-sub" id="kpi-footprint-sub">cold / ckpt KB</div>
    </div>

    <div class="tel-cell">
      <div class="tel-label">Active Embedder</div>
      <div class="tel-value tel-value-sm" id="kpi-embed">-</div>
      <div class="tel-sub" id="kpi-embed-sub">tau / uptime</div>
    </div>
  </section>

  <!-- Glowing Vertical Timeline Activity Feed -->
  <section class="glass section" aria-labelledby="feed-heading">
    <div class="section-head">
      <h2 class="section-title" id="feed-heading">
        <span class="section-slash">//</span>
        Signal Timeline
        <span class="badge" id="feed-count">0</span>
      </h2>
      <div class="scope-controls">
        <select class="select select-inline" id="feed-agent-filter" aria-label="Filter timeline by agent">
          <option value="">All agents</option>
        </select>
        <select class="select select-inline" id="feed-scope-filter" aria-label="Filter timeline by scope">
          <option value="">All scopes</option>
        </select>
      </div>
    </div>
    <div class="timeline-wrap" id="feed-wrap">
      <div class="timeline" id="feed-rows">
        <div class="empty-state">No signal events recorded yet.</div>
      </div>
    </div>
  </section>

  <!-- Segmented Command Dock -->
  <section class="glass section" aria-labelledby="tools-heading">
    <div class="section-head">
      <h2 class="section-title" id="tools-heading">
        <span class="section-slash">//</span>
        Command Dock
      </h2>
    </div>
    <div class="tabs-dock" role="tablist" aria-label="Kernel tools">
      <button type="button" class="tab-btn" role="tab" id="tab-recall" aria-selected="true" aria-controls="panel-recall" data-tab="recall">Quick Recall</button>
      <button type="button" class="tab-btn" role="tab" id="tab-ingest" aria-selected="false" aria-controls="panel-ingest" data-tab="ingest">Ingest Fact</button>
      <button type="button" class="tab-btn" role="tab" id="tab-timetravel" aria-selected="false" aria-controls="panel-timetravel" data-tab="timetravel">Time-Travel τ</button>
      <button type="button" class="tab-btn" role="tab" id="tab-rollback" aria-selected="false" aria-controls="panel-rollback" data-tab="rollback">Dry-Run Rollback</button>
      <button type="button" class="tab-btn" role="tab" id="tab-sync" aria-selected="false" aria-controls="panel-sync" data-tab="sync">Sync AGENTS.md</button>
    </div>

    <!-- Tab 1: Quick Recall -->
    <div class="tab-panel" id="panel-recall" role="tabpanel" aria-labelledby="tab-recall">
      <form id="form-recall" class="form-grid" novalidate>
        <div class="field field-full">
          <label for="rc-query">Query</label>
          <input class="input" id="rc-query" placeholder="What database and auth strategy does this repo use?" required>
        </div>
        <div class="field">
          <label for="rc-scope">Scope</label>
          <input class="input" id="rc-scope" value="global">
        </div>
        <div class="field">
          <label for="rc-budget">Budget (tokens, optional)</label>
          <input class="input" id="rc-budget" type="number" min="0" placeholder="640">
        </div>
        <div class="field-full form-actions">
          <select class="select select-inline" id="rc-fmt" aria-label="Format">
            <option value="markdown">markdown</option>
            <option value="xml">xml</option>
          </select>
          <label class="check-row"><input type="checkbox" id="rc-force"> force_retrieve</label>
          <button type="submit" class="btn btn-accent btn-sm">Run Recall</button>
        </div>
      </form>
      <div class="out-shell hidden" id="wrap-recall">
        <div class="out-bar"><span>recall.output</span><button type="button" class="btn btn-sm" data-copy-out="out-recall">Copy</button></div>
        <pre class="tool-result" id="out-recall"></pre>
      </div>
    </div>

    <!-- Tab 2: Ingest Fact -->
    <div class="tab-panel hidden" id="panel-ingest" role="tabpanel" aria-labelledby="tab-ingest">
      <form id="form-ingest" class="form-grid" novalidate>
        <div class="field field-full">
          <label for="ig-text">Fact / Decision / Preference</label>
          <textarea class="textarea" id="ig-text" placeholder="We use ruff instead of flake8 in CI." required></textarea>
        </div>
        <div class="field">
          <label for="ig-scope">Scope</label>
          <input class="input" id="ig-scope" value="global">
        </div>
        <div class="field">
          <label for="ig-agent">Agent ID</label>
          <input class="input" id="ig-agent" value="web-ui">
        </div>
        <div class="field">
          <label for="ig-tier">Source Tier</label>
          <select class="select" id="ig-tier">
            <option value="explicit">explicit</option>
            <option value="confirmed">confirmed</option>
            <option value="inferred">inferred</option>
            <option value="untrusted">untrusted</option>
          </select>
        </div>
        <div class="field">
          <label for="ig-turn">Turn ID (optional)</label>
          <input class="input" id="ig-turn" placeholder="ui-turn-1">
        </div>
        <div class="field-full form-actions">
          <button type="submit" class="btn btn-accent btn-sm">Ingest</button>
        </div>
      </form>
      <div class="out-shell hidden" id="wrap-ingest">
        <div class="out-bar"><span>ingest.output</span><button type="button" class="btn btn-sm" data-copy-out="out-ingest">Copy</button></div>
        <pre class="tool-result" id="out-ingest"></pre>
      </div>
    </div>

    <!-- Tab 3: Time-Travel -->
    <div class="tab-panel hidden" id="panel-timetravel" role="tabpanel" aria-labelledby="tab-timetravel">
      <form id="form-timetravel" class="form-grid" novalidate>
        <div class="field">
          <label for="tt-tau">Logical Clock τ</label>
          <input class="input" id="tt-tau" type="number" step="any" placeholder="1.0" required>
        </div>
        <div class="field">
          <label for="tt-scope">Scope</label>
          <input class="input" id="tt-scope" value="global">
        </div>
        <div class="field-full form-actions">
          <button type="submit" class="btn btn-accent btn-sm">Inspect Snapshot</button>
        </div>
      </form>
      <div class="out-shell hidden" id="wrap-timetravel">
        <div class="out-bar"><span>timetravel.output</span><button type="button" class="btn btn-sm" data-copy-out="out-timetravel">Copy</button></div>
        <pre class="tool-result" id="out-timetravel"></pre>
      </div>
    </div>

    <!-- Tab 4: Dry-Run Rollback -->
    <div class="tab-panel hidden" id="panel-rollback" role="tabpanel" aria-labelledby="tab-rollback">
      <form id="form-rollback" class="form-grid" novalidate>
        <div class="field">
          <label for="rb-turn">Turn ID</label>
          <input class="input" id="rb-turn" placeholder="t_bad_turn" required>
        </div>
        <div class="field" style="justify-content:flex-end">
          <label class="check-row"><input type="checkbox" id="rb-dry" checked> dry_run (preview only)</label>
        </div>
        <div class="field-full form-actions">
          <button type="submit" class="btn btn-accent btn-sm">Run Rollback</button>
        </div>
      </form>
      <div class="out-shell hidden" id="wrap-rollback">
        <div class="out-bar"><span>rollback.output</span><button type="button" class="btn btn-sm" data-copy-out="out-rollback">Copy</button></div>
        <pre class="tool-result" id="out-rollback"></pre>
      </div>
    </div>

    <!-- Tab 5: Sync AGENTS.md -->
    <div class="tab-panel hidden" id="panel-sync" role="tabpanel" aria-labelledby="tab-sync">
      <form id="form-sync" class="form-grid" novalidate>
        <div class="field">
          <label for="sy-dir">Repository Directory</label>
          <input class="input" id="sy-dir" placeholder="Path to git repository root" required>
        </div>
        <div class="field">
          <label for="sy-scope">Scope (optional)</label>
          <input class="input" id="sy-scope" placeholder="auto-detect">
        </div>
        <div class="field">
          <label for="sy-budget">Token Budget</label>
          <input class="input" id="sy-budget" type="number" min="64" value="480">
        </div>
        <div class="field" style="justify-content:flex-end">
          <label class="check-row"><input type="checkbox" id="sy-dry"> dry_run</label>
        </div>
        <div class="field-full form-actions">
          <button type="submit" class="btn btn-accent btn-sm">Sync Files</button>
        </div>
      </form>
      <div class="out-shell hidden" id="wrap-sync">
        <div class="out-bar"><span>sync.output</span><button type="button" class="btn btn-sm" data-copy-out="out-sync">Copy</button></div>
        <pre class="tool-result" id="out-sync"></pre>
      </div>
    </div>
  </section>

  <footer class="footer">
    <span id="footer-db">db: -</span>
    <span id="footer-updated">last poll: never</span>
  </footer>
</div>

<script>
(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var RING_CIRC = 150.8;
  var CORE_CIRC = 370.71;
  var CORE_X = 340;
  var CORE_Y = 210;

  var ORBIT_SLOTS = [
    { id: "codex", label: "codex", x: 142, y: 118, cx: 224, cy: 112 },
    { id: "claude-code", label: "claude-code", x: 340, y: 74, cx: 368, cy: 138, labelAbove: true },
    { id: "opencode", label: "opencode", x: 538, y: 118, cx: 456, cy: 112 },
    { id: "antigravity", label: "antigravity", x: 576, y: 248, cx: 486, cy: 266 },
    { id: "cursor", label: "cursor", x: 456, y: 348, cx: 424, cy: 298 },
    { id: "claude-desktop", label: "claude-desktop", x: 224, y: 348, cx: 256, cy: 298 },
    { id: "web-ui", label: "web-ui", x: 104, y: 248, cx: 194, cy: 266 }
  ];

  var READ_OPS = { recall: true, handoff_resume: true };
  var WRITE_OPS = { ingest: true, handoff_save: true, feedback: true, replace: true, rollback: true, compact: true, sync: true };

  var state = {
    live: true,
    timer: null,
    inFlight: false,
    pollMs: 2000,
    scope: "global",
    events: [],
    agents: [],
    scopes: [],
    lastPrompt: "",
    needsAuth: false,
    selectedAgent: "",
    nodeRefs: {}
  };

  function byId(id) { return document.getElementById(id); }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgEl(tag, attrs, text) {
    var node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        node.setAttribute(k, String(attrs[k]));
      });
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function getToken() {
    try { return sessionStorage.getItem("chronohmg_token") || ""; } catch (_e) { return ""; }
  }

  function setToken(tok) {
    try {
      if (tok) sessionStorage.setItem("chronohmg_token", tok);
      else sessionStorage.removeItem("chronohmg_token");
    } catch (_e) {}
  }

  function showToast(msg, kind) {
    var box = byId("toast");
    box.className = "toast" + (kind ? " toast-" + kind : "");
    box.textContent = msg;
    box.classList.remove("hidden");
    if (showToast._t) clearTimeout(showToast._t);
    showToast._t = setTimeout(function () { box.classList.add("hidden"); }, 4500);
  }

  function setLiveIndicator(mode, label) {
    byId("live-dot").className = "dot dot-" + mode;
    byId("live-label").textContent = label;
  }

  function showAuthBar(show) {
    state.needsAuth = show;
    var bar = byId("auth-bar");
    if (show) bar.classList.remove("hidden");
    else bar.classList.add("hidden");
  }

  function apiFetch(path, options) {
    var opts = options ? Object.assign({}, options) : {};
    var headers = Object.assign({}, opts.headers || {});
    var tok = getToken();
    if (tok) headers["Authorization"] = "Bearer " + tok;
    if (!headers["X-ChronoHMG-Agent"]) headers["X-ChronoHMG-Agent"] = "web-ui";
    if (opts.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    opts.headers = headers;
    return fetch(path, opts).then(function (resp) {
      return resp.text().then(function (txt) {
        var data = {};
        if (txt) {
          try { data = JSON.parse(txt); }
          catch (_e) { data = { error: txt }; }
        }
        if (resp.status === 401) {
          showAuthBar(true);
          setLiveIndicator("err", "Auth");
        }
        return { ok: resp.ok, status: resp.status, data: data };
      });
    });
  }

  function formatKB(bytes) {
    var n = Number(bytes || 0);
    if (!isFinite(n) || n < 0) return "0.0 KB";
    return (n / 1024).toFixed(1) + " KB";
  }

  function formatAge(tsSeconds) {
    if (!tsSeconds || !isFinite(tsSeconds)) return "standby";
    var diff = Math.max(0, Math.round(Date.now() / 1000 - tsSeconds));
    if (diff < 60) return diff + "s";
    if (diff < 3600) return Math.round(diff / 60) + "m";
    return Math.round(diff / 3600) + "h";
  }

  function formatEventTime(ev) {
    if (ev.iso) {
      var s = String(ev.iso);
      var idx = s.indexOf("T");
      if (idx >= 0) return s.slice(idx + 1, idx + 9);
      return s.slice(0, 8);
    }
    if (ev.ts) {
      return new Date(Number(ev.ts) * 1000).toTimeString().slice(0, 8);
    }
    if (ev.tau !== undefined) return "t=" + Number(ev.tau).toFixed(0);
    return "--:--:--";
  }

  function formatUptime(sec) {
    var s = Math.max(0, Math.round(Number(sec || 0)));
    if (s < 60) return s + "s";
    if (s < 3600) return Math.floor(s / 60) + "m " + (s % 60) + "s";
    return Math.floor(s / 3600) + "h " + Math.floor((s % 3600) / 60) + "m";
  }

  function splitList(raw) {
    return String(raw || "")
      .split(/[\\n,]+/)
      .map(function (s) { return s.trim(); })
      .filter(function (s) { return s.length > 0; });
  }

  function shortEmbed(raw) {
    var s = String(raw || "hash");
    return s.length <= 20 ? s : s.slice(0, 18) + "...";
  }

  function applyTheme(theme) {
    var t = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", t);
    var btn = byId("btn-theme");
    btn.textContent = t === "dark" ? "Light" : "Dark";
    btn.setAttribute("aria-pressed", t === "light" ? "true" : "false");
    try { localStorage.setItem("chronohmg_theme", t); } catch (_e) {}
  }

  /* Agent Selection Sync (Constellation <-> Timeline Filter) */
  function setAgentFilter(agentId) {
    var next = agentId || "";
    state.selectedAgent = next;
    var sel = byId("feed-agent-filter");
    if (next) {
      var exists = false;
      Array.prototype.forEach.call(sel.options, function (opt) {
        if (opt.value === next) exists = true;
      });
      if (!exists) {
        var o = document.createElement("option");
        o.value = next;
        o.textContent = next;
        sel.appendChild(o);
      }
    }
    sel.value = next;
    var chip = byId("btn-clear-agent");
    if (next) {
      chip.textContent = "Filter: " + next + " ×";
      chip.classList.remove("hidden");
    } else {
      chip.classList.add("hidden");
    }
    updateConstellationState();
    renderExtraAgents();
    renderFeed();
  }

  /* Build Static Constellation Geometry Once (updated in place on poll) */
  function initConstellation() {
    var synLayer = byId("c-layer-synapses");
    var pulseLayer = byId("c-layer-pulses");
    var nodeLayer = byId("c-layer-nodes");
    clearNode(synLayer);
    clearNode(pulseLayer);
    clearNode(nodeLayer);
    state.nodeRefs = {};

    ORBIT_SLOTS.forEach(function (slot, idx) {
      var pathId = "syn-" + slot.id;
      var d = "M " + slot.x + " " + slot.y + " Q " + slot.cx + " " + slot.cy + " " + CORE_X + " " + CORE_Y;
      var syn = svgEl("path", { id: pathId, class: "c-synapse", d: d });
      synLayer.appendChild(syn);

      var pulseDot = svgEl("circle", { r: 3.6, class: "c-pulse-dot", fill: "var(--accent)" });
      var anim = svgEl("animateMotion", {
        dur: (2.3 + (idx % 3) * 0.45).toFixed(2) + "s",
        repeatCount: "indefinite",
        keyPoints: "0;1",
        keyTimes: "0;1",
        calcMode: "linear"
      });
      var mpath = svgEl("mpath", { href: "#" + pathId });
      anim.appendChild(mpath);
      pulseDot.appendChild(anim);
      pulseLayer.appendChild(pulseDot);

      var grp = svgEl("g", {
        class: "c-node-group",
        role: "button",
        tabindex: "0",
        "aria-label": "Filter timeline by agent " + slot.label,
        "data-agent": slot.id
      });
      grp.appendChild(svgEl("circle", { class: "c-node-ring-sel", cx: slot.x, cy: slot.y, r: 24 }));
      grp.appendChild(svgEl("circle", { class: "c-node-disk", cx: slot.x, cy: slot.y, r: 17 }));
      grp.appendChild(svgEl("circle", { class: "c-node-dot", cx: slot.x, cy: slot.y, r: 5 }));

      var labelW = Math.max(60, Math.round(slot.label.length * 6.9 + 16));
      var labelY = slot.labelAbove ? (slot.y - 48) : (slot.y + 24);
      var countY = slot.labelAbove ? (labelY - 7) : (labelY + 30);
      grp.appendChild(svgEl("rect", {
        class: "c-node-label-bg",
        x: slot.x - labelW / 2,
        y: labelY,
        width: labelW,
        height: 19,
        rx: 9.5
      }));
      grp.appendChild(svgEl("text", {
        class: "c-node-label",
        x: slot.x,
        y: labelY + 13,
        "text-anchor": "middle"
      }, slot.label));
      var cnt = svgEl("text", {
        class: "c-node-count",
        x: slot.x,
        y: countY,
        "text-anchor": "middle"
      }, "standby");
      grp.appendChild(cnt);

      function toggleAgent() {
        setAgentFilter(state.selectedAgent === slot.id ? "" : slot.id);
      }
      grp.addEventListener("click", toggleAgent);
      grp.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          toggleAgent();
        }
      });

      nodeLayer.appendChild(grp);
      state.nodeRefs[slot.id] = {
        group: grp,
        synapse: syn,
        pulse: pulseDot,
        anim: anim,
        count: cnt,
        dir: ""
      };
    });
  }

  function agentByIdMap() {
    var map = {};
    (state.agents || []).forEach(function (a) {
      if (a && a.agent_id) map[String(a.agent_id)] = a;
    });
    return map;
  }

  function updateConstellationState() {
    var map = agentByIdMap();
    var nowSec = Date.now() / 1000;

    ORBIT_SLOTS.forEach(function (slot) {
      var ref = state.nodeRefs[slot.id];
      if (!ref) return;
      var info = map[slot.id] || null;
      var isLive = Boolean(info && info.last_seen_ts && nowSec - Number(info.last_seen_ts) < 60);
      var isSelected = state.selectedAgent === slot.id;
      var op = info ? String(info.last_op || "").toLowerCase() : "";
      var isRead = Boolean(READ_OPS[op]);
      var isWrite = Boolean(WRITE_OPS[op]) || (!isRead && op !== "");

      var gCls = "c-node-group";
      if (isLive) gCls += " is-live";
      else if (info) gCls += " is-idle";
      if (isSelected) gCls += " is-selected";
      ref.group.setAttribute("class", gCls);

      var sCls = "c-synapse";
      if (isLive) sCls += isRead ? " syn-live-read" : " syn-live-write";
      else if (info) sCls += " syn-idle";
      if (isSelected) sCls += " syn-selected";
      ref.synapse.setAttribute("class", sCls);

      if (isLive) {
        var desiredDir = isRead ? "read" : (isWrite ? "write" : "write");
        ref.pulse.setAttribute("fill", desiredDir === "read" ? "var(--ok)" : "var(--accent)");
        ref.pulse.setAttribute("class", "c-pulse-dot active");
        if (ref.dir !== desiredDir) {
          ref.anim.setAttribute("keyPoints", desiredDir === "read" ? "1;0" : "0;1");
          ref.dir = desiredDir;
        }
      } else {
        ref.pulse.setAttribute("class", "c-pulse-dot");
      }

      if (info) {
        var totalOps = Number(info.ingest_count || 0) + Number(info.recall_count || 0) +
          Number(info.handoff_saves || 0) + Number(info.handoff_resumes || 0);
        ref.count.textContent = (isLive ? "live · " : formatAge(Number(info.last_seen_ts)) + " · ") + totalOps + " ops";
      } else {
        ref.count.textContent = "standby";
      }
    });
  }

  function renderExtraAgents() {
    var box = byId("extra-agents");
    clearNode(box);
    var canonical = {};
    ORBIT_SLOTS.forEach(function (s) { canonical[s.id] = true; });
    var nowSec = Date.now() / 1000;
    var extras = (state.agents || []).filter(function (a) {
      return a && a.agent_id && !canonical[String(a.agent_id)];
    });
    if (!extras.length) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");
    extras.forEach(function (a) {
      var id = String(a.agent_id);
      var isLive = a.last_seen_ts && nowSec - Number(a.last_seen_ts) < 60;
      var btn = el("button", "agent-pill" + (state.selectedAgent === id ? " is-selected" : ""));
      btn.type = "button";
      btn.appendChild(el("span", "dot " + (isLive ? "dot-live" : "dot-paused")));
      btn.appendChild(el("span", "", id));
      var ops = Number(a.ingest_count || 0) + Number(a.recall_count || 0) +
        Number(a.handoff_saves || 0) + Number(a.handoff_resumes || 0);
      btn.appendChild(el("span", "agent-pill-meta", (a.last_op || "idle") + " · " + ops + " ops"));
      btn.addEventListener("click", function () {
        setAgentFilter(state.selectedAgent === id ? "" : id);
      });
      box.appendChild(btn);
    });
  }

  /* Renderers (strictly createElement / createElementNS + textContent) */
  function renderStats(stats, footprintFallback) {
    if (!stats || typeof stats !== "object") return;
    var l0 = stats.l0_by_state || {};
    var hot = Number(stats.hot_l0_total || stats.hot_total || 0);
    var cold = Number(stats.cold_archived || 0);
    var tierSum = Math.max(1, hot + cold);
    var cne = Math.max(0, Math.min(1, Number(stats.cne_bypass_rate || 0)));
    var fill = Math.max(0, Math.min(1, Number(stats.avg_budget_fill || 0)));
    var daemon = stats.daemon || {};
    var fp = stats.footprint || footprintFallback || {};
    var dbBytes = Number(fp.db_bytes || 0);
    var walBytes = Number(fp.wal_bytes || 0);
    var coldBytes = Number(fp.cold_bytes || 0);
    var ckptBytes = Number(fp.checkpoint_bytes || 0);

    byId("kpi-hot").textContent = String(hot);
    byId("kpi-cold").textContent = String(cold);
    byId("kpi-hot-sub").textContent =
      "act " + (l0.active || 0) + " · val " + (l0.validated || 0) + " · stale " + (l0.stale || 0);
    byId("kpi-cold-sub").textContent =
      "hubs " + (stats.hubs_l1_l2 || 0) + " · edges " + (stats.edges || 0);
    byId("tier-bar-hot").style.width = ((hot / tierSum) * 100).toFixed(1) + "%";
    byId("tier-bar-cold").style.width = ((cold / tierSum) * 100).toFixed(1) + "%";

    byId("kpi-footprint").textContent = formatKB(dbBytes + walBytes);
    byId("kpi-footprint-sub").textContent =
      "cold " + formatKB(coldBytes) + " · ckpt " + formatKB(ckptBytes);

    byId("kpi-cne").textContent = (cne * 100).toFixed(1) + "%";
    byId("ring-cne").setAttribute("stroke-dashoffset", (RING_CIRC * (1 - cne)).toFixed(2));

    byId("kpi-fill").textContent = (fill * 100).toFixed(1) + "%";
    byId("kpi-fill-sub").textContent = "default B = " + (daemon.token_budget_default || 640);
    byId("ring-fill").setAttribute("stroke-dashoffset", (RING_CIRC * (1 - fill)).toFixed(2));

    byId("kpi-embed").textContent = shortEmbed(stats.embed_model_id || "hash");
    byId("kpi-embed-sub").textContent =
      "tau " + Number(stats.logical_clock || 0).toFixed(1) + " · up " + formatUptime(daemon.uptime_sec);

    /* Sync constellation core readout */
    byId("c-core-hot").textContent = hot + " hot · " + cold + " cold";
    byId("c-core-bypass").textContent = "CNE " + (cne * 100).toFixed(1) + "%";
    byId("c-core-arc").setAttribute("stroke-dashoffset", (CORE_CIRC * (1 - cne)).toFixed(2));

    if (daemon.version) byId("ver-pill").textContent = "v" + daemon.version;
    byId("footer-db").textContent = "db: " + (daemon.db_path || "-");
  }

  function renderAgentsSummary() {
    var list = Array.isArray(state.agents) ? state.agents : [];
    var nowSec = Date.now() / 1000;
    var activeCount = 0;
    list.forEach(function (a) {
      if (a.last_seen_ts && nowSec - Number(a.last_seen_ts) < 60) activeCount += 1;
    });
    byId("agents-count").textContent = activeCount + " live / " + list.length + " seen";
    updateConstellationState();
    renderExtraAgents();
  }

  function syncSelectOptions(selectEl, values, defaultLabel, keepValue) {
    var prev = keepValue !== undefined ? keepValue : selectEl.value;
    clearNode(selectEl);
    if (defaultLabel !== null) {
      var optAll = document.createElement("option");
      optAll.value = "";
      optAll.textContent = defaultLabel;
      selectEl.appendChild(optAll);
    }
    var seen = {};
    values.forEach(function (v) {
      if (!v || seen[v]) return;
      seen[v] = true;
      var opt = document.createElement("option");
      opt.value = v;
      opt.textContent = v;
      selectEl.appendChild(opt);
    });
    if (prev && !seen[prev]) {
      var custom = document.createElement("option");
      custom.value = prev;
      custom.textContent = prev;
      selectEl.appendChild(custom);
    }
    selectEl.value = prev;
  }

  function renderScopeControls(scopesObj) {
    var names = ["global"];
    if (scopesObj && typeof scopesObj === "object") {
      if (Array.isArray(scopesObj)) {
        scopesObj.forEach(function (s) { names.push(String(s)); });
      } else {
        Object.keys(scopesObj).sort().forEach(function (s) { names.push(s); });
      }
    }
    state.scopes = names;
    syncSelectOptions(byId("handoff-scope-select"), names, null, state.scope);
    syncSelectOptions(byId("feed-scope-filter"), names, "All scopes");
  }

  function renderAgentFilter(agents) {
    var names = [];
    (Array.isArray(agents) ? agents : []).forEach(function (a) {
      if (a && a.agent_id) names.push(String(a.agent_id));
    });
    syncSelectOptions(byId("feed-agent-filter"), names, "All agents", state.selectedAgent);
  }

  function renderHandoff(packet) {
    var body = byId("handoff-body");
    var promptEl = byId("handoff-prompt");
    var tokEl = byId("handoff-tok-count");
    var prevEl = byId("relay-prev");
    var nextEl = byId("relay-next");
    clearNode(body);

    var ckpt = packet && packet.checkpoint ? packet.checkpoint : null;
    if (!ckpt && packet && packet.task) ckpt = packet;
    var promptText = packet && typeof packet.prompt === "string" ? packet.prompt : "";
    var tokUsed = packet && packet.tokens_used !== undefined ? Number(packet.tokens_used) : 0;

    state.lastPrompt = promptText;
    promptEl.textContent = promptText || "No handoff prompt available yet for scope '" + state.scope + "'.";
    tokEl.textContent = String(tokUsed);

    if (!ckpt) {
      prevEl.textContent = "standby";
      prevEl.className = "relay-node";
      nextEl.textContent = (packet && packet.next_agent) ? String(packet.next_agent) : "next agent";
      body.appendChild(
        el(
          "div",
          "empty-state",
          "No handoff checkpoint saved for scope '" + state.scope + "' yet. Save one below or call memory_handoff_save."
        )
      );
      return;
    }

    prevEl.textContent = ckpt.agent_id || "previous";
    prevEl.className = "relay-node relay-node-active";
    nextEl.textContent = (packet && packet.next_agent) ? String(packet.next_agent) : "next agent";

    var meta = el("div", "handoff-meta");
    meta.appendChild(el("span", "badge badge-accent", ckpt.agent_id || "unknown"));
    meta.appendChild(el("span", "badge", ckpt.scope || state.scope));
    if (ckpt.updated_iso) meta.appendChild(el("span", "badge", ckpt.updated_iso));
    if (ckpt.logical_clock !== undefined) {
      meta.appendChild(el("span", "badge", "tau " + Number(ckpt.logical_clock).toFixed(1)));
    }
    body.appendChild(meta);

    var h = el("div", "handoff-headline");
    h.appendChild(el("span", "handoff-kicker", "Current baton"));
    h.appendChild(el("span", "handoff-task", ckpt.task || "Untitled checkpoint"));
    body.appendChild(h);

    if (ckpt.summary) body.appendChild(el("p", "handoff-summary", ckpt.summary));

    if (Array.isArray(ckpt.files_touched) && ckpt.files_touched.length) {
      var fr = el("div", "detail-row");
      fr.appendChild(el("div", "detail-label", "Files Touched"));
      var chips = el("div", "chip-list");
      ckpt.files_touched.forEach(function (f) { chips.appendChild(el("span", "badge", f)); });
      fr.appendChild(chips);
      body.appendChild(fr);
    }

    if (Array.isArray(ckpt.next_steps) && ckpt.next_steps.length) {
      var nr = el("div", "detail-row");
      nr.appendChild(el("div", "detail-label", "Next Steps"));
      var ol = el("ol", "step-list");
      ckpt.next_steps.forEach(function (s) { ol.appendChild(el("li", "", s)); });
      nr.appendChild(ol);
      body.appendChild(nr);
    }

    if (Array.isArray(ckpt.blockers) && ckpt.blockers.length) {
      var br = el("div", "detail-row");
      br.appendChild(el("div", "detail-label", "Blockers"));
      var bchips = el("div", "chip-list");
      ckpt.blockers.forEach(function (b) { bchips.appendChild(el("span", "badge badge-warn", b)); });
      br.appendChild(bchips);
      body.appendChild(br);
    }
  }

  function eventStyle(ev) {
    var op = String(ev.op || ev.kind || "event").toLowerCase();
    var summary = String(ev.summary || "").toLowerCase();
    if (ev.ok === false || summary.indexOf("secret_blocked") >= 0) {
      return { dot: "tl-dot tl-dot-err", op: "tl-op tl-op-err" };
    }
    if (op.indexOf("handoff") >= 0) {
      return { dot: "tl-dot tl-dot-handoff", op: "tl-op" };
    }
    if (ev.bypassed || op === "recall") {
      return { dot: "tl-dot tl-dot-recall", op: "tl-op tl-op-recall" };
    }
    return { dot: "tl-dot tl-dot-ingest", op: "tl-op tl-op-ingest" };
  }

  function renderFeed() {
    var rowsEl = byId("feed-rows");
    clearNode(rowsEl);
    var agentF = state.selectedAgent || byId("feed-agent-filter").value;
    var scopeF = byId("feed-scope-filter").value;

    var filtered = state.events.filter(function (ev) {
      var ag = String(ev.agent_id || "kernel");
      var sc = String(ev.scope || "global");
      if (agentF && ag !== agentF) return false;
      if (scopeF && sc !== scopeF) return false;
      return true;
    });

    byId("feed-count").textContent = String(filtered.length);
    if (!filtered.length) {
      rowsEl.appendChild(el("div", "empty-state", "No matching signal events."));
      return;
    }

    filtered.slice().reverse().forEach(function (ev) {
      var st = eventStyle(ev);
      var item = el("div", "tl-item");
      item.appendChild(el("span", st.dot));

      var top = el("div", "tl-top");
      var left = el("div", "tl-left");
      left.appendChild(el("span", "tl-time", formatEventTime(ev)));
      left.appendChild(el("span", "badge", ev.agent_id || "kernel"));
      left.appendChild(el("span", st.op, String(ev.op || ev.kind || "event")));
      left.appendChild(el("span", "badge", ev.scope || "global"));
      top.appendChild(left);

      var metrics = el("div", "tl-metrics");
      var tokTxt = ev.bypassed ? "0* tok" : (ev.tokens_used !== undefined ? String(ev.tokens_used) + " tok" : "- tok");
      metrics.appendChild(el("span", ev.bypassed ? "tl-bypass" : "", tokTxt));
      var msTxt = ev.latency_ms !== undefined ? Number(ev.latency_ms).toFixed(1) + " ms" : "- ms";
      metrics.appendChild(el("span", "", msTxt));
      top.appendChild(metrics);

      item.appendChild(top);
      item.appendChild(el("div", "tl-summary", ev.summary || ""));
      rowsEl.appendChild(item);
    });
  }

  function pollAll() {
    if (state.inFlight) return Promise.resolve();
    state.inFlight = true;
    var scopeQ = encodeURIComponent(state.scope || "global");
    return Promise.all([
      apiFetch("/v1/stats"),
      apiFetch("/v1/agents"),
      apiFetch("/v1/events?limit=40"),
      apiFetch("/v1/scopes"),
      apiFetch("/v1/handoff?scope=" + scopeQ + "&budget=480&track=0")
    ]).then(function (results) {
      var rStats = results[0];
      var rAgents = results[1];
      var rEvents = results[2];
      var rScopes = results[3];
      var rHandoff = results[4];

      if (results.some(function (r) { return r.status === 401; })) return;

      if (rStats.ok || rAgents.ok) {
        showAuthBar(false);
        setLiveIndicator(state.live ? "live" : "paused", state.live ? "Live" : "Paused");
      }

      var fp = rAgents.ok ? (rAgents.data.footprint || null) : null;
      if (rStats.ok) renderStats(rStats.data, fp);
      if (rAgents.ok) {
        state.agents = rAgents.data.agents || [];
        renderAgentFilter(state.agents);
        renderAgentsSummary();
      }
      if (rScopes.ok) renderScopeControls(rScopes.data.scopes || {});
      if (rEvents.ok) {
        state.events = Array.isArray(rEvents.data.events) ? rEvents.data.events : [];
        renderFeed();
      }
      if (rHandoff.ok) renderHandoff(rHandoff.data);

      byId("footer-updated").textContent = "last poll: " + new Date().toTimeString().slice(0, 8);
    }).catch(function (err) {
      setLiveIndicator("err", "Offline");
      showToast("Daemon unreachable: " + (err && err.message ? err.message : String(err)), "err");
    }).finally(function () {
      state.inFlight = false;
    });
  }

  function startTimer() {
    if (state.timer) clearInterval(state.timer);
    state.timer = setInterval(function () {
      if (state.live && !state.needsAuth) pollAll();
    }, state.pollMs);
  }

  function setToolOutput(name, text, isErr) {
    var wrap = byId("wrap-" + name);
    var box = byId("out-" + name);
    wrap.className = "out-shell" + (isErr ? " out-shell-err" : "");
    box.textContent = text;
    wrap.classList.remove("hidden");
  }

  function copyTextSafe(text, label) {
    if (!text) {
      showToast("Nothing to copy yet.", "warn");
      return;
    }
    var okMsg = (label || "Text") + " copied to clipboard.";
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(text).then(function () {
        showToast(okMsg, "ok");
      }).catch(function () {
        fallbackCopy(text, okMsg);
      });
      return;
    }
    fallbackCopy(text, okMsg);
  }

  function fallbackCopy(text, okMsg) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      var ok = document.execCommand("copy");
      showToast(ok ? okMsg : "Select output box and copy manually.", ok ? "ok" : "warn");
    } catch (_e) {
      showToast("Clipboard unavailable — copy directly from output box.", "warn");
    }
    document.body.removeChild(ta);
  }

  function selectTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach(function (b) {
      var active = b.getAttribute("data-tab") === tabName;
      b.setAttribute("aria-selected", active ? "true" : "false");
      var panel = byId("panel-" + b.getAttribute("data-tab"));
      if (panel) {
        if (active) panel.classList.remove("hidden");
        else panel.classList.add("hidden");
      }
    });
  }

  /* Event Wiring */
  byId("btn-theme").addEventListener("click", function () {
    var cur = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  byId("btn-live").addEventListener("click", function () {
    state.live = !state.live;
    this.setAttribute("aria-pressed", state.live ? "true" : "false");
    setLiveIndicator(state.live ? "live" : "paused", state.live ? "Live" : "Paused");
    if (state.live) pollAll();
  });

  byId("btn-refresh").addEventListener("click", function () { pollAll(); });

  byId("btn-compact").addEventListener("click", function () {
    var btn = this;
    btn.disabled = true;
    apiFetch("/v1/compact", { method: "POST", body: JSON.stringify({ force: false }) })
      .then(function (r) {
        if (!r.ok) {
          showToast("Compact failed (" + r.status + "): " + (r.data.error || "error"), "err");
          return;
        }
        showToast(
          "Compact done: " + (r.data.evicted || 0) + " evicted · " +
          (r.data.remaining_hot || 0) + " hot total · " + (r.data.cold_total || 0) + " cold",
          "ok"
        );
        return pollAll();
      })
      .catch(function (e) { showToast("Compact error: " + e.message, "err"); })
      .finally(function () { btn.disabled = false; });
  });

  byId("btn-auth-save").addEventListener("click", function () {
    setToken(byId("auth-input").value.trim());
    byId("auth-input").value = "";
    pollAll();
  });

  byId("btn-auth-clear").addEventListener("click", function () {
    setToken("");
    showAuthBar(true);
  });

  byId("btn-clear-agent").addEventListener("click", function () { setAgentFilter(""); });

  byId("handoff-scope-select").addEventListener("change", function () {
    if (this.value) {
      state.scope = this.value;
      byId("hf-scope").value = this.value;
      byId("handoff-scope-custom").value = "";
      pollAll();
    }
  });

  byId("btn-scope-apply").addEventListener("click", function () {
    var custom = byId("handoff-scope-custom").value.trim();
    var target = custom || byId("handoff-scope-select").value || "global";
    state.scope = target;
    byId("hf-scope").value = target;
    pollAll();
  });

  byId("btn-copy-prompt").addEventListener("click", function () {
    copyTextSafe(state.lastPrompt, "Handoff prompt");
  });

  document.querySelectorAll("[data-copy-out]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var target = byId(btn.getAttribute("data-copy-out"));
      copyTextSafe(target ? target.textContent : "", "Output");
    });
  });

  byId("feed-agent-filter").addEventListener("change", function () { setAgentFilter(this.value); });
  byId("feed-scope-filter").addEventListener("change", renderFeed);

  byId("handoff-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var alertBox = byId("hf-alert");
    alertBox.classList.add("hidden");
    var task = byId("hf-task").value.trim();
    var summary = byId("hf-summary").value.trim();
    if (!task || !summary) {
      alertBox.className = "field-full inline-alert";
      alertBox.textContent = "Both task and summary are required.";
      alertBox.classList.remove("hidden");
      return;
    }
    var payload = {
      agent_id: byId("hf-agent").value.trim() || "cli",
      scope: byId("hf-scope").value.trim() || state.scope || "global",
      task: task,
      summary: summary,
      next_steps: splitList(byId("hf-next").value),
      files_touched: splitList(byId("hf-files").value),
      blockers: splitList(byId("hf-blockers").value)
    };
    apiFetch("/v1/handoff", { method: "POST", body: JSON.stringify(payload) })
      .then(function (r) {
        if (!r.ok) {
          var msg = r.data && r.data.error ? r.data.error : "HTTP " + r.status;
          if (r.data && Array.isArray(r.data.rules) && r.data.rules.length) {
            msg += " (rules: " + r.data.rules.join(", ") + ")";
          }
          alertBox.className = "field-full inline-alert";
          alertBox.textContent = msg;
          alertBox.classList.remove("hidden");
          return;
        }
        state.scope = payload.scope;
        alertBox.className = "field-full inline-alert inline-ok";
        alertBox.textContent = "Checkpoint saved for scope '" + payload.scope + "'.";
        alertBox.classList.remove("hidden");
        byId("hf-task").value = "";
        byId("hf-summary").value = "";
        byId("hf-next").value = "";
        byId("hf-files").value = "";
        byId("hf-blockers").value = "";
        showToast("Handoff checkpoint saved.", "ok");
        return pollAll();
      })
      .catch(function (e) {
        alertBox.className = "field-full inline-alert";
        alertBox.textContent = "Request failed: " + e.message;
        alertBox.classList.remove("hidden");
      });
  });

  document.querySelectorAll(".tab-btn").forEach(function (btn) {
    btn.addEventListener("click", function () { selectTab(btn.getAttribute("data-tab")); });
  });

  byId("form-recall").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var q = byId("rc-query").value.trim();
    if (!q) return setToolOutput("recall", "Query is required.", true);
    var rawBudget = byId("rc-budget").value.trim();
    var payload = {
      query: q,
      scope: byId("rc-scope").value.trim() || "global",
      fmt: byId("rc-fmt").value,
      force_retrieve: byId("rc-force").checked
    };
    if (rawBudget !== "") payload.budget = Number(rawBudget);
    apiFetch("/v1/recall", { method: "POST", body: JSON.stringify(payload) })
      .then(function (r) {
        if (!r.ok) return setToolOutput("recall", JSON.stringify(r.data, null, 2), true);
        var hdr =
          "bypassed=" + Boolean(r.data.bypassed) +
          " | tokens=" + (r.data.tokens_used || 0) + "/" + (r.data.budget || 0) +
          " | latency=" + Number(r.data.latency_ms || 0).toFixed(2) + "ms" +
          " | reason=" + (r.data.reason || "");
        var body = r.data.context || "(empty context — 0 tokens used)";
        setToolOutput("recall", hdr + "\\n\\n" + body, false);
        pollAll();
      })
      .catch(function (e) { setToolOutput("recall", e.message, true); });
  });

  byId("form-ingest").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var text = byId("ig-text").value.trim();
    if (!text) return setToolOutput("ingest", "Text is required.", true);
    var payload = {
      text: text,
      scope: byId("ig-scope").value.trim() || "global",
      agent_id: byId("ig-agent").value.trim() || "web-ui",
      source_tier: byId("ig-tier").value
    };
    var turn = byId("ig-turn").value.trim();
    if (turn) payload.turn_id = turn;
    apiFetch("/v1/ingest", { method: "POST", body: JSON.stringify(payload) })
      .then(function (r) {
        setToolOutput("ingest", JSON.stringify(r.data, null, 2), !r.ok);
        if (r.ok) {
          byId("ig-text").value = "";
          pollAll();
        }
      })
      .catch(function (e) { setToolOutput("ingest", e.message, true); });
  });

  byId("form-timetravel").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var tau = byId("tt-tau").value.trim();
    if (!tau) return setToolOutput("timetravel", "tau is required.", true);
    var sc = encodeURIComponent(byId("tt-scope").value.trim() || "global");
    apiFetch("/v1/timetravel?tau=" + encodeURIComponent(tau) + "&scope=" + sc)
      .then(function (r) {
        setToolOutput("timetravel", JSON.stringify(r.data, null, 2), !r.ok);
      })
      .catch(function (e) { setToolOutput("timetravel", e.message, true); });
  });

  byId("form-rollback").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var turn = byId("rb-turn").value.trim();
    if (!turn) return setToolOutput("rollback", "turn_id is required.", true);
    var payload = { turn_id: turn, dry_run: byId("rb-dry").checked };
    apiFetch("/v1/rollback", { method: "POST", body: JSON.stringify(payload) })
      .then(function (r) {
        setToolOutput("rollback", JSON.stringify(r.data, null, 2), !r.ok);
        if (r.ok && !payload.dry_run) pollAll();
      })
      .catch(function (e) { setToolOutput("rollback", e.message, true); });
  });

  byId("form-sync").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var repoDir = byId("sy-dir").value.trim();
    if (!repoDir) return setToolOutput("sync", "repo_dir is required.", true);
    var payload = {
      repo_dir: repoDir,
      budget: Number(byId("sy-budget").value || 480),
      dry_run: byId("sy-dry").checked
    };
    var sc = byId("sy-scope").value.trim();
    if (sc) payload.scope = sc;
    apiFetch("/v1/sync", { method: "POST", body: JSON.stringify(payload) })
      .then(function (r) {
        setToolOutput("sync", JSON.stringify(r.data, null, 2), !r.ok);
      })
      .catch(function (e) { setToolOutput("sync", e.message, true); });
  });

  /* Boot */
  initConstellation();
  applyTheme(document.documentElement.getAttribute("data-theme") || "dark");
  pollAll();
  startTimer();
})();
</script>
</body>
</html>
"""


def render_brain_ui(*, version: str = "0.4.0") -> str:
    """Return the self-contained Neural Mission Control HTML5 document for ``/ui``."""
    safe_ver = html.escape(str(version), quote=True)
    return _HTML_TEMPLATE.replace("__VERSION__", safe_ver).replace("__FAVICON__", _FAVICON_DATA_URI)
