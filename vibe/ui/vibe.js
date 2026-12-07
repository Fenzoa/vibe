"use strict";
/* Vibe dashboard. Python pushes state to window.vibeStateUpdate(); everything
   else is pulled from window.pywebview.api when a part of the screen needs it. */

// ── moods ─────────────────────────────────────────────────────────────────────
const MOODS = {
  Focus:  { c: "#5f8bff", p: "#d9e3ff", ink: "#141a33", sub: "#3c4a80", kana: "フォーカス", wave: "alpha",
            note: "Born 09:00 sharp. Reads the docs first.",
            wp: "rainylibrary.jpg", wpName: "Rainy Library", theme: "Dark · Purple", k: 4200 },
  Chill:  { c: "#33c29a", p: "#d3f3e8", ink: "#0b3326", sub: "#1f6b52", kana: "チル", wave: "theta",
            note: "Melts on warm afternoons. Owns no alarm clock.",
            wp: "oceanhorizon.jpg", wpName: "Ocean Horizon", theme: "Dark · Blue", k: 5000 },
  Happy:  { c: "#ff7eb6", p: "#ffdcea", ink: "#3a0f22", sub: "#8a2d58", kana: "ハッピー", wave: "beta",
            note: "Birthday every Friday. Hums off-key.",
            wp: "goldenhour.jpg", wpName: "Golden Hour", theme: "Light · Sand", k: 5800 },
  Stress: { c: "#ff6a3d", p: "#ffdccf", ink: "#3a1000", sub: "#8a3416", kana: "ストレス", wave: "theta",
            note: "Always boiling. Calms down to theta waves.",
            wp: "amberember.jpg", wpName: "Amber Ember", theme: "Dark · Red", k: 3200 },
  Sleep:  { c: "#9a7bff", p: "#e6defd", ink: "#1f1440", sub: "#5040a0", kana: "スリープ", wave: "delta",
            note: "Night shift. Prefers 2700 K and delta.",
            wp: "movinggalaxy.jpg", wpName: "Moving Galaxy", theme: "Dark · Teal", k: 2700 },
};
const ORDER = Object.keys(MOODS);
const WAVES = { delta: 2, theta: 6, alpha: 10, beta: 20 };
const GREEK = { alpha: "α", beta: "β", theta: "θ", delta: "δ" };
const CATCH = new Set(["flagged", "killed"]);
const ACTION = { flagged: "CAUGHT", killed: "CLOSED ON SIGHT", closed: "CLOSED", unlocked: "UNLOCKED" };
const MODES = [
  ["gentle", "GENTLE", "10 s pause, then your choice"],
  ["firm", "FIRM", "30 s pause before you can unlock"],
  ["oath", "OATH", "Type the passage word for word"],
];

// ── tiny helpers ──────────────────────────────────────────────────────────────
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pad = (n) => String(Math.floor(n)).padStart(2, "0");
const pad3 = (n) => String(Math.round(n)).padStart(3, "0");
const hhmm = (ts) => { const d = new Date(ts * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const clock = (s) => `${pad(s / 3600)}:${pad((s / 60) % 60)}:${pad(s % 60)}`;
const mmss = (s) => `${Math.floor(s / 60)}:${pad(s % 60)}`;
const NS = "http://www.w3.org/2000/svg";
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

function mascot(mood, size, live, extra = "") {
  const style = live ? `--mf:${MOODS[mood].c};--me:${MOODS[mood].ink};--mg:#fff` : "--mf:url(#dot);--me:#fff;--mg:#000";
  return `<svg width="${size}" height="${size}" viewBox="0 0 130 130" class="mz mz-${mood}${live ? " live" : ""}" style="${style}" ${extra} aria-hidden="true"><use href="#m-${mood}"/></svg>`;
}
function setToggle(el, on) { if (el) el.setAttribute("aria-pressed", on ? "true" : "false"); }
function pressed(el) { return el.getAttribute("aria-pressed") === "true"; }

let toastTimer = 0;
function toast(msg, err = false) {
  const t = $("toast");
  t.textContent = msg; t.classList.toggle("err", err); t.classList.add("on");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("on"), 3200);
}

async function api(name, ...args) {
  const fn = window.pywebview?.api?.[name];
  if (!fn) return null;
  try {
    const r = await fn(...args);
    if (r && r.ok === false && r.error) toast(r.error, true);
    return r;
  } catch (e) {
    toast(`${name} failed: ${e}`, true);
    return null;
  }
}

// ── state ─────────────────────────────────────────────────────────────────────
let S = null;                // latest state from Python
let mood = "Focus";
let timeline = null;         // get_timeline()
let history = null;          // get_history()
let shelf = null;            // get_bookshelf()
let playlists = null;        // spotify_playlists()
let devices = null;          // spotify_devices()
let backend = null;
let elapsed = 0;
const store = {  // WebKit can refuse storage for file:// pages
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* remembered for this run only */ } },
};
let seenCatch = Number(store.get("vibe.seenCatch") || 0);
const last = {};             // per-section change keys

function changed(key, value) {
  const v = JSON.stringify(value);
  if (last[key] === v) return false;
  last[key] = v; return true;
}

window.vibeStateUpdate = (s) => { if (s) applyState(s); };
window.addEventListener("pywebviewready", async () => {
  const s = await api("get_state");
  if (s) applyState(s);
  refreshData();
  setInterval(refreshData, 20000);
});

async function refreshData() {
  const [tl, hi] = await Promise.all([api("get_timeline"), api("get_history")]);
  if (tl?.ok) timeline = tl;
  if (hi?.ok) history = hi;
  drawAllTimelines(); renderCatalogue(); renderGuardToday(); renderWeek(); renderWatch(); renderLogDays();
}

function applyState(s) {
  const firstRun = S === null;
  const prevMood = S?.currentVibe, prevCount = S?.interceptCount;
  S = s; mood = MOODS[s.currentVibe] ? s.currentVibe : "Focus";
  elapsed = s.elapsedS ?? elapsed;
  if (firstRun) $("veil").classList.add("off");
  if (prevMood !== s.currentVibe) setMoodColours();
  if (!firstRun && (prevMood !== s.currentVibe || prevCount !== s.interceptCount)) setTimeout(refreshData, 400);

  renderTop(); renderMinis(); renderNowPlaying(); renderMixer(); renderSoundTab();
  renderGuardSettings(); renderDesk(); renderSetup();
  if (changed("cat", [mood])) renderCatalogue();
  if (changed("watch", [s.blockedProcesses, s.unlockedUntil])) renderWatch();
  if (changed("books", [s.selectedBooks])) renderShelf();
  if (changed("tlmood", [mood, s.binauralWave])) drawAllTimelines();
}

function setMoodColours() {
  const m = MOODS[mood], r = document.documentElement.style;
  r.setProperty("--mood", m.c); r.setProperty("--mood-p", m.p);
  r.setProperty("--mood-ink", m.ink); r.setProperty("--mood-sub", m.sub);
}

// live clock between pushes; a short flash at each new minute
setInterval(() => {
  if (!S) return;
  elapsed += 1;
  const t = clock(elapsed);
  document.querySelectorAll(".timer, .mini-t").forEach((e) => { e.textContent = t; });
  if (elapsed % 60 === 0) { document.body.classList.add("tick"); setTimeout(() => document.body.classList.remove("tick"), 300); }
  tickProgress();
}, 1000);

// ── tabs ──────────────────────────────────────────────────────────────────────
let currentTab = "session";
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
document.querySelector(".tabs").addEventListener("keydown", (e) => {
  if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
  const tabs = [...document.querySelectorAll(".tabs button")];
  const i = tabs.findIndex((t) => t.dataset.tab === currentTab);
  const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
  showTab(next.dataset.tab); next.focus();
});
function showTab(name) {
  currentTab = name;
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name ? "true" : "false"));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.id === `t-${name}`));
  if (name === "guard") markCatchesSeen();
  if (name === "sound" || name === "setup") loadSpotifyLists();
  if (name === "guard" && !shelf) loadShelf();
  if (name === "desk" || name === "setup") loadChanges();
  if (name === "log") refreshLog();
  requestAnimationFrame(() => { drawAllTimelines(); renderWeek(); renderLogDays(); });
}
setInterval(() => { if (currentTab === "log") refreshLog(); }, 5000);
new ResizeObserver(() => drawAllTimelines()).observe(document.body);

// ── timeline ──────────────────────────────────────────────────────────────────
function catches() { return (timeline?.events || []).filter((e) => CATCH.has(e.action)); }
function newestUnseen() { const c = catches(); const n = c[c.length - 1]; return n && n.ts > seenCatch ? n : null; }
function markCatchesSeen() {
  const c = catches(); if (!c.length) return;
  seenCatch = c[c.length - 1].ts; store.set("vibe.seenCatch", String(seenCatch));
  drawAllTimelines(); renderGuardToday();
}

function el(tag, attrs, parent) {
  const n = document.createElementNS(NS, tag);
  for (const k in attrs) n.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(n);
  return n;
}
function sinePath(x0, x1, mid, amp, period) {
  let d = ""; const end = x1 + period;
  for (let x = x0; x <= end; x += 3) d += `${d ? "L" : "M"}${x.toFixed(1)} ${(mid + amp * Math.sin(((x - x0) / period) * Math.PI * 2)).toFixed(1)}`;
  return d;
}

function drawTimeline(svg, opt) {
  const W = svg.clientWidth, H = svg.clientHeight;
  if (!W || !H || !S) return null;
  svg.innerHTML = "";
  if (!opt.mini) riderWave = null;
  const now = Date.now() / 1000;
  const start = timeline?.start ?? S.sessionStart ?? now;
  const span = Math.min(210 * 60, Math.max(60 * 60, (now - start) / 0.82));
  const t1 = now + span * 0.18, t0 = t1 - span;
  const x0 = opt.left, x1 = W - opt.right;
  const X = (t) => x0 + ((t - t0) / (t1 - t0)) * (x1 - x0);
  const pxm = (x1 - x0) / (span / 60);
  const top = opt.top, bot = H - opt.bottom;
  const mins = timeline?.minutes || [];

  // one bar per minute: width is how much of that minute you were at the keyboard
  for (const m of mins) {
    if (m.t + 60 < t0) continue;
    const x = X(m.t);
    if (m.active === -1) { el("rect", { x, y: top, width: 1, height: bot - top, fill: "#fff" }, svg); }
    else if (m.active >= 6) {
      const w = Math.max(1, Math.round(pxm * 0.9 * (m.active / 60)));
      el("rect", { x, y: top, width: w, height: bot - top, fill: "#fff" }, svg);
    }
    el("rect", { x, y: bot + 6, width: Math.max(1, pxm), height: 3, fill: MOODS[m.vibe]?.c || "#666" }, svg);
  }
  // the minute in progress still belongs to the current mood
  const lastT = mins.length ? mins[mins.length - 1].t + 60 : Math.max(start, t0);
  if (X(now) > X(lastT)) el("rect", { x: X(lastT), y: bot + 6, width: X(now) - X(lastT), height: 3, fill: MOODS[mood].c }, svg);
  // the future: faint ticks
  for (let x = X(now) + 6; x < x1; x += opt.mini ? 8 : 10) el("rect", { x, y: (top + bot) / 2 - 6, width: 1, height: 12, fill: "#333" }, svg);

  // the beat, at its own rhythm, scrolling into the part of the session still ahead
  const hz = WAVES[S.binauralWave] || 10;
  const period = Math.max(24, Math.min(260, 600 / hz));
  const fx0 = X(now) + 3, fx1 = opt.mini ? Math.min(x1, fx0 + 130) : x1;
  if (fx1 > fx0 + 20 && !S.muted) {
    const clipId = `clip-${svg.id}`;
    const defs = el("defs", {}, svg);
    el("rect", { x: fx0, y: 0, width: fx1 - fx0, height: H }, el("clipPath", { id: clipId }, defs));
    const g = el("g", { "clip-path": `url(#${clipId})` }, svg);
    const run = el("g", { "data-period": period }, g);
    const mid = (top + bot) / 2, amp = Math.min(34, (bot - top) * 0.32);
    if (!opt.mini) riderWave = { period, amp };
    el("path", { d: sinePath(fx0, fx1, mid, amp, period), stroke: MOODS[mood].c, "stroke-width": opt.mini ? 1.5 : 2, fill: "none" }, run);
  }

  // Guardian catches; the newest stays yellow and blinks until you have seen it
  const unseen = newestUnseen();
  const rows = [-1e9, -1e9];
  for (const e of catches()) {
    if (e.ts < t0) continue;
    const x = X(e.ts), hot = unseen && e.ts === unseen.ts, fill = hot ? "#ffd23f" : "#fff";
    const cls = hot && !reduced ? "blinker" : "";
    el("rect", { x: x - 4, y: top - 4, width: 8, height: bot - top + 8, fill: "#000" }, svg);
    el("rect", { x: x - 1.5, y: top - (opt.mini ? 2 : 14), width: 3, height: bot - top + (opt.mini ? 4 : 20), fill, class: cls }, svg);
    if (opt.mini) continue;
    const label = `${hhmm(e.ts)} ${e.process.toUpperCase()}`, lw = label.length * 7.2 + 10;
    const row = rows[0] < x - 4 ? 0 : rows[1] < x - 4 ? 1 : -1;
    if (row < 0) continue;
    rows[row] = x + lw;
    const y = 8 + row * 19;
    el("rect", { x: x - 2, y, width: lw, height: 17, fill, class: cls }, svg);
    const tx = el("text", { x: x + 3, y: y + 12.5, fill: "#000", "font-family": "Red Hat Mono", "font-size": 11, "font-weight": 700 }, svg);
    tx.textContent = label;
  }

  // axis
  if (!opt.mini) {
    const step = span <= 100 * 60 ? 15 * 60 : 30 * 60;
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) {
      const x = X(t);
      el("rect", { x, y: bot + 14, width: 1, height: 6, fill: "#6b6b6b" }, svg);
      const tx = el("text", { x: x + 4, y: bot + 30, fill: "#8a8a8a", "font-family": "Red Hat Mono", "font-size": 11 }, svg);
      tx.textContent = hhmm(t);
    }
  }
  // session underline start + now line
  el("rect", { x: X(now), y: top - (opt.mini ? 2 : 14), width: 2, height: bot - top + (opt.mini ? 12 : 23), fill: MOODS[mood].c }, svg);
  return { X, now, top, bot, x0, start };
}

// One clock moves the waves and the mascot riding the big one, so they stay in step.
// The wave scrolls left one wavelength per beat; the point under the mascot then rises
// and falls as amp·sin(2π·phase), and the mascot tilts with the slope there.
const BEAT_MS = 1600;
let riderWave = null;
function beat(t) {
  const ph = (t % BEAT_MS) / BEAT_MS, a = 2 * Math.PI * ph;
  document.querySelectorAll(".tab.on g[data-period]").forEach((g) => g.setAttribute("transform", `translate(${(-ph * g.dataset.period).toFixed(2)} 0)`));
  const r = $("rider");
  if (riderWave) {
    const { amp, period } = riderWave;
    const deg = Math.max(-35, Math.min(35, Math.atan((amp * 2 * Math.PI / period) * Math.cos(a)) * 180 / Math.PI));
    r.style.transform = `translateY(${(amp * Math.sin(a)).toFixed(2)}px) rotate(${deg.toFixed(1)}deg)`;
  } else r.style.transform = "";
  requestAnimationFrame(beat);
}
if (!reduced) requestAnimationFrame(beat);

function drawAllTimelines() {
  if (!S) return;
  const big = $("tl-big");
  if (big.clientWidth) {
    const right = $("field").querySelector(".field-r").offsetWidth + 40;
    const g = drawTimeline(big, { left: 16, right, top: 50, bottom: 44, mini: false });
    if (g) {
      const rider = $("rider"), size = 60;
      rider.innerHTML = `<use href="#m-${mood}"/>`;
      rider.setAttribute("style", `left:${g.X(g.now) - size / 2}px;top:${(g.top + g.bot) / 2 - size / 2}px;--mf:${MOODS[mood].c};--me:${MOODS[mood].ink};--mg:#fff`);
      const scan = $("scan"), sx = Math.max(g.x0, g.X(g.start));
      scan.style.cssText = `left:${sx}px;top:${g.top}px;height:${g.bot - g.top}px;--scan-w:${Math.max(0, g.X(g.now) - sx)}px`;
      scan.classList.toggle("go", g.X(g.now) - sx > 40);
      const nmin = (timeline?.minutes || []).length;
      const act = (timeline?.minutes || []).filter((m) => m.active >= 6).length;
      const known = (timeline?.minutes || []).some((m) => m.active >= 0);
      $("sum-line").textContent = nmin
        ? (known ? `${act} OF ${nmin} MIN AT THE KEYBOARD · ${catches().length} CATCHES` : `${nmin} MIN · ${catches().length} CATCHES`)
        : "THE TIMELINE FILLS IN AS YOU WORK";
    }
  }
  document.querySelectorAll(".tab.on [data-mini] svg.tl").forEach((svg) => drawTimeline(svg, { left: 230, right: 230, top: 10, bottom: 14, mini: true }));
  $("guard-dot").classList.toggle("on", !!newestUnseen());
}

// ── top bar + mini bands ──────────────────────────────────────────────────────
function renderTop() {
  const sp = S.spotify || {};
  const dev = sp.device || "spotify";
  const status = sp.setUp ? (sp.status || "") : "not set up";
  const k = S.screenTempK >= 6500 ? "warmth off" : `${S.screenTempK}K`;
  const live = ["playing", "connected"].includes(sp.status);
  $("topstatus").innerHTML = `${esc(dev)}<span class="lamp${live ? " on" : ""}"></span><b>${esc(status)}</b> &nbsp; dnd <b>${S.dndEnabled ? "on" : "off"}</b> &nbsp; ${k}`;
  const w = S.binauralWave;
  $("now-line").textContent = `NOW ${hhmm(Date.now() / 1000)} · ${mood.toUpperCase()} · ${(w || "").toUpperCase()} ${WAVES[w] || ""} HZ`;
}
function renderMinis() {
  const key = [mood, S.binauralWave, S.screenTempK, S.interceptCount];
  if (!changed("mini", key)) return;
  const m = MOODS[mood];
  document.querySelectorAll("[data-mini]").forEach((box) => {
    box.innerHTML = `<svg class="tl" id="mini-${box.parentElement.id}"></svg>
      <div class="mini-l">${mascot(mood, 34, true)}<div><div class="mini-n">${mood}</div><div class="sub">${S.binauralWave} ${WAVES[S.binauralWave] || ""} Hz · ${S.screenTempK} K</div></div></div>
      <div class="mini-r"><span class="sub">${S.interceptCount} catch${S.interceptCount === 1 ? "" : "es"}</span><span class="mini-t">${clock(elapsed)}</span></div>`;
  });
  void m; drawAllTimelines();
}

// ── catalogue ─────────────────────────────────────────────────────────────────
function renderCatalogue() {
  if (!S) return;
  const mins = Object.fromEntries((history?.ranking || []).map((r) => [r.vibe, r.minutes]));
  const order = [...ORDER].sort((a, b) => (mins[b] || 0) - (mins[a] || 0) || ORDER.indexOf(a) - ORDER.indexOf(b));
  $("catalogue").innerHTML = order.map((name, i) => {
    const m = MOODS[name], now = name === mood;
    return `<button class="c${now ? " now" : ""}" data-mood="${name}" aria-pressed="${now}" aria-label="${name} mood">
      <div class="rank"><b>No.${i + 1}</b><span>${Math.round(mins[name] || 0)} MIN${i === 0 ? " / WK" : ""}</span></div>
      <div class="art">${mascot(name, 118, now)}</div>
      <div class="plate"><span class="name">${name}</span><span class="kana">${m.kana} · ${GREEK[m.wave]}</span></div>
      <div class="note">${m.note}</div>${now ? '<span class="badge">NOW</span>' : ""}</button>`;
  }).join("");
}
$("catalogue").addEventListener("click", (e) => {
  const b = e.target.closest("[data-mood]");
  if (b && b.dataset.mood !== mood) api("set_vibe", b.dataset.mood);
});

// ── now playing + mixer (session) ─────────────────────────────────────────────
function nowPlaying() {
  const sp = S.spotify || {};
  if (sp.active && sp.nowPlaying) return { kind: "spotify", ...sp.nowPlaying };
  if (S.currentTrack && S.localMusic && !sp.active) return { kind: "local", title: S.currentTrack.replace(/\.[a-z0-9]+$/i, ""), artist: "Local music" };
  return null;
}
function renderNowPlaying() {
  const np = nowPlaying(), sp = S.spotify || {};
  const map = (sp.moodPlaylists || {})[mood];
  const key = [np?.title, np?.artist, np?.kind, sp.device, map?.name, sp.shuffle, S.localMusic];
  if (!changed("np", key)) return;
  if (np) {
    $("np-src").textContent = np.kind === "spotify" ? `NOW PLAYING · ${(sp.device || "SPOTIFY").toUpperCase()}` : "NOW PLAYING · LOCAL";
    $("np-ctx").textContent = np.kind === "spotify" && map ? `${map.name}${sp.shuffle ? " · SHUFFLE" : ""}`.toUpperCase() : "";
    $("np-title").textContent = np.title; $("np-artist").textContent = np.artist || " ";
  } else {
    $("np-src").textContent = "NOTHING PLAYING"; $("np-ctx").textContent = "";
    $("np-title").textContent = "Quiet";
    $("np-artist").textContent = !sp.setUp ? "Set up Spotify in Setup, or switch on local music"
      : map ? "Waiting for Spotify" : (S.localMusic ? "No local songs for this mood" : `Pick a playlist for ${mood} in Sound`);
  }
}
function setRange(input, v) {
  if (document.activeElement === input) return;
  input.value = Math.round(v * 100);
  input.style.setProperty("--v", `${input.value}%`);
  const out = $(`${input.id}-o`); if (out) out.textContent = pad3(input.value);
}
function renderMixer() {
  const vols = { music: S.musicVolume, binaural: S.binauralVolume, ambient: S.ambientVolume };
  document.querySelectorAll("input[data-vol]").forEach((i) => {
    setRange(i, vols[i.dataset.vol]);
    i.disabled = i.dataset.vol === "ambient" && !S.ambientEnabled;
  });
  $("v-tone-l").textContent = `TONE ${GREEK[S.binauralWave] || ""}`;
  for (const id of ["v-amb-o", "s-amb-o"]) if (!S.ambientEnabled) $(id).textContent = "OFF";
  setToggle($("k-mute"), S.muted); $("k-mute").classList.toggle("on", S.muted);
  $("k-local").textContent = `LOCAL: ${S.localMusic ? "ON" : "OFF"}`; $("k-local").classList.toggle("on", S.localMusic);
  setToggle($("k-local"), S.localMusic);
}
let volTimer = 0;
document.querySelectorAll("input[data-vol]").forEach((i) => i.addEventListener("input", () => {
  i.style.setProperty("--v", `${i.value}%`);
  const out = $(`${i.id}-o`); if (out) out.textContent = pad3(i.value);
  // keep the twin slider on the other tab in step
  document.querySelectorAll(`input[data-vol="${i.dataset.vol}"]`).forEach((o) => {
    if (o !== i) { o.value = i.value; o.style.setProperty("--v", `${i.value}%`); const oo = $(`${o.id}-o`); if (oo) oo.textContent = pad3(i.value); }
  });
  clearTimeout(volTimer);
  volTimer = setTimeout(() => {
    const v = i.value / 100, k = i.dataset.vol;
    api("set_volume", k === "music" ? v : null, k === "binaural" ? v : null, k === "ambient" ? v : null);
  }, 120);
}));
$("k-mute").addEventListener("click", () => api("set_mute", !S.muted));
$("k-skip").addEventListener("click", () => { api("skip_track"); toast("Skipping"); });
$("k-local").addEventListener("click", () => api("set_local_music", !S.localMusic));

// ── guardian today + week (session) ───────────────────────────────────────────
function renderGuardToday() {
  if (!S) return;
  const mode = (S.guardianMode || "").toUpperCase();
  const wait = { gentle: "10 S", firm: "30 S", oath: "TYPE" }[S.guardianMode] || "";
  $("g-head").textContent = S.guardianEnabled ? `GUARDIAN · ${mode} ${wait}` : "GUARDIAN · OFF";
  $("g-tally").textContent = `${S.interceptCount} / ${S.oathCount} / ${S.unlockCount}`;
  $("g-tally").title = "catches / oaths / unlocks this session";
  const evs = [...(history?.today || [])].reverse();
  const unseen = newestUnseen();
  const watching = (S.blockedProcesses || []).filter((p) => !evs.some((e) => e.process.toLowerCase() === p.toLowerCase()));
  const html = evs.slice(0, watching.length ? 4 : 5).map((e) => `<div class="row${unseen && Math.abs(e.ts - unseen.ts) < 1 && CATCH.has(e.action) ? " new" : ""}"><span>${hhmm(e.ts)}</span><span>${esc(e.process)}</span><span>${ACTION[e.action] || esc(e.action).toUpperCase()}</span></div>`).join("");
  const tail = watching.length ? `<div class="row sub"><span>—</span><span>${esc(watching.join(" · "))}</span><span>WATCHING</span></div>` : "";
  $("g-today").innerHTML = html + tail || '<div class="sub">Nothing caught today.</div>';
  renderGuardEvents(evs, unseen);
}
function renderWeek() {
  const svg = $("wk-chart"), W = svg.clientWidth, H = svg.clientHeight;
  if (!W || !H || !history) return;
  const rank = history.ranking || [];
  const total = rank.reduce((a, r) => a + r.minutes, 0);
  $("wk-total").textContent = `${total} MIN`;
  svg.innerHTML = "";
  if (!total) { const t = el("text", { x: 0, y: 20, fill: "#8a8a8a", "font-family": "Red Hat Mono", "font-size": 12 }, svg); t.textContent = "No sessions yet this week."; return; }
  const max = Math.max(...rank.map((r) => r.minutes)), bw = (W - 30) / ORDER.length - 10;
  for (let x = 0; x < 12; x += 4) el("rect", { x, y: 10, width: x === 4 ? 1 : 2, height: H - 10, fill: "#fff" }, svg);
  ORDER.forEach((name, i) => {
    const r = rank.find((q) => q.vibe === name) || { minutes: 0 };
    const h = Math.max(2, (r.minutes / max) * (H - 30)), x = 20 + i * (bw + 10), y = H - h;
    el("rect", { x, y, width: bw, height: h, fill: name === mood ? MOODS[name].c : "#fff" }, svg);
    const t = el("text", { x, y: y - 5, fill: "#fff", "font-family": "Red Hat Mono", "font-size": 11 }, svg);
    t.textContent = name.slice(0, 3).toUpperCase();
  });
}
new ResizeObserver(() => { renderWeek(); renderLogDays(); }).observe($("wk-chart"));

// ── sound tab ─────────────────────────────────────────────────────────────────
function renderSoundTab() {
  const sp = S.spotify || {};
  const connected = !!sp.user;
  setToggle($("s-mute"), S.muted);
  setToggle($("s-local"), S.localMusic); setToggle($("s-ambon"), S.ambientEnabled); setToggle($("s-loop"), S.infiniteLoop);
  const hz = WAVES[S.binauralWave] || 10;
  $("s-hz").textContent = `L 200 HZ · R ${200 + hz} HZ`;
  if (changed("waves", [S.binauralWave])) {
    $("s-waves").innerHTML = Object.entries(WAVES).map(([w, f]) => {
      let d = ""; for (let i = 0; i <= 40; i++) d += `${i ? "L" : "M"}${i * 2} ${(9 + 6 * Math.sin(i * f / 40 * 2)).toFixed(1)}`;
      return `<button class="seg" data-wave="${w}" aria-pressed="${w === S.binauralWave}"><svg width="60" height="18"><path d="${d}" stroke="currentColor" fill="none" stroke-width="1.2"/></svg><b>${w.toUpperCase()}</b><span>${f} Hz</span></button>`;
    }).join("");
  }
  // now playing
  const np = sp.nowPlaying;
  const key = [connected, sp.setUp, sp.active, np?.title, np?.artist, np?.playing, np?.art, sp.shuffle, sp.status, mood];
  if (changed("snp", key)) {
    if (!sp.setUp || !connected) {
      $("s-np").innerHTML = `<div class="note-box">Spotify isn't ${sp.setUp ? "connected" : "set up"} yet. <b>Setup</b> walks you through it; until then each mood uses local music${S.localMusic ? "" : " (switched off)"} and the tone.</div>`;
    } else {
      const art = np?.art ? `<img src="${esc(np.art)}" alt="">` : mascot(mood, 92, true);
      const playing = np?.playing;
      $("s-np").innerHTML = `<div class="np"><div class="np-art">${art}</div><div>
        <div class="title big2">${esc(np?.title || (sp.active ? "Starting…" : "Not playing"))}</div>
        <div class="sub">${esc(np ? [np.artist, np.album].filter(Boolean).join(" · ") : sp.status)}</div>
        <div class="prog"><span id="p-pos">0:00</span><div class="bar-p" id="p-bar"></div><span id="p-len">${np?.length ? mmss(Math.round(np.length)) : "—"}</span></div>
        <div class="tr"><button class="ib" data-ctl="previous" aria-label="Previous"><svg width="18" height="18"><use href="#i-prev"/></svg></button>
        <button class="ib pri" data-ctl="${playing ? "pause" : "play"}" aria-label="${playing ? "Pause" : "Play"}"><svg width="20" height="20"><use href="#i-${playing ? "pause" : "play"}"/></svg></button>
        <button class="ib" data-ctl="next" aria-label="Next"><svg width="18" height="18"><use href="#i-next"/></svg></button>
        <span class="lbl">SHUFFLE</span><button class="tg" id="s-shuffle" aria-pressed="${!!sp.shuffle}"><span>ON</span><span>OFF</span></button></div></div></div>`;
    }
    tickProgress();
  }
  renderPlaylists();
  renderDeviceSelects();
}
function tickProgress() {
  const np = S?.spotify?.nowPlaying, bar = $("p-bar");
  if (!bar || !np?.length) return;
  const pos = Math.min(np.length, (np.position || 0) + (np.playing ? Date.now() / 1000 - (np.at || Date.now() / 1000) : 0));
  bar.style.setProperty("--v", `${(pos / np.length) * 100}%`);
  $("p-pos").textContent = mmss(Math.round(pos));
}
function renderPlaylists() {
  const sp = S.spotify || {};
  const maps = sp.moodPlaylists || {};
  if (!changed("pl", [maps, playlists?.length, S.localMusic, mood, !!sp.user])) return;
  const none = S.localMusic ? "Local music" : "None, stays silent";
  $("s-playlists").innerHTML = ORDER.map((name) => {
    const cur = maps[name];
    const opts = [`<option value="">${none}</option>`]
      .concat((playlists || []).map((p) => `<option value="${esc(p.uri)}"${cur?.uri === p.uri ? " selected" : ""}>${esc(p.name)}${p.count != null ? ` · ${p.count}` : ""}</option>`));
    if (cur && !(playlists || []).some((p) => p.uri === cur.uri)) opts.push(`<option value="${esc(cur.uri)}" selected>${esc(cur.name)}</option>`);
    const src = cur ? "SPOTIFY" : S.localMusic ? "LOCAL" : "SILENT";
    return `<div class="prow${name === mood ? " now" : ""}">${mascot(name, 30, name === mood)}<span class="pm">${name}</span>
      <select class="sel" data-pl="${name}" aria-label="Playlist for ${name}"${sp.user ? "" : " disabled"}>${opts.join("")}</select>
      <span class="src${cur ? " on" : ""}">${src}</span></div>`;
  }).join("");
}
function renderDeviceSelects() {
  const sp = S.spotify || {};
  if (!changed("dev", [devices, sp.device])) return;
  const cur = sp.device || "";
  const opts = [`<option value="">This computer's Spotify app</option>`];
  const names = new Set();
  for (const d of devices || []) { names.add(d.name); opts.push(`<option value="${esc(d.name)}"${d.name === cur ? " selected" : ""}>${esc(d.name)}${d.type ? ` (${esc(d.type.toLowerCase())})` : ""}</option>`); }
  if (cur && !names.has(cur)) opts.push(`<option value="${esc(cur)}" selected>${esc(cur)} (not running)</option>`);
  for (const id of ["s-device", "u-device"]) { $(id).innerHTML = opts.join(""); $(id).disabled = !sp.user; }
}
async function loadSpotifyLists(force = false) {
  if (!S?.spotify?.user) return;
  if (force || !playlists) { const r = await api("spotify_playlists"); if (r?.ok) playlists = r.playlists; }
  const d = await api("spotify_devices"); if (d?.ok) devices = d.devices;
  last.pl = last.dev = null; renderPlaylists(); renderDeviceSelects();
}
document.addEventListener("change", (e) => {
  const t = e.target;
  if (t.dataset.pl) { const o = t.selectedOptions[0]; api("set_mood_playlist", t.dataset.pl, t.value, t.value ? o.textContent.replace(/ · \d+$/, "") : ""); }
  if (t.id === "s-device" || t.id === "u-device") api("set_spotify_device", t.value);
});
document.addEventListener("click", (e) => {
  const c = e.target.closest("[data-ctl]"); if (c) { api("spotify_control", c.dataset.ctl); return; }
  const w = e.target.closest("[data-wave]"); if (w) { api("set_binaural_wave", w.dataset.wave); return; }
  if (e.target.closest("#s-shuffle") || e.target.closest("#u-shuffle")) api("set_spotify_shuffle", !S.spotify.shuffle);
});
$("s-mute").addEventListener("click", () => api("set_mute", !S.muted));
$("s-local").addEventListener("click", () => api("set_local_music", !S.localMusic));
$("s-ambon").addEventListener("click", () => api("set_ambient_enabled", !S.ambientEnabled));
$("s-loop").addEventListener("click", () => api("set_infinite_loop", !S.infiniteLoop));

// ── guard tab ─────────────────────────────────────────────────────────────────
function renderGuardSettings() {
  setToggle($("g-on"), S.guardianEnabled);
  if (changed("modes", [S.guardianMode, S.guardianEnabled])) {
    $("g-modes").innerHTML = MODES.map(([id, n, d]) => `<button class="mode" data-mode="${id}" aria-pressed="${id === S.guardianMode}"${S.guardianEnabled ? "" : " disabled"}><b>${n}</b><span>${d}</span></button>`).join("");
  }
  $("g-unlock").textContent = `${S.unlockMinutes} min`;
  $("g-remind").textContent = `${S.ambientReminderMin} min`;
  $("g-scan").textContent = `${S.scanIntervalS} s`;
  setToggle($("g-rem"), S.ambientReminders); setToggle($("g-kill"), S.killOnDetect);
  $("g-c1").textContent = S.interceptCount; $("g-c2").textContent = S.oathCount; $("g-c3").textContent = S.unlockCount;
  if (changed("gtoday", [S.guardianEnabled, S.guardianMode, S.interceptCount, S.oathCount, S.unlockCount])) renderGuardToday();
}
$("g-on").addEventListener("click", () => api("set_guardian_enabled", !S.guardianEnabled));
$("g-modes").addEventListener("click", (e) => { const b = e.target.closest("[data-mode]"); if (b) api("set_guardian_mode", b.dataset.mode); });
$("g-rem").addEventListener("click", () => api("set_ambient_reminders", !S.ambientReminders));
$("g-kill").addEventListener("click", () => api("set_kill_on_detect", !S.killOnDetect));
document.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", () => {
  const d = Number(b.dataset.d);
  if (b.dataset.step === "unlock") api("set_unlock_minutes", Math.max(1, Math.min(240, S.unlockMinutes + d)));
  if (b.dataset.step === "remind") api("set_ambient_reminder", Math.max(5, S.ambientReminderMin + d));
  if (b.dataset.step === "scan") api("set_scan_interval", Math.max(1, Math.min(60, S.scanIntervalS + d)));
}));

function renderWatch() {
  if (!S) return;
  const today = history?.today || [];
  const until = S.unlockedUntil || {};
  $("g-watch").innerHTML = (S.blockedProcesses || []).map((p) => {
    const evs = today.filter((e) => e.process.toLowerCase() === p.toLowerCase());
    const n = evs.filter((e) => CATCH.has(e.action)).length;
    const lastE = evs[evs.length - 1];
    const u = until[p.toLowerCase()];
    const st = u ? `UNLOCKED TO ${hhmm(u)}` : lastE ? `${ACTION[lastE.action] || lastE.action.toUpperCase()} ${hhmm(lastE.ts)}` : "WATCHING";
    const cls = u ? "" : n ? "hot" : "dim";
    return `<div class="wrow ${cls}"><span class="lamp${n ? " on" : ""}"></span><span>${esc(p)}</span><span class="cnt">${n}×</span><span class="st-c">${st}</span>
      <button class="ib sm" data-unwatch="${esc(p)}" aria-label="Stop watching ${esc(p)}"><svg width="12" height="12"><use href="#i-x"/></svg></button></div>`;
  }).join("") || '<div class="sub">No apps watched. Add one below.</div>';
}
$("g-watch").addEventListener("click", (e) => { const b = e.target.closest("[data-unwatch]"); if (b) api("remove_blocked_process", b.dataset.unwatch); });
$("g-add").addEventListener("submit", async (e) => {
  e.preventDefault();
  const v = $("g-add-in").value.trim(); if (!v) return;
  const r = await api("add_blocked_process", v);
  if (r?.ok !== false) { $("g-add-in").value = ""; toast(`Watching ${v}`); }
});
function renderGuardEvents(evs, unseen) {
  $("g-events-n").textContent = `${evs.length} EVENT${evs.length === 1 ? "" : "S"}`;
  $("g-events").innerHTML = evs.slice(0, 14).map((e) => `<div class="row${unseen && Math.abs(e.ts - unseen.ts) < 1 && CATCH.has(e.action) ? " new" : ""}"><span>${hhmm(e.ts)}</span><span>${esc(e.process)}</span><span>${ACTION[e.action] || esc(e.action).toUpperCase()}</span></div>`).join("") || '<div class="sub">Nothing yet today.</div>';
}
async function loadShelf() { const r = await api("get_bookshelf"); if (r?.ok) { shelf = r.books; renderShelf(); } }
function renderShelf() {
  if (!shelf || !S) return;
  const sel = new Set((S.selectedBooks || []).map((b) => b.toLowerCase()));
  const sorted = [...shelf].sort((a, b) => (sel.has(b.title.toLowerCase()) - sel.has(a.title.toLowerCase())) || a.title.localeCompare(b.title));
  $("g-shelf-n").textContent = `${shelf.filter((b) => sel.has(b.title.toLowerCase())).length} OF ${shelf.length} IN ROTATION`;
  $("g-shelf").innerHTML = sorted.map((b, i) => {
    const on = sel.has(b.title.toLowerCase());
    return `<button class="book" data-book="${esc(b.title)}" aria-pressed="${on}"><span class="bn">No.${i + 1}</span><span class="bt">${esc(b.title)}</span><span class="ba">${esc(b.author)} · ${b.passages} passage${b.passages === 1 ? "" : "s"}</span><span class="chk">${on ? "IN" : "OUT"}</span></button>`;
  }).join("");
}
$("g-shelf").addEventListener("click", (e) => {
  const b = e.target.closest("[data-book]"); if (!b) return;
  if (pressed(b)) {
    if ((S.selectedBooks || []).length <= 1) { toast("Keep at least one book in rotation", true); return; }
    api("remove_book", b.dataset.book);
  } else api("add_book", b.dataset.book);
});

// ── desk tab ──────────────────────────────────────────────────────────────────
function renderDesk() {
  if (changed("wps", [mood])) {
    $("d-wps").innerHTML = ORDER.map((name) => {
      const m = MOODS[name], now = name === mood;
      return `<button class="wp${now ? " now" : ""}" data-mood="${name}" aria-pressed="${now}"><div class="ph" style="background-image:url('../../assets/wallpapers/${m.wp}')"></div>
        <div class="wpm">${mascot(name, 22, now)}<b>${name}</b><span>${m.wpName}</span></div><div class="sub">Mint-Y ${m.theme} · ${m.k} K</div></button>`;
    }).join("");
  }
  const t = $("d-temp");
  if (document.activeElement !== t) t.value = S.screenTempK;
  $("d-temp-o").textContent = `${t.value} K`;
  setToggle($("d-dark"), S.darkMode); setToggle($("d-accent"), S.accentSync);
  setToggle($("d-dnd"), S.dndEnabled); setToggle($("d-panel"), S.hidePanel);
}
$("d-wps").addEventListener("click", (e) => { const b = e.target.closest("[data-mood]"); if (b && b.dataset.mood !== mood) api("set_vibe", b.dataset.mood); });
$("d-temp").addEventListener("input", () => { $("d-temp-o").textContent = `${$("d-temp").value} K`; });
$("d-temp").addEventListener("change", () => api("set_temperature", Number($("d-temp").value)).then(() => setTimeout(loadChanges, 1500)));
$("d-dark").addEventListener("click", () => api("set_dark_mode", !S.darkMode).then(() => setTimeout(loadChanges, 1500)));
$("d-accent").addEventListener("click", () => api("set_accent_sync", !S.accentSync).then(() => setTimeout(loadChanges, 1500)));
$("d-dnd").addEventListener("click", () => api("set_dnd", !S.dndEnabled).then(() => setTimeout(loadChanges, 1500)));
$("d-panel").addEventListener("click", () => api("set_hide_panel", !S.hidePanel).then(() => setTimeout(loadChanges, 1500)));
$("d-reapply").addEventListener("click", () => { api("reapply_vibe"); toast(`Re-applying ${mood}`); setTimeout(loadChanges, 2000); });

const KEY_LABEL = {
  "org.cinnamon.desktop.background picture-uri": "Wallpaper",
  "org.cinnamon.desktop.background picture-options": "Wallpaper fit",
  "org.cinnamon.desktop.interface gtk-theme": "App theme",
  "org.cinnamon.theme name": "Desktop theme",
  "org.x.apps.portal color-scheme": "Colour scheme",
  "org.cinnamon.desktop.notifications display-notifications": "Notifications",
  "org.cinnamon panels-autohide": "Panel auto-hide",
  "org.cinnamon.settings-daemon.plugins.color night-light-enabled": "Night Light",
  "org.cinnamon.settings-daemon.plugins.color night-light-schedule-mode": "Night Light schedule",
  "org.cinnamon.settings-daemon.plugins.color night-light-temperature": "Night Light warmth",
  wallpaper: "Wallpaper", dark: "Dark mode", accent: "Accent", temperature: "Warmth", dnd: "Do Not Disturb", panel_autohide: "Panel auto-hide",
};
function pretty(key, v) {
  let s = String(v ?? "—").replace(/^'|'$/g, "").replace(/^uint32 /, "");
  if (key.endsWith("picture-uri") || key === "wallpaper") s = s.split("/").pop() || s;
  if (key.endsWith("display-notifications")) s = s === "true" ? "shown" : s === "false" ? "hidden" : s;
  if (key.endsWith("night-light-temperature") || key === "temperature") s = `${s} K`;
  if (key.endsWith("panels-autohide")) s = /true/.test(s) ? "on" : /intel|false/.test(s) ? "off" : s;
  if (key.endsWith("night-light-enabled")) s = s === "true" ? "on" : s === "false" ? "off" : s;
  if (key === "dark" || key === "dnd" || key === "panel_autohide") s = s === "true" ? "on" : s === "false" ? "off" : s;
  return s;
}
async function loadChanges() {
  const r = await api("get_desktop_changes");
  if (!r?.ok) return;
  backend = r.backend;
  $("u-backend").textContent = backend === "cinnamon" ? "Cinnamon" : backend === "dry-run" ? "Test mode (dry-run)" : backend;
  const rows = r.rows.map((x) => ({ ...x, label: KEY_LABEL[x.key] || x.key, b: pretty(x.key, x.before), n: pretty(x.key, x.now) }))
    .sort((a, b) => (a.b === a.n) - (b.b === b.n));
  const note = backend === "dry-run" ? '<div class="sub" style="margin-bottom:8px">Test mode: Vibe is only pretending to change your desktop.</div>' : "";
  $("d-changes").innerHTML = note + (rows.length
    ? `<div class="drow hd"><span></span><span>BEFORE</span><span>NOW</span></div>` + rows.map((x) => `<div class="drow"><span>${esc(x.label)}</span><span class="sub">${esc(x.b)}</span><span class="${x.b === x.n ? "same" : "chg"}">${esc(x.n)}</span></div>`).join("")
    : '<div class="sub">Nothing changed yet.</div>');
}

// ── log tab ───────────────────────────────────────────────────────────────────
function renderLogDays() {
  const svg = $("l-days"), W = svg.clientWidth, H = svg.clientHeight;
  if (!W || !history) return;
  svg.innerHTML = "";
  const days = history.days || [];
  const tot = (d) => Object.values(d.moods).reduce((a, b) => a + b, 0);
  const max = Math.max(60, ...days.map(tot));
  const all = days.reduce((a, d) => a + tot(d), 0);
  $("l-total").textContent = `${Math.round(all)} MIN`;
  const bw = Math.min(48, (W - 20) / days.length - 14);
  days.forEach((d, i) => {
    const x = 10 + i * ((W - 20) / days.length);
    let y = H - 24;
    for (const name of ORDER) {
      const v = d.moods[name]; if (!v) continue;
      const h = (v / max) * (H - 50); y -= h;
      const r = el("rect", { x, y, width: bw, height: h, fill: name === mood ? MOODS[name].c : "url(#dot)", stroke: "#000", "stroke-width": 1 }, svg);
      el("title", {}, r).textContent = `${name}: ${Math.round(v)} min`;
    }
    const lab = el("text", { x, y: H - 8, fill: "#8a8a8a", "font-family": "Red Hat Mono", "font-size": 11 }, svg); lab.textContent = d.label;
    const t = el("text", { x, y: y - 6, fill: "#fff", "font-family": "Red Hat Mono", "font-size": 11 }, svg); t.textContent = Math.round(tot(d)) || "—";
  });
  const c = history.counts || {};
  $("l-counts").textContent = `CAUGHT ${(c.flagged || 0) + (c.killed || 0)} · CLOSED ${c.closed || 0} · UNLOCKED ${c.unlocked || 0}`;
  $("l-rank").innerHTML = (history.ranking || []).map((r, i) => `<button class="rk${r.vibe === mood ? " now" : ""}" data-mood="${r.vibe}"><span class="bn">No.${i + 1}</span>${mascot(r.vibe, 26, r.vibe === mood)}<b>${r.vibe}</b><span class="sub">${r.minutes} min</span></button>`).join("");
}
$("l-rank").addEventListener("click", (e) => { const b = e.target.closest("[data-mood]"); if (b && b.dataset.mood !== mood) api("set_vibe", b.dataset.mood); });

let logFilter = "all", logLines = [];
$("l-filter").addEventListener("click", (e) => {
  const b = e.target.closest("[data-f]"); if (!b) return;
  logFilter = b.dataset.f;
  document.querySelectorAll("#l-filter .chip").forEach((c) => setToggle(c, c === b));
  renderLog();
});
async function refreshLog() {
  const r = await api("get_log_tail", 300);
  if (!r) return;
  logLines = (r.lines || []).map((l) => {
    const m = l.match(/^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)[,.]\d+\s+(\w+)\s+(\S+)\s+(.*)$/);
    return m ? { time: m[2], level: m[3], src: m[4], msg: m[5] } : null;
  }).filter(Boolean).reverse();
  renderLog();
}
function renderLog() {
  const keep = (l) => logFilter === "all" || (logFilter === "guard" && /guardian|blocker/.test(l.src))
    || (logFilter === "spotify" && /spotify/.test(l.src)) || (logFilter === "warn" && /WARN|ERROR|CRITICAL/.test(l.level));
  const rows = logLines.filter(keep).slice(0, 200);
  $("l-log").innerHTML = rows.map((l) => {
    const cls = /ERROR|CRITICAL/.test(l.level) ? " err" : /WARN/.test(l.level) ? " warn" : "";
    return `<div class="ll${cls}"><span>${l.time}</span><span class="lv">${esc(l.level.slice(0, 4))}</span><span class="sub">${esc(l.src)}</span><span>${esc(l.msg)}</span></div>`;
  }).join("") || '<div class="ll"><span></span><span></span><span></span><span class="sub">Nothing here yet.</span></div>';
}

// ── setup tab ─────────────────────────────────────────────────────────────────
function renderSetup() {
  const sp = S.spotify || {};
  const connected = !!sp.user;
  if (!changed("setup", [sp.setUp, sp.status, sp.user, sp.enabled, sp.shuffle])) return;
  $("u-status").innerHTML = `<span class="lamp${connected ? " on" : ""}"></span> ${esc((sp.setUp ? sp.status : "not set up").toUpperCase())}`;
  $("u-user").textContent = sp.user || "—";
  $("u-cid").placeholder = sp.setUp ? "saved · paste to replace" : "32 characters";
  $("u-connect").textContent = connected ? "Disconnect" : "Connect";
  $("u-connect").disabled = !sp.setUp;
  $("u-reload").disabled = !connected;
  setToggle($("u-enabled"), sp.enabled); setToggle($("u-shuffle"), sp.shuffle);
  const steps = $("u-steps").children, done = [sp.setUp, sp.setUp, sp.setUp, connected];
  [...steps].forEach((li, i) => li.classList.toggle("done", !!done[i]));
  if (connected && !playlists) loadSpotifyLists();
}
$("u-cid-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const r = await api("spotify_set_client_id", $("u-cid").value.trim());
  if (r?.ok) { $("u-cid").value = ""; toast("Client ID saved. Connect next."); }
});
$("u-connect").addEventListener("click", () => {
  if (S.spotify?.user) { api("spotify_disconnect"); playlists = devices = null; }
  else { api("spotify_connect"); toast("Approve Vibe in your browser"); }
});
$("u-reload").addEventListener("click", () => { loadSpotifyLists(true); toast("Reloading playlists"); });
$("u-enabled").addEventListener("click", () => api("set_spotify_enabled", !S.spotify.enabled));
$("u-quit").addEventListener("click", () => api("quit_app"));
