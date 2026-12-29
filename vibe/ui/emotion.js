// The feeling layer: weather, gaze, touch, dancing, and the mood-change moment.
// vibe.js calls feel.state() after each push, feel.data() after each history load,
// and Python calls vibeBeat() when the music hits.
(() => {
  const rider = $("rider"), field = $("field"), cv = $("weather"), cx = cv.getContext("2d");
  let feelTimer = 0, kickTimer = 0;
  const shape = () => shapeOf(mood), rnd = (a, b) => a + Math.random() * (b - a);
  const RING = '<circle class="ring" cx="65" cy="70" r="58"/>';
  function setFeel(f, ms) {
    rider.dataset.shape = shape();
    rider.innerHTML = RING + riderFace(shape(), f || (S.paused ? "asleep" : undefined), history?.streak || 0);
    clearTimeout(feelTimer); if (ms) feelTimer = setTimeout(() => setFeel(null), ms);
  }
  const KICKS = ["hop", "start", "p-focus", "p-chill", "p-happy", "p-stress", "p-sleep", "p-yawn"];
  const kick = (c, ms = 800) => { rider.classList.remove(...KICKS); void rider.getBoundingClientRect(); rider.classList.add(c); clearTimeout(kickTimer); kickTimer = setTimeout(() => rider.classList.remove(...KICKS), ms); };
  const mid = () => { const r = rider.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; };

  // every character watches the pointer
  addEventListener("pointermove", (e) => {
    document.querySelectorAll(".rider .gaze, .c .gaze").forEach((g) => {
      const r = g.closest("svg").getBoundingClientRect(), dx = e.clientX - r.x - r.width / 2, dy = e.clientY - r.y - r.height / 2, d = Math.hypot(dx, dy) || 1, k = Math.min(4.5, d / 40);
      g.setAttribute("transform", `translate(${(dx / d * k).toFixed(1)} ${(dy / d * k).toFixed(1)})`);
    });
  });

  function puffs(n, path, colour) {
    if (reduced) return;
    const [x, y] = mid();
    for (let i = 0; i < n; i++) {
      const p = document.createElement("div"); p.className = "puff"; p.style.cssText = `left:${x - 8}px;top:${y - 8}px`;
      p.innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16"><path d="${path}" fill="${colour(i)}"/></svg>`; document.body.append(p);
      const a = -Math.PI / 2 + rnd(-1.3, 1.3), v = rnd(60, 170);
      p.animate([{ transform: "scale(.3)", opacity: 1 }, { transform: `translate(${Math.cos(a) * v}px,${Math.sin(a) * v}px) scale(1.2) rotate(${rnd(-45, 45)}deg)`, opacity: 1, offset: .5 }, { transform: `translate(${Math.cos(a) * v * 1.2}px,${Math.sin(a) * v + 50}px)`, opacity: 0 }], { duration: rnd(1200, 1700), easing: "cubic-bezier(.2,.8,.4,1)" }).onfinish = () => p.remove();
    }
  }
  const HEART = "M12 21C5 15 2 11 2 7a5 5 0 0 1 10-1 5 5 0 0 1 10 1c0 4-3 8-10 14z", STAR = "M12 1l3 8 8 1-6 5 2 8-7-5-7 5 2-8-6-5 8-1z";
  let pokes = [];
  const R = {
    pet() {
      const t = performance.now(); pokes = pokes.filter((p) => t - p < 1800); pokes.push(t);
      if (pokes.length >= 5) { pokes = []; setFeel("dizzy", 2400); kick("p-focus"); return; }
      setFeel(shape() === "stress" ? "calm" : "joy", 1700); kick("p-" + shape(), 1300);
      puffs(6, HEART, (i) => (i % 2 ? "#fff" : MOODS[mood].c));
    },
    caught() { setFeel("startled", 2200); kick("start"); setTimeout(hide, 650); },
    proud() { setFeel("proud", 3200); kick("hop"); setTimeout(() => kick("hop"), 800); puffs(18, STAR, (i) => (i % 3 ? MOODS[mood].c : "#fff")); },
  };

  // a caught app: it hides behind the bars, peeks, and comes out once you're back
  let hideTimer = 0;
  function hide() {
    clearTimeout(hideTimer);
    if (reduced) return;
    const bars = document.querySelectorAll("#tl-big .mb:not(.off)").length;
    rider.classList.remove("peeking");
    if (bars >= 8) { field.style.setProperty("--hide", `${-Math.round(rider.clientWidth * .62)}px`); rider.classList.add("hiding"); } else rider.classList.add("crouch");
    setFeel("startled");
    const since = Date.now();
    hideTimer = setTimeout(function look() {
      rider.classList.add("peeking");
      if (!document.hasFocus() && Date.now() - since < 60000) { hideTimer = setTimeout(look, 1500); return; }
      hideTimer = setTimeout(() => { comeOut(); setFeel("calm", 1500); kick("hop"); }, 3000);
    }, 9000);
  }
  function comeOut() { clearTimeout(hideTimer); rider.classList.remove("hiding", "peeking", "crouch"); }
  const away = () => rider.classList.contains("hiding") || rider.classList.contains("crouch");

  // pick it up, throw it, or hold still to breathe together
  const toy = { x: 0, y: 0, vx: 0, vy: 0, r: 0, s: 0, sv: 0, held: false, low: false };
  let grab = null, holdTimer = 0, holding = false, calm = 0;
  rider.addEventListener("pointerdown", (e) => {
    try { rider.setPointerCapture(e.pointerId); } catch { /* synthetic */ }
    if (away()) { comeOut(); setFeel(null); }
    grab = { x: e.clientX - toy.x, y: e.clientY - toy.y, sx: e.clientX, sy: e.clientY, lx: e.clientX, ly: e.clientY, moved: false };
    holdTimer = setTimeout(() => { if (grab && !grab.moved) startHold(); }, 450);
  });
  rider.addEventListener("pointermove", (e) => {
    if (!grab) return;
    if (holding) {      // a real move after a long press picks it up after all
      if (Math.hypot(e.clientX - grab.sx, e.clientY - grab.sy) < 14) return;
      endHold();
    }
    if (!grab.moved && Math.hypot(e.clientX - grab.sx, e.clientY - grab.sy) < 6) return;
    if (!grab.moved) { grab.moved = true; toy.held = true; toy.low = false; wakeToy(); clearTimeout(holdTimer); rider.classList.add("held"); setFeel("startled"); }
    toy.vx = e.clientX - grab.lx; toy.vy = e.clientY - grab.ly; grab.lx = e.clientX; grab.ly = e.clientY;
    toy.x = e.clientX - grab.x; toy.y = e.clientY - grab.y;
  });
  const drop = () => {
    if (!grab) return; clearTimeout(holdTimer);
    if (holding) endHold(); else if (grab.moved) { toy.held = false; toy.low = toy.y > 0; rider.classList.remove("held"); setFeel(Math.hypot(toy.vx, toy.vy) > 14 ? "dizzy" : "joy", 1800); } else R.pet();
    grab = null;
  };
  rider.addEventListener("pointerup", drop); rider.addEventListener("pointercancel", drop);
  function startHold() {
    holding = true; setFeel("dreamy"); rider.classList.add("hold");
    calm = setTimeout(() => { if (shape() === "stress") rider.querySelector(".act").style.setProperty("--mf", "#ffb59c"); }, 1500);
  }
  function endHold() { holding = false; clearTimeout(calm); rider.classList.remove("hold"); setFeel("calm", 2600); }
  let steppedAt = 0;
  function physics(t) {
    // 60 steps a second whatever the frame rate, so a slow frame doesn't slow the fall
    const steps = Math.min(12, Math.floor((t - steppedAt) / (1000 / 60) + .1));
    if (steps > 0) { steppedAt = t; for (let i = 0; i < steps; i++) stepToy(); }
    rider.style.translate = `${toy.x.toFixed(1)}px ${toy.y.toFixed(1)}px`; rider.style.rotate = `${toy.r.toFixed(1)}deg`; rider.style.scale = `${(1 - toy.s * .55).toFixed(3)} ${(1 + toy.s).toFixed(3)}`;
    // at rest there is nothing to work out until the next grab
    moving = toy.held || !!toy.x || !!toy.y || Math.abs(toy.vx) > .1 || Math.abs(toy.vy) > .1 || Math.abs(toy.r) > .1 || !!toy.s;
    rider.classList.toggle("loose", moving);     // its idle motion rests until it is home
    if (moving) requestAnimationFrame(physics);
  }
  function stepToy() {
    const fast = Math.abs(toy.vy) - Math.abs(toy.vx);
    let pull = Math.max(-.2, Math.min(.3, fast * .012));                 // it stretches the way it flies
    if (toy.held) {
      if (toy.y > 0) pull = Math.min(.5, Math.max(0, pull) + toy.y / 420);  // pulled down, it is on elastic
      toy.vx *= .86; toy.vy *= .86;                                       // a hand that stops, stops it
    } else if (shape() === "sleep") {                                     // on a thread: swings back
      toy.vx = (toy.vx - toy.x * .03) * .95; toy.vy = (toy.vy - toy.y * .03) * .95;
      toy.x += toy.vx; toy.y += toy.vy;
    } else {
      if (toy.low) toy.vy -= Math.max(3, toy.y * .05); else toy.vy += 1.1;  // let go from below: the elastic snaps it up
      toy.vx = (toy.vx - toy.x * .012) * .96;
      toy.x += toy.vx; toy.y += toy.vy;
      if (toy.low && toy.y <= 0) { toy.low = false; toy.vy = Math.max(-13, toy.vy); }
      else if (!toy.low && toy.y > 0) {                                   // lands, and squashes as hard as it fell
        if (toy.vy > 2.5) toy.sv = -Math.min(.16, toy.vy * .011);
        toy.y = 0; toy.vy = toy.vy > 2.5 ? -toy.vy * .55 : 0;
      }
    }
    if (!toy.held) {
      if (Math.abs(toy.x) < .3 && Math.abs(toy.vx) < .3) { toy.x = 0; toy.vx = 0; }
      if (Math.abs(toy.y) < .3 && Math.abs(toy.vy) < .3) { toy.y = 0; toy.vy = 0; }
    }
    toy.sv = (toy.sv + (pull - toy.s) * .16) * .74; toy.s += toy.sv;
    if (!toy.held && Math.abs(toy.s) < .004 && Math.abs(toy.sv) < .004) toy.s = toy.sv = 0;
    toy.r += ((toy.held || toy.y < -2 ? Math.max(-28, Math.min(28, toy.vx * 1.6)) : 0) - toy.r) * .2;
  }
  let moving = false;
  function wakeToy() { if (!moving && !reduced) { moving = true; steppedAt = performance.now(); requestAnimationFrame(physics); } }

  // the bars lift under the pointer and tell you which minute they are
  const peek = document.createElement("div"); peek.className = "peek"; field.append(peek);
  const P = { x: -999, y: -999 };
  field.addEventListener("pointermove", (e) => {
    const f = field.getBoundingClientRect(); P.x = e.clientX - f.x; P.y = e.clientY - f.y;
    let best = null, bd = 12;
    const bars = [...document.querySelectorAll("#tl-big .mb")];
    for (const b of bars) {
      const c = +b.dataset.x, d = Math.abs(c - P.x);
      b.style.transform = d < 70 && !grab ? `scaleY(${(1 + .1 * (1 - d / 70) ** 2).toFixed(3)})` : "";
      if (d < bd) { bd = d; best = b; }
    }
    const over = best && !grab && !e.target.closest(".rider, .field-r");
    peek.classList.toggle("on", !!over);
    if (over) { peek.textContent = `${hhmm(+best.dataset.t)}  ${best.dataset.say}`; peek.style.left = Math.max(90, P.x) + "px"; peek.style.top = 44 + "px"; }
  });
  field.addEventListener("pointerleave", () => { P.x = P.y = -999; peek.classList.remove("on"); document.querySelectorAll("#tl-big .mb").forEach((b) => (b.style.transform = "")); });

  // sleeping cards wake in colour
  $("catalogue").addEventListener("pointerover", (e) => wake(e, true)); $("catalogue").addEventListener("pointerout", (e) => wake(e, false));
  function wake(e, on) {
    const c = e.target.closest(".c"); if (!c || !MOODS[c.dataset.mood] || c.classList.contains("now") || c.contains(e.relatedTarget)) return;
    const s = c.querySelector(".art svg"), m = MOODS[c.dataset.mood];
    s.classList.toggle("go", on && !reduced);
    s.style.setProperty("--mf", on ? m.c : "url(#dot)"); s.style.setProperty("--me", on ? m.ink : "#fff"); s.style.setProperty("--mg", on ? "#fff" : "#000");
  }

  // mood change
  const M = document.createElement("div"); M.id = "moment"; document.body.append(M);
  let from = [innerWidth / 2, innerHeight / 2], busy = 0;
  $("catalogue").addEventListener("pointerdown", (e) => { from = [e.clientX, e.clientY]; }, true);
  const ARM = '<g class="arm"><path d="M112 82 Q130 70 134 46" stroke="#fff" stroke-width="13" fill="none" stroke-linecap="round"/><path d="M112 82 Q130 70 134 46" style="stroke:var(--mf)" stroke-width="7" fill="none" stroke-linecap="round"/></g>';
  function moment(name, old) {
    if (reduced) return;
    const m = MOODS[name], id = ++busy;
    M.className = ""; M.style.cssText = `--mc:${m.c};--mi:${m.ink};--mx:${from[0]}px;--my:${from[1]}px`;
    const bye = old ? `<svg viewBox="0 0 130 130" class="bye" style="--mf:${old.c};--me:${old.ink};--mg:#fff">${ARM}${faceSvg(old.shape, "joy")}</svg>` : "";
    M.innerHTML = `${bye}<svg viewBox="0 0 130 130" class="hi go" style="--mf:${m.p};--me:${m.ink};--mg:#fff">${faceSvg(m.shape)}</svg><b>${esc(name)}</b>`;
    void M.offsetWidth; M.className = "in";
    setTimeout(() => {
      if (id !== busy) return; const [x, y] = mid(); M.style.setProperty("--ox", x + "px"); M.style.setProperty("--oy", y + "px");
      if (!rider.clientWidth) { M.style.setProperty("--ox", "50vw"); M.style.setProperty("--oy", "0px"); }
      M.style.transition = "none"; M.style.clipPath = `circle(150% at ${x}px ${y}px)`; void M.offsetWidth; M.style.transition = ""; M.style.clipPath = ""; M.className = "out";
      setTimeout(() => id === busy && kick("hop"), 420);
      setTimeout(() => { if (id === busy) M.innerHTML = ""; }, 600);   // or it goes on moving unseen
    }, 1500);
  }
  let oldLook = null, proudAt = 0, streak = null;
  feel = {
    state(before, s) {
      const m = MOODS[s.currentVibe], switched = before && before.currentVibe !== s.currentVibe;
      if (switched) {
        moment(s.currentVibe, oldLook); from = [innerWidth / 2, innerHeight / 2];
        parts = []; Object.assign(toy, { x: 0, y: 0, vx: 0, vy: 0, r: 0, s: 0, sv: 0, low: false }); rider.style.translate = rider.style.rotate = rider.style.scale = "none"; comeOut(); setFeel(null);
      }
      oldLook = m && { ...m };
      if (before && s.interceptCount > before.interceptCount && !s.paused) R.caught();
      if (before && before.paused !== s.paused) { comeOut(); setFeel(null); if (!s.paused) { setFeel("joy", 1800); kick("hop"); } }
      rider.classList.toggle("go", !s.paused && !reduced);
    },
    data(mins) {
      const days = history?.streak || 0;
      if (days !== streak) {
        const won = streak !== null && days > streak && WEAR.find(([n]) => n === days);
        streak = days; setFeel(null);
        if (won) { R.proud(); toast(`${days} days in a row: ${mood} gets ${won[1] === "headphones" ? "headphones" : `a ${won[1]}`}`); }
      }
      // every 25 unbroken minutes, once, and only as they happen
      const m = mins[mins.length - 1];
      if (m && m.run && m.run % 25 === 0 && m.t !== proudAt && Date.now() / 1000 - m.t < 180 && !S.paused) { proudAt = m.t; if (!away()) R.proud(); }
    },
  };

  // it dances the way its shape would: one step per beat, sides alternating
  const STEPS = {
    focus: (k, d) => [{ transform: `translateX(${d * 7 * k}px) rotate(${d * 13 * k}deg)` }],
    chill: (k, d) => [{ transform: `scale(${1 + .16 * k}, ${1 - .2 * k}) skewX(${d * 5 * k}deg)` }, { transform: `scale(${1 - .06 * k}, ${1 + .08 * k}) skewX(${-d * 3 * k}deg)` }],
    happy: (k, d) => [{ transform: `translateY(${-20 * k}px) rotate(${d * 16 * k}deg)` }],
    stress: (k, d) => [{ transform: `translateX(${d * 5 * k}px) scale(${1 + .09 * k}, ${1 - .13 * k})` }, { transform: `translateX(${-d * 4 * k}px)` }],
    sleep: (k, d) => [{ transform: `rotate(${d * 5 * k}deg)` }],
  };
  let side = 1, danceTimer = 0, step = null;
  window.vibeBeat = (strength) => {
    if (reduced || !S || S.paused || document.hidden || currentTab !== "session" || grab || moving || away() || KICKS.some((c) => rider.classList.contains(c))) return;
    const g = rider.querySelector(".breathe"); if (!g) return;
    side = -side; rider.classList.add("dancing");
    clearTimeout(danceTimer); danceTimer = setTimeout(() => rider.classList.remove("dancing"), 1800);
    step?.cancel();
    step = g.animate([{ transform: "none" }, ...(STEPS[shape()] || STEPS.focus)(.55 + .45 * strength, side), { transform: "none" }], { duration: 400, easing: "cubic-bezier(.2, .8, .3, 1)" });
  };

  // late at night it yawns, unless sleeping is its job
  function yawn() {
    const h = new Date().getHours();
    const idle = S && !S.paused && shape() !== "sleep" && !grab && !away() && !document.hidden && !rider.classList.contains("dancing");
    if ((h >= 23 || h < 5) && idle) { setFeel("yawn", 2600); kick("p-yawn", 2600); }
    setTimeout(yawn, rnd(40000, 90000));
  }
  setTimeout(yawn, 12000);

  // weather, and it notices you
  let parts = [], pops = [];
  const KINDS = {
    focus: { n: 110, make: (w, h) => ({ x: rnd(0, w), y: rnd(-h, h), v: rnd(3, 6), l: rnd(8, 22) }), draw(p, w, h) { // it doesn't rain on your pointer
      if (!(Math.abs(p.x - P.x) < 46 && p.y > P.y - 26)) { cx.globalAlpha = .5; cx.fillRect(p.x, p.y, 1.3, p.l); } p.y += p.v * 2; if (p.y > h) { p.y = -p.l; p.x = rnd(0, w); } } },
    chill: { n: 26, make: (w, h) => ({ x: rnd(0, w), y: rnd(0, h), r: rnd(5, 26), s: rnd(0, 9) }), draw(p, w, h, t) { // bubbles pop
      const x = p.x + Math.sin(t / 1800 + p.s) * 14; if (Math.hypot(x - P.x, p.y - P.y) < p.r + 4) { pops.push({ x, y: p.y, r: p.r, a: 1 }); p.y = h + 30; p.x = rnd(0, w); return; }
      cx.globalAlpha = .2; cx.beginPath(); cx.arc(x, p.y, p.r, 0, 7); cx.fill(); cx.globalAlpha = .5; cx.lineWidth = 1; cx.stroke(); p.y -= .5; if (p.y < -30) p.y = h + 30; },
      after() { for (const q of pops) { cx.globalAlpha = q.a; cx.lineWidth = 2; for (let i = 0; i < 8; i++) { const a = i * Math.PI / 4; cx.beginPath(); cx.moveTo(q.x + Math.cos(a) * q.r, q.y + Math.sin(a) * q.r); cx.lineTo(q.x + Math.cos(a) * (q.r + 7), q.y + Math.sin(a) * (q.r + 7)); cx.stroke(); } q.r += 2.4; q.a -= .12; } pops = pops.filter((q) => q.a > 0); } },
    happy: { n: 60, make: (w, h) => ({ x: rnd(0, w), y: rnd(-h, h), v: rnd(.5, 1.3), a: rnd(0, 6), w: rnd(4, 9), px: 0, py: 0 }), draw(p, w, h, t) { push(p, 80, 2.4); cx.globalAlpha = .85; cx.save(); cx.translate(p.x + Math.sin(t / 700 + p.a) * 12, p.y); cx.rotate(t / 900 + p.a); cx.fillStyle = p.a > 3 ? "#fff" : MOODS[mood].c; cx.fillRect(-p.w / 2, -2, p.w, 4); cx.restore(); p.y += p.v * 2; if (p.y > h + 8) { p.y = -8; p.x = rnd(0, w); } } },
    stress: { n: 70, make: (w, h) => ({ x: rnd(0, w), y: rnd(0, h), v: rnd(.6, 2), r: rnd(1, 2.8), s: rnd(0, 9), px: 0, py: 0 }), draw(p, w, h, t) { push(p, 70, 2); cx.globalAlpha = Math.max(0, p.y / h); cx.beginPath(); cx.arc(p.x + Math.sin(t / 400 + p.s) * 5, p.y, p.r, 0, 7); cx.fill(); p.y -= p.v * 2; if (p.y < 0) { p.y = h; p.x = rnd(0, w); } } },
    sleep: { n: 110, make: (w, h) => ({ x: rnd(0, w), y: rnd(0, h), r: rnd(.7, 2.1), s: rnd(0, 9) }), draw(p, w, h, t) { // draw your own constellation
      const d = Math.hypot(p.x - P.x, p.y - P.y); if (d < 120) { cx.globalAlpha = (1 - d / 120) * .8; cx.lineWidth = 1; cx.beginPath(); cx.moveTo(P.x, P.y); cx.lineTo(p.x, p.y); cx.stroke(); }
      cx.globalAlpha = d < 120 ? 1 : .3 + .6 * Math.abs(Math.sin(t / 1500 + p.s)); cx.fillStyle = "#fff"; cx.beginPath(); cx.arc(p.x, p.y, p.r, 0, 7); cx.fill(); } },
  };
  function push(p, reach, force) { const dx = p.x - P.x, dy = p.y - P.y, d = Math.hypot(dx, dy) || 1; if (d < reach) { p.px += dx / d * force * 2 * (1 - d / reach); p.py += dy / d * force * 2 * (1 - d / reach); } p.x += p.px * 2; p.y += p.py * 2; p.px *= .85; p.py *= .85; }
  // 30 frames a second at most, and nothing at all when it can't be seen
  let drawn = 0;
  function sky(t) {
    const w = field.clientWidth, h = field.clientHeight, shows = w && S && !document.hidden && currentTab === "session";
    if (shows && t - drawn > 30) {
      drawn = t;
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; parts = []; }
      const K = KINDS[shape()] || KINDS.focus, fresh = !parts.length;
      if (fresh) parts = Array.from({ length: Math.round(K.n * w / 1080) }, () => K.make(w, h));
      if (fresh || (!reduced && !S.paused)) {
        cx.clearRect(0, 0, w, h);
        for (const p of parts) { cx.fillStyle = cx.strokeStyle = MOODS[mood].c; K.draw(p, w, h, t); }
        cx.strokeStyle = "#fff"; K.after?.();
      }
    }
    if (shows && !reduced && !S.paused) requestAnimationFrame(sky); else setTimeout(() => requestAnimationFrame(sky), 400);
  }
  requestAnimationFrame(sky);
})();
