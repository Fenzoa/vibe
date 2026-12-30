"use strict";
/* Vibe dashboard. Python pushes state to window.vibeStateUpdate(); everything
   else is pulled from window.pywebview.api when a part of the screen needs it. */

// ── moods ─────────────────────────────────────────────────────────────────────
// Built from the mood list Python pushes (see setMoods); the user can add their own.
let MOODS = {};
let ORDER = [];
const THEME = (m) => `${m.dark ? "Dark" : "Light"} · ${m.accent || "your accent"}`;
function setMoods(list) {
  MOODS = Object.fromEntries((list || []).map((m) => [m.name, m]));
  ORDER = (list || []).map((m) => m.name);
  document.documentElement.style.setProperty("--n", ORDER.length || 5);
  document.body.classList.toggle("many", ORDER.length >= 6);
}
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
const hhmm = (ts) => { const d = new Date(ts * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const clock = (s) => `${pad(s / 3600)}:${pad((s / 60) % 60)}:${pad(s % 60)}`;
const mmss = (s) => `${Math.floor(s / 60)}:${pad(s % 60)}`;
const NS = "http://www.w3.org/2000/svg";
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

const shapeOf = (mood) => MOODS[mood]?.shape || "focus";
function mascotSvg(shape, size, look, extra = "") {
  const style = look ? `--mf:${look.c};--me:${look.ink};--mg:#fff` : "--mf:url(#dot);--me:#fff;--mg:#000";
  return `<svg width="${size}" height="${size}" viewBox="0 0 130 130" class="mz mz-${shape}${look ? " live" : ""}" style="${style}" ${extra} aria-hidden="true">${size >= 60 ? faceSvg(shape) : `<use href="#m-${shape}"/>`}</svg>`;
}
function mascot(mood, size, live, extra = "") {
  return mascotSvg(shapeOf(mood), size, live && MOODS[mood] ? MOODS[mood] : null, extra);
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
let feel = null;             // emotion.js: how the character reacts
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
  refreshData(); reportTab();
  setInterval(() => { if (!document.hidden) refreshData(); }, 20000);
});

async function refreshData() {
  const [tl, hi] = await Promise.all([api("get_timeline"), api("get_history")]);
  if (tl?.ok) timeline = tl;
  if (hi?.ok) history = hi;
  if (timeline) markRuns(timeline.minutes);
  drawAllTimelines(); renderCatalogue(); renderGuardToday(); renderWeek(); renderWatch(); renderLogDays();
  if (S) feel?.data(timeline?.minutes || []);
}

function applyState(s) {
  const firstRun = S === null, before = S;
  const prevMood = S?.currentVibe, prevCount = S?.interceptCount;
  const moodsChanged = changed("moods", s.moods);
  if (moodsChanged) setMoods(s.moods);
  S = s; mood = MOODS[s.currentVibe] ? s.currentVibe : ORDER[0];
  elapsed = s.elapsedS ?? elapsed;
  if (firstRun) $("veil").classList.add("off");
  if (prevMood !== s.currentVibe || moodsChanged) setMoodColours();
  renderLogo();
  if (!firstRun && (prevMood !== s.currentVibe || prevCount !== s.interceptCount)) setTimeout(refreshData, 400);

  renderTop(); renderMinis(); renderNowPlaying(); renderMixer(); renderSoundTab();
  renderGuardSettings(); renderDesk(); renderSetup(); renderControl(); renderMoodList(); renderFlow();
  if (changed("cat", [mood, s.moods])) renderCatalogue();
  if (changed("watch", [s.blockedProcesses, s.blockedSites, s.unlockedUntil, s.moods, mood])) renderWatch();
  if (changed("books", [s.selectedBooks])) renderShelf();
  if (changed("tlmood", [mood, s.binauralWave, s.moods])) drawAllTimelines();
  if (moodsChanged && !firstRun) { renderWeek(); renderLogDays(); }
  feel?.state(before, s);
}

// The ferret wears the mood's colour and face; while paused it sleeps in grey.
function renderLogo() {
  const svg = $("logo-face"), face = "#f-" + (S.paused ? "sleep" : shapeOf(mood)), use = svg.firstElementChild;
  const key = `${mood} ${face}`;
  if (svg.dataset.key === key) return;
  const first = !svg.dataset.key;
  svg.dataset.key = key;
  use.setAttribute("href", face);
  if (!first && !reduced) svg.animate([{ transform: "scale(.7) rotate(-14deg)" }, { transform: "scale(1.12) rotate(5deg)", offset: .55 }, { transform: "none" }], { duration: 420, easing: "ease-out" });
}

function setMoodColours() {
  const m = MOODS[mood]; if (!m) return;
  const r = document.documentElement.style;
  r.setProperty("--mood", m.c); r.setProperty("--mood-p", m.p);
  r.setProperty("--mood-ink", m.ink); r.setProperty("--mood-sub", m.sub);
}

// live clock between pushes; a short flash at each new minute
setInterval(() => {
  if (!S) return;
  if (!S.paused) elapsed += 1;
  const t = clock(elapsed);
  document.querySelectorAll(".timer, .mini-t").forEach((e) => { e.textContent = t; });
  if (!S.paused && elapsed % 60 === 0) { document.body.classList.add("tick"); setTimeout(() => document.body.classList.remove("tick"), 300); }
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
const tabBar = document.querySelector(".tabs");
const tabOrder = [...tabBar.querySelectorAll("button")].map((b) => b.dataset.tab);
// slide the white block under the selected tab
function placeTabMark(instant = false) {
  const b = tabBar.querySelector('[aria-selected="true"]');
  if (!b) return;
  tabBar.classList.toggle("still", instant);
  tabBar.style.setProperty("--tx", `${b.offsetLeft}px`);
  tabBar.style.setProperty("--tw", `${b.offsetWidth}px`);
}
function showTab(name) {
  if (name === currentTab && $(`t-${name}`).classList.contains("on")) return;
  const back = tabOrder.indexOf(name) < tabOrder.indexOf(currentTab);
  currentTab = name; reportTab();
  tabBar.querySelectorAll("button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name ? "true" : "false"));
  placeTabMark();
  document.querySelectorAll(".tab").forEach((t) => {
    const on = t.id === `t-${name}`;
    t.classList.toggle("on", on);
    if (on) t.classList.toggle("back", back);
  });
  // let the slide start on this frame; load and draw on the next
  requestAnimationFrame(() => setTimeout(() => { if (currentTab === name) tabWork(name); }));
}
// Python listens for the beat only while the character can be seen
function reportTab() { api("set_session_tab", currentTab === "session" && !document.hidden); }
function tabWork(name) {
  if (name === "guard") markCatchesSeen();
  if (name === "sound" || name === "setup") loadSpotifyLists();
  if (name === "guard" && !shelf) loadShelf();
  if (name === "desk" || name === "setup") loadChanges();
  if (name === "setup") { loadHooks(); loadKeys(); }
  if (name === "log") refreshLog();
  if (name === "moods") { if (!meta) loadMeta(); if (!deskOpts) loadDeskOpts(); renderMoodList(true); renderEditor(); }
  drawAllTimelines(); renderWeek(); renderLogDays();
}
setInterval(() => { if (currentTab === "log") refreshLog(); if (currentTab === "setup") loadHooks(); }, 5000);
new ResizeObserver(() => { drawAllTimelines(); placeTabMark(true); }).observe(document.body);
document.fonts?.ready.then(() => placeTabMark(true));

// ── timeline ──────────────────────────────────────────────────────────────────
function catches() { return (timeline?.events || []).filter((e) => CATCH.has(e.action)); }
function newestUnseen() { const c = catches(); const n = c[c.length - 1]; return n && n.ts > seenCatch ? n : null; }
function markCatchesSeen() {
  const c = catches(); if (!c.length) return;
  seenCatch = c[c.length - 1].ts; store.set("vibe.seenCatch", String(seenCatch));
  drawAllTimelines(); renderGuardToday();
}

// What a minute's bar shows: how often you changed windows in it.
const SCATTERED = 6;        // this many switches in a minute ends an unbroken run
const isAway = (m) => m.active >= 0 && m.active < 6;
function slices(n) { return n < 0 ? 1 : n === 0 ? 1 : n <= 2 ? 2 : n < SCATTERED ? 3 : 4; }
function inkOf(n) { return n < 0 ? .6 : n === 0 ? .88 : n <= 2 ? .66 : n < SCATTERED ? .5 : .34; }
// m.run = minutes in a row you stayed with it: no gap, no catch, not scattered
function markRuns(mins) {
  const hit = catches().map((e) => e.ts); let run = 0, prev = null;
  for (const m of mins) {
    if (prev && m.t - prev.t > 90) run = 0;
    m.caught = hit.some((h) => h >= m.t && h < m.t + 60);
    run = isAway(m) || m.caught || m.switches >= SCATTERED ? 0 : run + 1;
    m.run = run; prev = m;
  }
}
function sayMinute(m) {
  if (isAway(m)) return "away";
  const n = m.switches;
  const what = n < 0 ? "" : n === 0 ? "one window" : `${n} window switch${n === 1 ? "" : "es"}`;
  return [what, m.caught ? "app caught" : m.run ? `${m.run} min unbroken` : ""].filter(Boolean).join(" · ");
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
  const now = Date.now() / 1000;
  const start = timeline?.start ?? S.sessionStart ?? now;
  const span = Math.min(210 * 60, Math.max(60 * 60, (now - start) / 0.82));
  const t1 = now + span * 0.18, t0 = t1 - span;
  const x0 = opt.left, x1 = W - opt.right;
  const X = (t) => x0 + ((t - t0) / (t1 - t0)) * (x1 - x0);
  const pxm = (x1 - x0) / (span / 60);
  const top = opt.top, bot = H - opt.bottom;
  const mins = timeline?.minutes || [];

  // One full-height bar per minute. Window switches slice it into thinner lines
  // (solid = you stayed in one window), a minute away leaves a gap.
  const M0 = "M0-9l2.6 6 6.4.6-4.8 4.3 1.4 6.4L0 4.9-5.6 8.3l1.4-6.4L-9-2.4l6.4-.6z";
  for (const m of mins) {
    if (m.t + 60 < t0) continue;
    const x = X(m.t), off = isAway(m);
    const g = el("g", { class: off ? "mb off" : "mb" }, svg);
    if (off) el("rect", { x, y: bot - 3, width: Math.max(1, pxm * .88), height: 3, fill: "#6a6a6a" }, g);
    else {
      const n = Math.max(1, Math.min(slices(m.switches), Math.floor(pxm / 2.4)));   // no room: one thinner line
      const w = Math.max(.8, (pxm * inkOf(m.switches)) / n), gap = n > 1 ? (pxm * .88 - w * n) / (n - 1) : 0;
      for (let i = 0; i < n; i++) el("rect", { x: (x + i * (w + gap)).toFixed(2), y: top, width: w.toFixed(2), height: bot - top, fill: "#fff" }, g);
    }
    if (!opt.mini) {
      g.dataset.t = m.t; g.dataset.x = x + pxm * .44; g.dataset.say = sayMinute(m);
      if (m.run && m.run % 25 === 0) el("path", { d: M0, transform: `translate(${x + pxm * .44} ${top - 11}) scale(.85)`, fill: MOODS[mood].c }, svg);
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
    const label = `${hhmm(e.ts)} ${e.process.toUpperCase()}`, lw = label.length * 7.8 + 10;
    const row = rows[0] < x - 4 ? 0 : rows[1] < x - 4 ? 1 : -1;
    if (row < 0) continue;
    rows[row] = x + lw;
    const y = 8 + row * 19;
    el("rect", { x: x - 2, y, width: lw, height: 17, fill, class: cls }, svg);
    const tx = el("text", { x: x + 3, y: y + 12.5, fill: "#000", "font-family": "Red Hat Mono", "font-size": 12, "font-weight": 700 }, svg);
    tx.textContent = label;
  }

  // axis
  if (!opt.mini) {
    const step = span <= 100 * 60 ? 15 * 60 : 30 * 60;
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) {
      const x = X(t);
      el("rect", { x, y: bot + 14, width: 1, height: 6, fill: "#6b6b6b" }, svg);
      const tx = el("text", { x: x + 4, y: bot + 30, fill: "#b6b6b6", "font-family": "Red Hat Mono", "font-size": 12 }, svg);
      tx.textContent = hhmm(t);
    }
  }
  // session underline start + now line
  el("rect", { x: X(now), y: top - (opt.mini ? 2 : 14), width: 2, height: bot - top + (opt.mini ? 12 : 23), fill: MOODS[mood].c }, svg);
  return { X, now, top, bot, x0, start };
}

// One clock moves every wave: each scrolls left one wavelength per beat.
const BEAT_MS = 1600;
let waveCache = null, waveTab = null;
// cache the visible tab's wave groups; re-query only when the tab element changes
function waveGroups() {
  const tab = document.querySelector(".tab.on");
  if (tab !== waveTab || !waveCache?.[0]?.isConnected) { waveTab = tab; waveCache = tab ? [...tab.querySelectorAll("g[data-period]")] : []; }
  return waveCache;
}
document.addEventListener("visibilitychange", () => {
  document.body.classList.toggle("hidden", document.hidden);
  if (window.pywebview?.api) reportTab();
  if (!document.hidden && window.pywebview?.api) refreshData();
});
let waveAt = 0;
function beat(t) {
  requestAnimationFrame(beat);
  if (t - waveAt < 30) return;       // 30 frames a second is smooth enough here
  waveAt = t;
  const ph = (t % BEAT_MS) / BEAT_MS, a = 2 * Math.PI * ph;
  waveGroups().forEach((g) => g.setAttribute("transform", `translate(${(-ph * g.dataset.period).toFixed(2)} 0)`));
}
if (!reduced) requestAnimationFrame(beat);

function drawAllTimelines() {
  if (!S) return;
  const big = $("tl-big");
  if (big.clientWidth) {
    const right = $("field").querySelector(".field-r").offsetWidth + 40;
    const g = drawTimeline(big, { left: 16, right, top: 50, bottom: 44, mini: false });
    if (g) {
      const rider = $("rider"), sh = shapeOf(mood), size = Math.round(Math.min(128, big.clientHeight * 0.52));
      if (rider.dataset.shape !== sh) { rider.dataset.shape = sh; rider.innerHTML = riderFace(sh, undefined, history?.streak || 0); }
      // the box is twice the character's size: WebKit cuts off anything drawn outside it.
      // Set one by one, because emotion.js moves the box with translate and rotate.
      const css = { width: `${size * 2}px`, height: `${size * 2}px`, left: `${g.X(g.now) - size}px`, top: `${g.bot - size * (sh === "sleep" ? 1.62 : 1.43)}px`, "--mf": MOODS[mood].c, "--me": MOODS[mood].ink, "--mg": "#fff" };
      for (const k in css) rider.style.setProperty(k, css[k]);
      const scan = $("scan"), sx = Math.max(g.x0, g.X(g.start));
      scan.style.cssText = `left:${sx}px;top:${g.top}px;height:${g.bot - g.top}px;--scan-w:${Math.max(0, g.X(g.now) - sx)}px`;
      scan.classList.toggle("go", g.X(g.now) - sx > 40);
      const ms = timeline?.minutes || [], best = Math.max(0, ...ms.map((m) => m.run || 0)), nc = catches().length;
      $("sum-line").textContent = ms.length
        ? `LONGEST UNBROKEN ${best} MIN · ${nc} CATCH${nc === 1 ? "" : "ES"}`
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
  const key = [mood, S.binauralWave, S.screenTempK, S.interceptCount, MOODS[mood]];
  if (!changed("mini", key)) return;
  const m = MOODS[mood];
  document.querySelectorAll("[data-mini]").forEach((box) => {
    box.innerHTML = `<svg class="tl" id="mini-${box.parentElement.id}"></svg>
      <div class="mini-l">${mascot(mood, 34, true)}<div><div class="mini-n">${esc(mood)}</div><div class="sub">${S.binauralWave} ${WAVES[S.binauralWave] || ""} Hz · ${S.screenTempK} K</div></div></div>
      <div class="mini-r"><span class="sub">${S.interceptCount} catch${S.interceptCount === 1 ? "" : "es"}</span><span class="mini-t">${clock(elapsed)}</span></div>`;
  });
  void m; drawAllTimelines();
}

// ── catalogue ─────────────────────────────────────────────────────────────────
function renderCatalogue() {
  if (!S) return;
  const mins = Object.fromEntries((history?.ranking || []).map((r) => [r.vibe, r.minutes]));
  const order = [...ORDER].sort((a, b) => (mins[b] || 0) - (mins[a] || 0) || ORDER.indexOf(a) - ORDER.indexOf(b));
  const html = order.map((name, i) => {
    const m = MOODS[name], now = name === mood;
    return `<button class="c${now ? " now" : ""}" data-mood="${esc(name)}" aria-pressed="${now}" aria-label="${esc(name)} mood">
      <div class="rank"><b>No.${i + 1}</b><span>${Math.round(mins[name] || 0)}${ORDER.length >= 6 ? "m" : ` MIN${i === 0 ? " / WK" : ""}`}</span></div>
      <div class="art">${mascot(name, 118, now)}</div>
      <div class="plate"><span class="name">${esc(name)}</span><span class="kana">${m.kana ? `${esc(m.kana)} · ` : ""}${GREEK[m.wave]}</span></div>${now ? '<span class="badge">NOW</span>' : ""}</button>`;
  }).join("");
  if (changed("cathtml", html)) $("catalogue").innerHTML = html;   // redrawing would restart the characters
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
// Code 128: bar and gap widths for each symbol value; 104 starts set B, 106 stops
const C128 = "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112".split(" ");
function code128(text) {
  const vals = [104, ...[...text].map((c) => c.charCodeAt(0) - 32)];
  vals.push(vals.reduce((sum, v, i) => sum + v * (i || 1), 0) % 103, 106);
  return vals.map((v) => C128[v]).join("");
}
const BC_PX = 2, BC_QUIET = 8;      // one module, and the blank between two prints
const bcCache = {};
// the gaps are painted black over a strip that is white up to the value and grey after it
function gapsFor(text) {
  if (bcCache[text]) return bcCache[text];
  let x = 0; const stops = [];
  [...code128(text)].forEach((w, i) => { const e = x + w * BC_PX; stops.push(`${i % 2 ? "#000" : "transparent"} ${x}px ${e}px`); x = e; });
  const end = x + BC_QUIET * BC_PX; stops.push(`#000 ${x}px ${end}px`);
  return (bcCache[text] = { image: `linear-gradient(90deg, ${stops.join(", ")})`, width: `${end}px` });
}
// a volume strip is the barcode of its own value, with the value printed on the handle
function printRange(input) {
  const text = `${input.value}%`, box = input.parentElement.style, g = gapsFor(text);
  box.setProperty("--v", input.value / 100); box.setProperty("--gaps", g.image); box.setProperty("--gaps-w", g.width);
  input.setAttribute("aria-valuetext", text);
  const out = $(`${input.id}-o`); if (out) out.textContent = text;
}
function setRange(input, v) {
  if (document.activeElement === input) return;
  input.value = Math.round(v * 100);
  printRange(input);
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
  setToggle($("k-pause"), S.paused); $("k-pause").classList.toggle("on", S.paused);
  $("k-pause").textContent = S.paused ? "RESUME" : "PAUSE";
  document.body.classList.toggle("paused", !!S.paused);
  $("k-local").textContent = `LOCAL: ${S.localMusic ? "ON" : "OFF"}`; $("k-local").classList.toggle("on", S.localMusic);
  setToggle($("k-local"), S.localMusic);
}
let volTimer = 0;
document.querySelectorAll("input[data-vol]").forEach((i) => i.addEventListener("input", () => {
  printRange(i);
  // keep the twin slider on the other tab in step
  document.querySelectorAll(`input[data-vol="${i.dataset.vol}"]`).forEach((o) => {
    if (o !== i) { o.value = i.value; printRange(o); }
  });
  clearTimeout(volTimer);
  volTimer = setTimeout(() => {
    const v = i.value / 100, k = i.dataset.vol;
    api("set_volume", k === "music" ? v : null, k === "binaural" ? v : null, k === "ambient" ? v : null);
  }, 120);
}));
$("k-mute").addEventListener("click", () => api("set_mute", !S.muted));
$("k-pause").addEventListener("click", () => api("set_paused", !S.paused));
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
  const watching = [...(S.watching?.apps || []), ...(S.watching?.sites || [])].filter((p) => !evs.some((e) => e.process.toLowerCase() === p.toLowerCase()));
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
  const days = history?.streak || 0;
  $("wk-total").textContent = `${total} MIN${days > 1 ? ` · ${days} DAYS IN A ROW` : ""}`;
  svg.innerHTML = "";
  if (!total) { const t = el("text", { x: 0, y: 20, fill: "#b6b6b6", "font-family": "Red Hat Mono", "font-size": 12 }, svg); t.textContent = "No sessions yet this week."; return; }
  const max = Math.max(...rank.map((r) => r.minutes)), bw = (W - 30) / ORDER.length - 10;
  for (let x = 0; x < 12; x += 4) el("rect", { x, y: 10, width: x === 4 ? 1 : 2, height: H - 10, fill: "#fff" }, svg);
  ORDER.forEach((name, i) => {
    const r = rank.find((q) => q.vibe === name) || { minutes: 0 };
    const h = Math.max(2, (r.minutes / max) * (H - 30)), x = 20 + i * (bw + 10), y = H - h;
    el("rect", { x, y, width: bw, height: h, fill: name === mood ? MOODS[name].c : "#fff" }, svg);
    const t = el("text", { x, y: y - 5, fill: "#fff", "font-family": "Red Hat Mono", "font-size": 12 }, svg);
    t.textContent = name.slice(0, ORDER.length > 6 ? 2 : 3).toUpperCase();
  });
}
new ResizeObserver(() => { renderWeek(); renderLogDays(); }).observe($("wk-chart"));

// ── moods tab (editor) ────────────────────────────────────────────────────────
// The form edits a draft; nothing changes until Save. State pushes never touch
// the draft, so typing is never interrupted.
const SWATCHES = ["#5f8bff", "#33c29a", "#ff7eb6", "#ff6a3d", "#9a7bff", "#2ec5e8", "#7ad151", "#e05cff", "#ff8f6b", "#4fd1c5", "#c7a6ff", "#f2f2f2"];
const SHAPE_NAME = { focus: "Round", chill: "Puddle", happy: "Star", stress: "Kettle", sleep: "Moon" };
const EDITABLE = ["name", "colour", "shape", "kana", "note", "wave", "wallpaper", "accent", "dark", "warmth",
  "theme_family", "icon_theme", "cursor_theme", "text_scale", "animations", "event_sounds", "brightness", "tidy", "silence"];
const NULLABLE = new Set(["accent", "theme_family", "icon_theme", "cursor_theme", "text_scale", "animations", "event_sounds", "brightness"]);
let deskOpts = null;    // list_desktop_options(): installed icon and cursor themes
// [field, label, help, options as [value, text]]; value "" = keep yours
const EXTRAS = () => [
  ["theme_family", "Theme family", "Mint-Y or the newer Mint-L", [["Mint-Y", "Mint-Y"], ["Mint-L", "Mint-L"]]],
  ["icon_theme", "Icons", "Icon theme", (deskOpts?.icons || []).map((n) => [n, n])],
  ["cursor_theme", "Cursor", "Pointer theme", (deskOpts?.cursors || []).map((n) => [n, n])],
  ["text_scale", "Text size", "Size of all desktop text", [0.9, 1, 1.1, 1.25, 1.5].map((v) => [v, `${Math.round(v * 100)}%`])],
  ["animations", "Animations", "Window and menu effects", [[true, "On"], [false, "Off"]]],
  ["event_sounds", "System sounds", "Clicks and alerts", [[true, "On"], [false, "Off"]]],
  ["tidy", "Window tidy", "When the mood starts; windows come back when it ends", [["minimise", "Minimise rest"], ["workspace", "New workspace"]]],
  ["silence", "Other apps' sound", "Muted while the mood is on; Spotify and calls stay", [[true, "Mute"]]],
  ["brightness", "Screen brightness", deskOpts && !deskOpts.backlight ? "No backlight found on this computer" : "Share of your own brightness", [0.9, 0.8, 0.7, 0.6, 0.5].map((v) => [v, `${Math.round(v * 100)}% of yours`])],
];
let meta = null;        // list_moods(): limits and choices
let edit = null;        // { original: name or "" for a new mood, base: saved values, draft }
let delArmed = 0;
const wpUrls = {};      // wallpaper path -> file:// url for thumbnails

function hls2hex(h, l, s) {
  const f = (n) => { const k = (n + h * 12) % 12, a = s * Math.min(l, 1 - l); return l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)); };
  return "#" + [f(0), f(8), f(4)].map((v) => Math.round(Math.max(0, Math.min(1, v)) * 255).toString(16).padStart(2, "0")).join("");
}
function hexHls(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
  if (!d) return [0, l, 0];
  const s = d / (1 - Math.abs(2 * l - 1));
  const h = mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h / 6, l, s];
}
// same rule as moods.derive_palette, for the live preview
function derive(hex) {
  let [h, , s] = hexHls(hex); if (s > 0.05) s = Math.max(s, 0.35);
  return { c: hex, p: hls2hex(h, 0.92, Math.min(1, s)), ink: hls2hex(h, 0.13, Math.min(0.6, s)), sub: hls2hex(h, 0.36, Math.min(0.45, s)) };
}
function isYellow(hex) { const [h, l, s] = hexHls(hex); return h * 360 >= 42 && h * 360 <= 68 && s > 0.45 && l > 0.3 && l < 0.85; }
function draftLook() {
  const d = edit.draft, b = edit.base;
  return d.colour === b.colour && b.p ? { c: b.c, p: b.p, ink: b.ink, sub: b.sub } : derive(d.colour);
}
const pick = (m) => Object.fromEntries(EDITABLE.map((k) => [k, m[k] ?? (NULLABLE.has(k) ? null : "")]));
const dirty = () => edit && (!edit.original || JSON.stringify(pick(edit.draft)) !== JSON.stringify(pick(edit.base)));

async function loadDeskOpts() {
  const r = await api("list_desktop_options");
  if (r?.ok) { deskOpts = r; renderEditor(); }
}
function renderExtras() {
  const d = edit.draft;
  if (document.activeElement?.closest?.("#m-extras")) return;   // don't redraw an open select
  $("m-extras").innerHTML = EXTRAS().map(([k, label, help, opts]) => {
    const cur = k === "tidy" ? (d.tidy && d.tidy !== "off" ? d.tidy : "") : k === "silence" ? d.silence || "" : d[k] ?? "";
    const list = opts.some(([v]) => String(v) === String(cur)) || cur === "" ? opts : [...opts, [cur, `${cur} (not installed)`]];
    const off = k === "brightness" && deskOpts && !deskOpts.backlight;
    return `<div class="set${cur === "" ? "" : " on"}"><div><div class="lbl-l">${label}</div><div class="sub">${esc(help)}</div></div>
      <select class="sel" data-extra="${k}" aria-label="${label}"${off ? " disabled" : ""}><option value="">${k === "tidy" ? "Leave as is" : "Keep yours"}</option>${list.map(([v, t]) => `<option value="${esc(JSON.stringify(v))}"${String(v) === String(cur) ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></div>`;
  }).join("");
}

async function loadMeta() {
  const r = await api("list_moods");
  if (r?.ok) { meta = r; for (const w of r.wallpapers) wpUrls[w.file] = w.url; renderMoodList(true); renderEditor(); }
}
function selectMood(name) {
  const m = MOODS[name]; if (!m) return;
  edit = { original: name, base: { ...m }, draft: { ...m } };
  delArmed = 0; renderMoodList(true); renderEditor();
}
function newMood() {
  if (!meta || ORDER.length >= meta.max) return;
  const src = MOODS[mood];
  let name = "New mood", n = 2;
  while (ORDER.some((o) => o.toLowerCase() === name.toLowerCase())) name = `New mood ${n++}`;
  const draft = { ...src, name, kana: "", note: "", preset: null };
  edit = { original: "", base: { ...src, name: "" }, draft };
  delArmed = 0; renderMoodList(true); renderEditor();
  $("m-name").focus(); $("m-name").select();
}

function renderMoodList(force = false) {
  if (!S || !ORDER.length) return;
  if (!edit || (edit.original && !MOODS[edit.original])) { if (MOODS[mood]) { edit = null; selectMood(mood); } return; }
  if (!force && !changed("mlist", [S.moods, mood])) return;
  // a saved mood that changed elsewhere (and isn't being edited) follows the new values
  if (edit.original && !dirty() && JSON.stringify(MOODS[edit.original]) !== JSON.stringify(edit.base)) {
    edit.base = { ...MOODS[edit.original] }; edit.draft = { ...edit.base }; renderEditor();
  }
  const max = meta?.max ?? 8;
  $("m-count").textContent = `${ORDER.length} / ${max}`;
  const locked = dirty();
  const rows = ORDER.map((name, i) => {
    const sel = edit.original === name, now = name === mood;
    return `<button type="button" class="mrow${sel ? " sel" : ""}${now ? " now" : ""}" data-medit="${esc(name)}" aria-pressed="${sel}"${locked && !sel ? " disabled" : ""}>
      <span class="bn">No.${i + 1}</span>${mascot(name, 30, now)}<b>${esc(name)}</b>${now ? '<span class="tag">NOW</span>' : ""}</button>`;
  });
  if (!edit.original) rows.push(`<button type="button" class="mrow sel" aria-pressed="true"><span class="bn">No.${ORDER.length + 1}</span>${mascotSvg(edit.draft.shape, 30, null)}<b>${esc(edit.draft.name || "New mood")}</b><span class="tag">NEW</span></button>`);
  $("m-list").innerHTML = rows.join("");
  $("m-new").disabled = !meta || ORDER.length >= max || locked;
  $("m-side-note").textContent = locked ? "Save or undo your changes to pick another mood."
    : ORDER.length >= max ? `That's the most Vibe holds (${max}). Delete one to add another.` : "A new mood starts as a copy of the current one.";
}
$("m-list").addEventListener("click", (e) => {
  const b = e.target.closest("[data-medit]"); if (!b || b.disabled || b.dataset.medit === edit?.original) return;
  selectMood(b.dataset.medit);
});
$("m-new").addEventListener("click", newMood);

function renderEditor() {
  if (!edit) return;
  const d = edit.draft, look = draftLook(), isNew = !edit.original;
  $("m-title").textContent = isNew ? "NEW MOOD" : `No.${ORDER.indexOf(edit.original) + 1} · ${edit.original.toUpperCase()}`;
  for (const [id, k] of [["m-name", "name"], ["m-kana", "kana"]]) if (document.activeElement !== $(id)) $(id).value = d[k] || "";
  // the specimen card: this mood in its own colours, like its catalogue card
  const spec = $("m-spec");
  spec.style.cssText = `--mood:${look.c};--mood-p:${look.p};--mood-ink:${look.ink};--mood-sub:${look.sub}`;
  spec.innerHTML = `<div class="art">${mascotSvg(d.shape, 84, look)}</div><div><div class="plate"><span class="name">${esc(d.name || "—")}</span><span class="kana">${d.kana ? `${esc(d.kana)} · ` : ""}${GREEK[d.wave]}</span></div></div>`;
  $("m-shapes").innerHTML = (meta?.shapes || Object.keys(SHAPE_NAME)).map((sh) => `<button type="button" class="shp" data-shape="${sh}" aria-pressed="${sh === d.shape}" aria-label="${SHAPE_NAME[sh]}">${mascotSvg(sh, 40, sh === d.shape ? look : null)}<span>${SHAPE_NAME[sh].toUpperCase()}</span></button>`).join("");
  const sw = SWATCHES.includes(d.colour) ? SWATCHES : [...SWATCHES.slice(0, -1), d.colour];
  $("m-swatches").innerHTML = sw.map((c) => `<button type="button" class="sw" data-colour="${c}" style="--sw:${c}" aria-pressed="${c === d.colour}" aria-label="${c}"></button>`).join("")
    + `<label class="sw custom" title="Any colour"><input type="color" id="m-colour" value="${d.colour}" aria-label="Custom colour"><span>+</span></label>`;
  $("m-hex").textContent = d.colour.toUpperCase();
  const yellow = isYellow(d.colour);
  $("m-colour-note").textContent = yellow ? "That reads as yellow, which belongs to the Guardian. Pick another." : "Yellow is kept for the Guardian.";
  $("m-colour-note").classList.toggle("warn-t", yellow);
  renderMoodWallpapers();
  setToggle($("m-dark"), d.dark);
  $("m-accent").innerHTML = [`<option value="">Keep yours</option>`].concat((meta?.accents || []).map((a) => `<option${a === d.accent ? " selected" : ""}>${a}</option>`)).join("");
  $("m-theme-l").textContent = `${d.theme_family || "Mint"} ${THEME(d)}`.toUpperCase();
  renderExtras();
  if (document.activeElement !== $("m-warm")) $("m-warm").value = d.warmth;
  $("m-warm-o").textContent = d.warmth >= 6500 ? "no tint" : `${d.warmth} K`;
  $("m-waves").innerHTML = Object.entries(WAVES).map(([w, f]) => {
    let p = ""; for (let i = 0; i <= 40; i++) p += `${i ? "L" : "M"}${i * 2} ${(9 + 6 * Math.sin(i * f / 40 * 2)).toFixed(1)}`;
    return `<button type="button" class="seg" data-mwave="${w}" aria-pressed="${w === d.wave}"><svg width="60" height="18"><path d="${p}" stroke="currentColor" fill="none" stroke-width="1.2"/></svg><b>${w.toUpperCase()}</b><span>${f} Hz</span></button>`;
  }).join("");
  const slug = (d.name || "mood").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "mood";
  $("m-music").innerHTML = `Your own songs for this mood go in <b>~/.local/share/vibe/music/${esc(slug)}/</b>`;
  // actions
  const isDirty = dirty();
  $("m-dirty").textContent = isNew ? "NOT SAVED YET" : isDirty ? "UNSAVED CHANGES" : "SAVED";
  $("m-dirty").classList.toggle("on", isNew || isDirty);
  $("m-save").textContent = isNew ? "Add mood" : "Save";
  $("m-save").disabled = !isDirty || !d.name.trim() || yellow;
  $("m-revert").textContent = isNew ? "Cancel" : "Undo changes";
  $("m-revert").disabled = !isDirty && !isNew;
  $("m-use").disabled = isNew || edit.original === mood;
  $("m-reset").hidden = isNew || !d.preset;
  $("m-reset").textContent = d.preset ? `Reset to ${d.preset} preset` : "";
  $("m-del").disabled = isNew || ORDER.length <= 1;
  $("m-del").textContent = delArmed ? "Click again to delete" : "Delete";
}
function renderMoodWallpapers() {
  const d = edit.draft;
  const opts = (meta?.wallpapers || []).map((w) => ({ v: w.file, name: w.name, url: w.url }));
  const own = new Set([d.wallpaper, ...Object.values(MOODS).map((m) => m.wallpaper)].filter((w) => w && w.startsWith("/")));
  for (const m of Object.values(MOODS)) if (m.wallpaper && m.wpUrl) wpUrls[m.wallpaper] = m.wpUrl;
  for (const w of own) opts.push({ v: w, name: w.split("/").pop().replace(/\.[a-z]+$/i, ""), url: wpUrls[w] || "" });
  opts.push({ v: "", name: "Leave as is", url: "" });
  $("m-wps").innerHTML = opts.map((o) => `<button type="button" class="mwp" data-wp="${esc(o.v)}" aria-pressed="${o.v === (d.wallpaper || "")}" title="${esc(o.name)}"><span class="ph${o.url ? "" : " none"}"${o.url ? ` style="background-image:url('${esc(o.url)}')"` : ""}></span><span class="wn">${esc(o.name)}</span></button>`).join("");
}
function setDraft(k, v) { edit.draft[k] = v; delArmed = 0; renderEditor(); renderMoodList(true); }

$("m-form").addEventListener("input", (e) => {
  const t = e.target; if (!edit) return;
  if (t.id === "m-name") { edit.draft.name = t.value; renderEditor(); renderMoodList(true); }
  if (t.id === "m-kana") { edit.draft.kana = t.value; renderEditor(); renderMoodList(true); }
  if (t.id === "m-warm") { edit.draft.warmth = Number(t.value); renderEditor(); renderMoodList(true); }
  if (t.id === "m-colour") setDraft("colour", t.value.toLowerCase());
});
$("m-form").addEventListener("change", (e) => {
  const t = e.target;
  if (t.id === "m-accent") setDraft("accent", t.value || null);
  if (t.dataset.extra) { t.blur(); setDraft(t.dataset.extra, t.value === "" ? ({ tidy: "off", silence: false }[t.dataset.extra] ?? null) : JSON.parse(t.value)); }
});
$("m-form").addEventListener("click", (e) => {
  if (!edit) return;
  const sh = e.target.closest("[data-shape]"); if (sh) return setDraft("shape", sh.dataset.shape);
  const sw = e.target.closest("[data-colour]"); if (sw) return setDraft("colour", sw.dataset.colour);
  const wv = e.target.closest("[data-mwave]"); if (wv) return setDraft("wave", wv.dataset.mwave);
  const wp = e.target.closest("[data-wp]"); if (wp) return setDraft("wallpaper", wp.dataset.wp);
});
$("m-dark").addEventListener("click", () => edit && setDraft("dark", !edit.draft.dark));
$("m-pick").addEventListener("click", async () => {
  const r = await api("pick_wallpaper");
  if (r?.ok && r.wallpaper) { wpUrls[r.wallpaper] = r.url; setDraft("wallpaper", r.wallpaper); }
});
$("m-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!edit || $("m-save").disabled) return;
  const d = edit.draft, data = pick(d);
  data.name = d.name.trim();
  if (!edit.original) {
    data.preset = null;
    // a copy keeps the hand-tuned palette only while it keeps the colour
    if (d.colour === MOODS[mood]?.colour) Object.assign(data, { pale: d.pale, ink: d.ink, sub: d.sub });
  }
  const r = await api("save_mood", data, edit.original);
  if (!r?.ok) return;
  toast(edit.original ? `${r.mood.name} saved` : `${r.mood.name} added`);
  edit = { original: r.mood.name, base: { ...r.mood }, draft: { ...r.mood } };
  const s = await api("get_state"); if (s) applyState(s);
  renderMoodList(true); renderEditor();
});
$("m-revert").addEventListener("click", () => {
  if (!edit) return;
  if (!edit.original) { edit = null; selectMood(mood); return; }
  edit.draft = { ...edit.base }; renderEditor(); renderMoodList(true);
});
$("m-use").addEventListener("click", () => { if (edit?.original) api("set_vibe", edit.original); });
$("m-reset").addEventListener("click", async () => {
  if (!edit?.original) return;
  const r = await api("reset_mood", edit.original);
  if (!r?.ok) return;
  edit = { original: r.mood.name, base: { ...r.mood }, draft: { ...r.mood } };
  toast(`${r.mood.name} is back to the ${r.mood.preset} preset`);
  const s = await api("get_state"); if (s) applyState(s);
  renderEditor();
});
$("m-del").addEventListener("click", async () => {
  if (!edit?.original) return;
  if (!delArmed) { delArmed = setTimeout(() => { delArmed = 0; renderEditor(); }, 3000); renderEditor(); return; }
  clearTimeout(delArmed); delArmed = 0;
  const name = edit.original;
  const r = await api("delete_mood", name);
  if (!r?.ok) return;
  toast(`${name} deleted. Its history stays in the database.`);
  edit = null;
  const s = await api("get_state"); if (s) applyState(s);
  selectMood(mood);
});

// ── sound tab ─────────────────────────────────────────────────────────────────
function renderSoundTab() {
  const sp = S.spotify || {};
  const connected = !!sp.user;
  setToggle($("s-mute"), S.muted);
  if (changed("allow", [S.silenceAllow, S.moods])) renderAllow();
  setToggle($("s-local"), S.localMusic); setToggle($("s-ambon"), S.ambientEnabled); setToggle($("s-loop"), S.infiniteLoop); setToggle($("s-beat"), S.beatEnabled);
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
  if (!changed("pl", [maps, playlists?.length, S.localMusic, mood, !!sp.user, ORDER])) return;
  const none = S.localMusic ? "Local music" : "None, stays silent";
  $("s-playlists").innerHTML = ORDER.map((name) => {
    const cur = maps[name];
    const opts = [`<option value="">${none}</option>`]
      .concat((playlists || []).map((p) => `<option value="${esc(p.uri)}"${cur?.uri === p.uri ? " selected" : ""}>${esc(p.name)}${p.count != null ? ` · ${p.count}` : ""}</option>`));
    if (cur && !(playlists || []).some((p) => p.uri === cur.uri)) opts.push(`<option value="${esc(cur.uri)}" selected>${esc(cur.name)}</option>`);
    const src = cur ? "SPOTIFY" : S.localMusic ? "LOCAL" : "SILENT";
    return `<div class="prow${name === mood ? " now" : ""}">${mascot(name, 30, name === mood)}<span class="pm">${esc(name)}</span>
      <select class="sel" data-pl="${esc(name)}" aria-label="Playlist for ${esc(name)}"${sp.user ? "" : " disabled"}>${opts.join("")}</select>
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
$("s-beat").addEventListener("click", () => api("set_beat_enabled", !S.beatEnabled));
function renderAllow() {
  const quiet = ORDER.filter((n) => MOODS[n].silence);
  $("s-quiet").textContent = quiet.length ? `${quiet.join(", ").toUpperCase()} ${quiet.length === 1 ? "MUTES" : "MUTE"} OTHER APPS` : "NO MOOD MUTES APPS";
  $("s-allow").innerHTML = (S.silenceAllow || []).map((n) => `<span class="chip">${esc(n)}<button type="button" class="ib sm" data-unallow="${esc(n)}" aria-label="Remove ${esc(n)}"><svg width="12" height="12"><use href="#i-x"/></svg></button></span>`).join("");
}
$("s-allow").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-unallow]"); if (b && (await api("remove_silence_allow", b.dataset.unallow))?.ok) await pull();
});
$("s-allow-add").addEventListener("submit", async (e) => {
  e.preventDefault();
  const v = $("s-allow-in").value.trim(); if (!v) return;
  if ((await api("add_silence_allow", v))?.ok) { $("s-allow-in").value = ""; await pull(); }
});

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

// Whose list is on screen: "" is the shared one. Until you pick, it's the one in use now.
let watchPick = null, watchKind = "app";
const watchOwner = () => watchPick !== null && (!watchPick || MOODS[watchPick]) ? watchPick : MOODS[mood]?.watch_apps ? mood : "";
function renderWatch() {
  if (!S) return;
  const owner = watchOwner(), m = MOODS[owner], shared = !m?.watch_apps;
  const apps = shared ? S.blockedProcesses || [] : m.watch_apps, sites = shared ? S.blockedSites || [] : m.watch_sites || [];
  const today = history?.today || [];
  const until = S.unlockedUntil || {};
  const editable = !owner || !shared;
  $("g-watch-n").textContent = `${apps.length} APP${apps.length === 1 ? "" : "S"} · ${sites.length} SITE${sites.length === 1 ? "" : "S"}`;
  $("g-lists").innerHTML = ["", ...ORDER].map((n) => `<button type="button" class="chip" data-list="${esc(n)}" aria-pressed="${n === owner}">${esc(n || "Shared")}</button>`).join("");
  const users = ORDER.filter((n) => !MOODS[n].watch_apps);
  $("g-own").innerHTML = !owner ? `<span>${users.length === ORDER.length ? "Used by every mood" : users.length ? `Used by ${esc(users.join(", "))}` : "No mood uses this list"}</span>`
    : shared ? `<span>${esc(owner)} uses the shared list</span><button type="button" class="btn ghost sm" data-own="1">Give it its own</button>`
    : `<span>Only while ${esc(owner)} is on</span><button type="button" class="btn ghost sm" data-own="">Use the shared list</button>`;
  const row = (p, kind) => {
    const evs = today.filter((e) => e.process.toLowerCase() === p.toLowerCase() && (e.source || "app") === kind);
    const n = evs.filter((e) => CATCH.has(e.action)).length;
    const lastE = evs[evs.length - 1];
    const u = until[p.toLowerCase()];
    const st = u ? `UNLOCKED TO ${hhmm(u)}` : lastE ? `${ACTION[lastE.action] || lastE.action.toUpperCase()} ${hhmm(lastE.ts)}` : "WATCHING";
    const cls = u ? "" : n ? "hot" : "dim";
    return `<div class="wrow ${cls}"><span class="lamp${n ? " on" : ""}"></span><span>${esc(p)}${kind === "site" ? " <em>site</em>" : ""}</span><span class="cnt">${n}×</span><span class="st-c">${st}</span>
      ${editable ? `<button class="ib sm" data-unwatch="${esc(p)}" data-kind="${kind}" aria-label="Stop watching ${esc(p)}"><svg width="12" height="12"><use href="#i-x"/></svg></button>` : "<span></span>"}</div>`;
  };
  $("g-watch").innerHTML = [...apps.map((p) => row(p, "app")), ...sites.map((p) => row(p, "site"))].join("")
    || `<div class="sub">Nothing watched${editable ? ". Add an app or a site below" : ""}.</div>`;
  $("g-add").hidden = $("g-add-note").hidden = !editable;
  setToggle($("g-kind"), watchKind === "app");
  $("g-add-in").placeholder = watchKind === "app" ? "e.g. firefox" : "e.g. youtube";
  $("g-add-in").setAttribute("aria-label", watchKind === "app" ? "App to watch" : "Site to watch");
  $("g-add-note").textContent = watchKind === "app" ? "The app's process name." : "Caught when it's the open tab of a browser window, by the window's title.";
}
$("g-lists").addEventListener("click", (e) => { const b = e.target.closest("[data-list]"); if (b) { watchPick = b.dataset.list; renderWatch(); } });
$("g-own").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-own]"), owner = watchOwner(); if (!b || !owner) return;
  watchPick = owner;
  if ((await api("set_own_watch", owner, !!b.dataset.own))?.ok) await pull();
});
$("g-kind").addEventListener("click", () => { watchKind = watchKind === "app" ? "site" : "app"; renderWatch(); $("g-add-in").focus(); });
$("g-watch").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-unwatch]"); if (!b) return;
  if ((await api("remove_watch", b.dataset.unwatch, b.dataset.kind, watchOwner()))?.ok) await pull();
});
$("g-add").addEventListener("submit", async (e) => {
  e.preventDefault();
  const v = $("g-add-in").value.trim(); if (!v) return;
  const r = await api("add_watch", v, watchKind, watchOwner());
  if (r?.ok) { $("g-add-in").value = ""; toast(`Watching ${r.name}`); await pull(); }
});
async function pull() { const s = await api("get_state"); if (s) applyState(s); }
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
  if (changed("wps", [mood, S.moods])) {
    $("d-wps").innerHTML = ORDER.map((name) => {
      const m = MOODS[name], now = name === mood;
      const ph = m.wpUrl ? ` style="background-image:url('${esc(m.wpUrl)}')"` : "";
      return `<button class="wp${now ? " now" : ""}" data-mood="${esc(name)}" aria-pressed="${now}"><div class="ph${m.wpUrl ? "" : " none"}"${ph}></div>
        <div class="wpm">${mascot(name, 22, now)}<b>${esc(name)}</b><span>${esc(m.wpName)}</span></div><div class="sub">${m.theme_family || "Mint"} ${THEME(m)} · ${m.warmth >= 6500 ? "no tint" : `${m.warmth} K`}</div></button>`;
    }).join("");
  }
  const t = $("d-temp");
  if (document.activeElement !== t) t.value = S.screenTempK;
  $("d-temp-o").textContent = `${t.value} K`;
  setToggle($("d-dark"), S.darkMode); setToggle($("d-accent"), S.accentSync);
  setToggle($("d-ptint"), S.panelTint); setToggle($("d-btint"), S.browserTint && S.browserTintReady); $("d-btint").disabled = !S.browserTintReady;
  $("d-btint-sub").textContent = S.browserTintReady ? "Tabs and toolbar take the mood's colour" : "Needs a one-time setup: run ./install.sh --brave";
  setToggle($("d-wtint"), S.windowTint); setToggle($("d-ctint"), S.codeTint && S.codeTintReady); $("d-ctint").disabled = !S.codeTintReady;
  $("d-ctint-sub").textContent = S.codeTintReady ? "Title, side and status bars take the mood's colour" : "VS Code isn't installed";
  setToggle($("d-dnd"), S.dndEnabled); setToggle($("d-panel"), S.hidePanel);
}
$("d-wps").addEventListener("click", (e) => { const b = e.target.closest("[data-mood]"); if (b && b.dataset.mood !== mood) api("set_vibe", b.dataset.mood); });
$("d-temp").addEventListener("input", () => { $("d-temp-o").textContent = `${$("d-temp").value} K`; });
$("d-temp").addEventListener("change", () => api("set_temperature", Number($("d-temp").value)).then(() => setTimeout(loadChanges, 1500)));
$("d-dark").addEventListener("click", () => api("set_dark_mode", !S.darkMode).then(() => setTimeout(loadChanges, 1500)));
$("d-accent").addEventListener("click", () => api("set_accent_sync", !S.accentSync).then(() => setTimeout(loadChanges, 1500)));
$("d-ptint").addEventListener("click", () => api("set_panel_tint", !S.panelTint).then(() => setTimeout(loadChanges, 1500)));
$("d-btint").addEventListener("click", () => api("set_browser_tint", !S.browserTint).then(() => setTimeout(loadChanges, 1500)));
$("d-wtint").addEventListener("click", () => api("set_window_tint", !S.windowTint).then(() => setTimeout(loadChanges, 1500)));
$("d-ctint").addEventListener("click", () => api("set_code_tint", !S.codeTint).then(() => setTimeout(loadChanges, 1500)));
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
  "org.cinnamon.desktop.interface icon-theme": "Icons",
  "org.cinnamon.desktop.interface cursor-theme": "Cursor",
  "org.cinnamon.desktop.interface text-scaling-factor": "Text size",
  "org.cinnamon.desktop.interface enable-animations": "App animations",
  "org.cinnamon.desktop.wm.preferences num-workspaces": "Workspaces",
  "org.cinnamon desktop-effects": "Window effects",
  "org.cinnamon.desktop.sound event-sounds": "System sounds",
  "backlight percentage": "Brightness",
  "brave theme": "Brave colour", tint: "Mood colour", panel_tint: "Coloured panel", browser_tint: "Coloured Brave",
  "vscode colours": "VS Code colour", window_tint: "Coloured windows", code_tint: "Coloured VS Code",
  wallpaper: "Wallpaper", dark: "Dark mode", accent: "Accent", temperature: "Warmth", dnd: "Do Not Disturb", panel_autohide: "Panel auto-hide",
};
function pretty(key, v) {
  let s = String(v ?? "—").replace(/^'|'$/g, "").replace(/^uint32 /, "");
  if (key.endsWith("picture-uri") || key === "wallpaper") s = s.split("/").pop() || s;
  if (key.endsWith("display-notifications")) s = s === "true" ? "shown" : s === "false" ? "hidden" : s;
  if (key.endsWith("night-light-temperature") || key === "temperature") s = `${s} K`;
  if (key.endsWith("panels-autohide")) s = /true/.test(s) ? "on" : /intel|false/.test(s) ? "off" : s;
  if (key.endsWith("night-light-enabled") || /enable-animations|desktop-effects|event-sounds/.test(key)) s = s === "true" ? "on" : s === "false" ? "off" : s;
  if (key.endsWith("text-scaling-factor")) s = `${Math.round(Number(s) * 100)}%`;
  if (key === "backlight percentage") s = `${s}%`;
  if (key === "vscode colours") s = s.match(/titleBar\.activeBackground"\s*:\s*"(#[0-9a-f]{6})/i)?.[1] || "yours";
  if (key === "brave theme") s = s.match(/#[0-9a-f]{6}/i)?.[0] || "yours";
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

// ── flow tab ──────────────────────────────────────────────────────────────────
let flowLeft = 0;            // Pomodoro seconds left, counted down between pushes
let ruleKind = "time";
const TIDY_OPTS = [["off", "Leave as is"], ["minimise", "Minimise rest"], ["workspace", "New workspace"]];
const moodOptions = (cur) => ORDER.map((n) => `<option value="${esc(n)}"${n === cur ? " selected" : ""}>${esc(n)}</option>`).join("");
const ruleWhen = (r) => r.kind === "time" ? `${r.at}${r.days === "all" ? "" : ` ${r.days.toUpperCase()}`}` : `${r.app.toUpperCase()} IN FRONT`;

function drawPomo() {
  const f = S?.flow; if (!f) return;
  $("f-left").textContent = mmss(f.phase === "off" ? f.workMin * 60 : Math.max(0, flowLeft));
}
function renderFlow() {
  const f = S.flow; if (!f) return;
  flowLeft = f.leftS;
  const on = f.phase !== "off", brk = f.phase === "break" || f.phase === "long";
  const stopped = S.paused ? " The clock stops while Vibe is paused." : "";
  $("f-phase").textContent = !on ? "OFF" : brk ? (f.phase === "long" ? "LONG BREAK" : "BREAK") : `ROUND ${f.roundInSet} OF ${f.rounds}`;
  $("f-left").classList.toggle("idle", !on); $("f-left").classList.toggle("brk", brk);
  drawPomo();
  $("f-rounds").innerHTML = Array.from({ length: f.rounds }, (_, i) => {
    const n = i + 1, done = on && (n < f.roundInSet || (brk && n === f.roundInSet));
    return `<i class="${done ? "done" : on && n === f.roundInSet ? "now" : ""}"></i>`;
  }).join("");
  $("f-line").textContent = !on ? `${f.workMin} min of work, then ${f.breakMin} min in ${f.breakMood}.`
    : brk ? `Back to ${f.workMood} when the break ends.${stopped}` : `Working in ${f.workMood}.${stopped}`;
  $("f-start").textContent = on ? "Stop" : "Start";
  $("f-skip").disabled = !on; $("f-skip").textContent = brk ? "End break" : "Break now";
  $("f-work").textContent = `${f.workMin} min`; $("f-break").textContent = `${f.breakMin} min`;
  $("f-long").textContent = `${f.longMin} min`; $("f-rounds-n").textContent = `${f.rounds}`;
  $("f-long-sub").textContent = `After every ${f.rounds} rounds`;
  if (changed("fbmood", [ORDER, f.breakMood]) || !$("f-bmood").options.length) $("f-bmood").innerHTML = moodOptions(f.breakMood);

  setToggle($("f-away"), f.awayEnabled);
  $("f-away-min").textContent = `${f.awayMin} min`;
  $("f-away-st").textContent = S.paused && S.pauseReason === "away" ? "PAUSED: AWAY" : S.paused ? "PAUSED" : f.awayEnabled ? "WATCHING" : "OFF";

  if (changed("ftidy", [S.moods, mood, f.windows])) {
    const none = f.windows === "none";
    $("f-tidy-st").textContent = none ? "NEEDS X11 AND LIBWNCK" : "AT MOOD START";
    $("f-tidy").innerHTML = ORDER.map((n) => `<div class="trow">${mascot(n, 26, n === mood)}<span class="name">${esc(n)}</span>
      <select class="sel" data-tidy="${esc(n)}" aria-label="Window tidy for ${esc(n)}"${none ? " disabled" : ""}>${TIDY_OPTS.map(([v, t]) => `<option value="${v}"${(MOODS[n].tidy || "off") === v ? " selected" : ""}>${t}</option>`).join("")}</select></div>`).join("");
  }

  setToggle($("f-rules-on"), f.rulesEnabled);
  $("f-rules").classList.toggle("rules-off", !f.rulesEnabled);
  if (changed("frules", [f.rules, ORDER])) {
    $("f-rules").innerHTML = f.rules.map((r, i) => `<div class="rrow"><span class="when">${esc(ruleWhen(r))}</span><span class="name">${esc(r.mood)}</span>
      <button class="ib sm" data-unrule="${i}" aria-label="Remove rule ${esc(ruleWhen(r))}"><svg width="12" height="12"><use href="#i-x"/></svg></button></div>`).join("")
      || '<div class="sub">No rules yet. Add one above.</div>';
  }
  if (changed("frmood", [ORDER]) || !$("f-rmood").options.length) $("f-rmood").innerHTML = moodOptions(mood);
  const apps = [...new Set([f.frontApp, ...(S.blockedProcesses || []).map((p) => p.toLowerCase())].filter(Boolean))];
  if (changed("fapps", apps)) $("f-apps").innerHTML = apps.map((a) => `<option value="${esc(a)}">`).join("");
  $("f-front").textContent = [f.frontApp && `Last app in front: ${f.frontApp}`, f.lastRule && `Last rule: ${f.lastRule}`].filter(Boolean).join(" · ");
}
setInterval(() => {
  const f = S?.flow;
  if (!f || f.phase === "off" || S.paused) return;
  flowLeft -= 1; drawPomo();
}, 1000);

$("f-start").addEventListener("click", () => api("pomodoro", S.flow.phase === "off" ? "start" : "stop"));
$("f-skip").addEventListener("click", () => api("pomodoro", "skip"));
document.querySelectorAll("[data-fstep]").forEach((b) => b.addEventListener("click", () => {
  const k = b.dataset.fstep, f = S.flow;
  const cur = { pomo_work_min: f.workMin, pomo_break_min: f.breakMin, pomo_long_min: f.longMin, pomo_rounds: f.rounds, away_min: f.awayMin }[k];
  api("set_flow", k, cur + Number(b.dataset.d));
}));
$("f-bmood").addEventListener("change", (e) => api("set_flow", "pomo_break_mood", e.target.value));
$("f-away").addEventListener("click", () => api("set_flow", "away_enabled", !S.flow.awayEnabled));
$("f-rules-on").addEventListener("click", () => api("set_flow", "rules_enabled", !S.flow.rulesEnabled));
$("f-tidy").addEventListener("change", async (e) => {
  const t = e.target.closest("[data-tidy]"); if (!t) return;
  const r = await api("save_mood", { tidy: t.value }, t.dataset.tidy);
  if (r?.ok) toast(`${t.dataset.tidy}: ${TIDY_OPTS.find(([v]) => v === t.value)[1].toLowerCase()}`);
});
$("f-kind").addEventListener("click", (e) => {
  const b = e.target.closest("[data-k]"); if (!b) return;
  ruleKind = b.dataset.k;
  document.querySelectorAll("#f-kind .chip").forEach((c) => setToggle(c, c.dataset.k === ruleKind));
  document.querySelectorAll("#f-add .rkind").forEach((s) => { s.hidden = s.dataset.for !== ruleKind; });
});
$("f-add").addEventListener("submit", async (e) => {
  e.preventDefault();
  const rule = ruleKind === "time"
    ? { kind: "time", at: $("f-at").value, days: $("f-days").value, mood: $("f-rmood").value }
    : { kind: "app", app: $("f-app").value.trim(), mood: $("f-rmood").value };
  const r = await api("save_rules", [...S.flow.rules, rule]);
  if (r?.ok) { if (ruleKind === "app") $("f-app").value = ""; toast(`Rule added: ${ruleWhen(r.rules[r.rules.length - 1]).toLowerCase()} → ${rule.mood}`); }
});
$("f-rules").addEventListener("click", (e) => {
  const b = e.target.closest("[data-unrule]"); if (!b) return;
  api("save_rules", S.flow.rules.filter((_, i) => i !== Number(b.dataset.unrule)));
});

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
    const lab = el("text", { x, y: H - 8, fill: "#b6b6b6", "font-family": "Red Hat Mono", "font-size": 12 }, svg); lab.textContent = d.label;
    const t = el("text", { x, y: y - 6, fill: "#fff", "font-family": "Red Hat Mono", "font-size": 12 }, svg); t.textContent = Math.round(tot(d)) || "—";
  });
  const c = history.counts || {};
  $("l-counts").textContent = `CAUGHT ${(c.flagged || 0) + (c.killed || 0)} · CLOSED ${c.closed || 0} · UNLOCKED ${c.unlocked || 0}`;
  $("l-rank").innerHTML = (history.ranking || []).map((r, i) => `<button class="rk${r.vibe === mood ? " now" : ""}" data-mood="${esc(r.vibe)}"><span class="bn">No.${i + 1}</span>${mascot(r.vibe, 26, r.vibe === mood)}<b>${esc(r.vibe)}</b><span class="sub">${r.minutes} min</span></button>`).join("");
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
  $("u-first").hidden = connected;  // the steps are only needed until Spotify is connected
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

// control from anywhere: panel icon, shortcuts, notifications
function renderControl() {
  if (!changed("control", [S.trayEnabled, S.notifyKinds])) return;
  setToggle($("u-tray"), S.trayEnabled);
  document.querySelectorAll("#u-notify .chip").forEach((c) => setToggle(c, (S.notifyKinds || []).includes(c.dataset.n)));
}
let shortcutInfo = null;
function renderKeys() {
  if (!shortcutInfo?.ok) { $("u-keylist").innerHTML = `<div class="sub">${esc(shortcutInfo?.error || "")}</div>`; return; }
  setToggle($("u-keys"), shortcutInfo.enabled);
  $("u-prefix").innerHTML = shortcutInfo.prefixes.map((p) => `<option value="${p.id}"${p.id === shortcutInfo.prefix ? " selected" : ""}>${esc(p.label)}</option>`).join("");
  $("u-keylist").classList.toggle("off", !shortcutInfo.enabled);
  // one line per shortcut of theirs: "Also runs streamdeck stop: 1 2 3 4 5 0 V"
  const key = (label) => label.split("+").pop();
  const clash = {};
  for (const c of shortcutInfo.conflicts) (clash[c.theirs] ||= new Set()).add(key(c.label));
  const lines = Object.entries(clash).map(([t, ks]) => `<div class="clash">Also runs ${esc(t)}: ${esc([...ks].join(" "))}</div>`).join("");
  $("u-keylist").innerHTML = shortcutInfo.keys.map((k) => `<div class="k"><b>${esc(key(k.label))}</b><span>${esc(k.what === "Pause / resume" ? "Pause" : k.what === "Show Vibe" ? "Show" : k.what)}</span></div>`).join("") + lines;
  $("u-keylist").setAttribute("aria-label", shortcutInfo.keys.map((k) => `${k.label}: ${k.what}`).join(", "));
}
async function loadKeys() { shortcutInfo = await api("get_shortcuts"); renderKeys(); }
async function saveKeys(enabled, prefix) {
  const r = await api("set_shortcuts", enabled, prefix);
  if (r) { shortcutInfo = r; renderKeys(); if (!r.ok) toast(r.error || "Could not change the shortcuts", true); }
}
$("u-keys").addEventListener("click", () => saveKeys(!(shortcutInfo?.enabled), $("u-prefix").value));
$("u-prefix").addEventListener("change", () => saveKeys(!!shortcutInfo?.enabled, $("u-prefix").value));
$("u-tray").addEventListener("click", () => api("set_tray", !S.trayEnabled));
$("u-notify").addEventListener("click", (e) => {
  const c = e.target.closest("[data-n]"); if (!c) return;
  api("set_notify", c.dataset.n, !pressed(c));
});
$("u-notify-try").addEventListener("click", async () => {
  const r = await api("try_notification");
  const how = { sent: "Sent", panel: "Do Not Disturb is on: shown in the panel label", "dry-run": "Test mode: logged only", off: "Do Not Disturb is on and the panel icon is off", failed: "No notification service" };
  toast(how[r?.how] || "Could not send", !r?.ok);
});

// hooks: the user's scripts in ~/.config/vibe/hooks, run on mood start/end
function hookWhen(h) {
  if (!h.hook) return "";
  const m = Object.values(MOODS).find((x) => x.slug === h.target);
  const who = h.target === "any" ? "Any mood" : m ? m.name : `${h.target}?`;
  return `${who} ${h.event === "enter" ? "starts" : "ends"}`;
}
function hookLast(h, dry) {
  if (!h.hook) return { t: "ignored", c: "sub" };
  if (!h.executable) return { t: "not executable", c: "bad", tip: `chmod +x ${h.file}` };
  if (h.target !== "any" && !Object.values(MOODS).some((x) => x.slug === h.target)) return { t: "no mood by that name", c: "bad" };
  const r = h.last;
  if (!r) return { t: dry ? "test mode: not run" : "not run yet", c: "sub" };
  const at = new Date(r.started * 1000).toTimeString().slice(0, 5);
  if (r.status === "ok") return { t: `ok · ${r.seconds < 1 ? "<1" : Math.round(r.seconds)} s · ${at}`, c: "chg", tip: r.output };
  if (r.status === "failed") return { t: `exit ${r.code} · ${at}`, c: "bad", tip: r.output };
  if (r.status === "timeout") return { t: `stopped after ${Math.round(r.seconds)} s`, c: "bad", tip: r.output };
  if (r.status === "dry-run") return { t: "test mode: not run", c: "sub" };
  return { t: "could not start", c: "bad", tip: r.output };
}
async function loadHooks() {
  const r = await api("list_hooks");
  if (!r?.ok) return;
  $("u-hooks-dir").textContent = r.folder;
  const list = r.hooks || [];
  const live = list.filter((h) => h.hook);
  $("u-hooks").innerHTML = live.length
    ? `<div class="drow hk hd"><span>FILE</span><span>RUNS WHEN</span><span>LAST RUN</span></div>` + list.map((h) => {
      const l = hookLast(h, r.dryRun);
      return `<div class="drow hk"><span class="${h.hook ? "" : "sub"}">${esc(h.file)}</span><span class="sub">${esc(hookWhen(h))}</span><span class="${l.c}"${l.tip ? ` title="${esc(l.tip)}"` : ""}>${esc(l.t)}</span></div>`;
    }).join("")
    : '<div class="sub">No hooks yet. Put an executable named like <span class="val">focus-enter</span> or <span class="val">any-exit</span> in the folder; its README explains the rest.</div>';
}
$("u-hooks-open").addEventListener("click", async () => {
  const r = await api("open_hooks_folder");
  if (!r?.ok) toast("Could not open the folder");
});
