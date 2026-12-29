// Characters whose face can change and whose body moves the way its shape would.
const FACES = {
  focus: { body: '<circle cx="65" cy="70" r="48" style="fill:var(--mf);stroke:#fff;stroke-width:5"/>', eyes: [[47, 66], [83, 66]], mouth: [65, 94], rest: "calm", glasses: true },
  chill: { body: '<path d="M10 116 Q12 60 65 60 Q118 60 120 116 Z" style="fill:var(--mf);stroke:#fff;stroke-width:5" stroke-linejoin="round"/>', eyes: [[48, 88], [82, 88]], mouth: [65, 100], rest: "dreamy" },
  happy: { body: '<path d="M65 12 L80 47 L118 50 L89 75 L98 113 L65 93 L32 113 L41 75 L12 50 L50 47Z" style="fill:var(--mf);stroke:#fff;stroke-width:5" stroke-linejoin="round"/>', eyes: [[53, 62], [77, 62]], mouth: [65, 74], rest: "joy" },
  stress: { body: '<rect x="20" y="42" width="90" height="74" rx="34" style="fill:var(--mf);stroke:#fff;stroke-width:5"/>', top: '<g class="steam"><path d="M48 32 q6 -10 0 -20 M65 34 q6 -10 0 -20 M82 32 q6 -10 0 -20" stroke="#fff" stroke-width="4" fill="none" stroke-linecap="round"/></g>', eyes: [[49, 74], [81, 74]], mouth: [65, 96], rest: "tense" },
  sleep: { body: '<path d="M84 14 A53 53 0 1 0 116 94 A42 42 0 1 1 84 14Z" style="fill:var(--mf);stroke:#fff;stroke-width:5" stroke-linejoin="round"/>', top: '<path class="thread" d="M84 14 V-54" stroke="#fff" stroke-width="1.5" opacity=".6"/><g class="zz" fill="#fff" font-family="Darumadrop One"><text x="88" y="66" font-size="16">z</text><text x="98" y="52" font-size="21">z</text><text x="110" y="34" font-size="27">z</text></g>', eyes: [[29, 66], [47, 74]], mouth: [36, 85], rest: "asleep" },
};
const ink = 'style="stroke:var(--me)" stroke-width="4.5" fill="none" stroke-linecap="round" stroke-linejoin="round"';
function eye(x, y, f, side) {
  if (["dreamy", "asleep", "yawn"].includes(f)) return `<path d="M${x - 7} ${y} q7 6 14 0" ${ink}/>`;
  if (["joy", "proud"].includes(f)) return `<path d="M${x - 7} ${y + 3} q7 -10 14 0" ${ink}/>`;
  if (f === "dizzy") return `<path d="M${x - 5} ${y - 5} l10 10 M${x + 5} ${y - 5} l-10 10" ${ink}/>`;
  const r = f === "startled" ? 7.5 : 5.5;
  return `<circle cx="${x}" cy="${y}" r="${r}" style="fill:var(--me)"/><circle cx="${x + 2}" cy="${y - 2}" r="1.8" fill="#fff"/>` + (f === "tense" ? `<path d="M${x - side * 9} ${y - 14} l${side * 15} 5" ${ink}/>` : "");
}
function mouthOf(x, y, f) {
  if (f === "startled") return `<ellipse cx="${x}" cy="${y}" rx="5" ry="7" style="fill:var(--me)"/>`;
  if (f === "yawn") return `<ellipse class="yawn" cx="${x}" cy="${y + 1}" rx="9" ry="11" style="fill:var(--me)"/>`;
  if (f === "joy" || f === "proud") return `<path d="M${x - 11} ${y - 2} q11 17 22 0 Z" style="fill:var(--me);stroke:var(--me)" stroke-width="3" stroke-linejoin="round"/>`;
  if (f === "tense" || f === "dizzy") return `<path d="M${x - 12} ${y} q4 -6 8 0 t8 0 t8 0" ${ink}/>`;
  if (f === "asleep") return `<ellipse cx="${x}" cy="${y}" rx="3.5" ry="3" style="fill:var(--me)"/>`;
  return `<path d="M${x - 8} ${y - 1} q8 7 16 0" ${ink}/>`;
}
// Earned by days in a row with 25 minutes or more. White, because yellow is the Guardian's.
const WEAR = [[2, "scarf"], [4, "headphones"], [7, "crown"]];
// per shape: scarf [x, y, half width], headphones [left x, right x, ear y, top y], crown [x, y, tilt, scale]
const FIT = {
  focus: { scarf: [65, 107, 34], headphones: [15, 115, 66, 12], crown: [65, 18, 0, 1] },
  chill: { scarf: [65, 110, 50], headphones: [18, 112, 88, 48], crown: [65, 55, 0, 1] },
  happy: { scarf: [65, 86, 26], headphones: [35, 95, 60, 14], crown: [65, 16, 0, .7] },
  stress: { scarf: [65, 107, 42], headphones: [16, 114, 76, 32], crown: [65, 38, 0, 1] },
  sleep: { scarf: [62, 110, 32], headphones: [9, 0, 72, 0], crown: [35, 34, -38, .9] },
};
function wearSvg(shape, days) {
  const fit = FIT[shape] || FIT.focus, line = 'stroke="#000" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"';
  return WEAR.filter(([n]) => days >= n).map(([, item]) => {
    if (item === "scarf") {
      const [x, y, w] = fit.scarf;
      return `<g class="wear scarf"><path d="M${x + w * .45} ${y} l12 22 l-13 5 l-9 -23z" fill="#fff" ${line}/><path d="M${x + w * .45 + 1} ${y + 15} l11 -4" stroke="var(--me)" stroke-width="4"/><path d="M${x - w} ${y - 6} Q${x} ${y + 9} ${x + w} ${y - 6} l2 10 Q${x} ${y + 21} ${x - w - 2} ${y + 4}Z" fill="#fff" ${line}/>${[-.6, -.2, .2, .6].map((k) => `<path d="M${x + w * k} ${y + 2.5 - Math.abs(k) * 4} v8" stroke="var(--me)" stroke-width="4"/>`).join("")}</g>`;
    }
    if (item === "headphones") {
      const [l, r, y, t] = fit.headphones, cup = (cx) => `<rect x="${cx - 8}" y="${y - 14}" width="16" height="28" rx="7" fill="#fff" ${line}/>`;
      if (!r) return `<g class="wear headphones"><path d="M${l + 3} ${y - 10} Q18 22 66 17" fill="none" stroke="#000" stroke-width="10" stroke-linecap="round"/><path d="M${l + 3} ${y - 10} Q18 22 66 17" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round"/>${cup(l + 3)}</g>`;
      const d = `M${l} ${y - 8} C${l} ${t - 6} ${r} ${t - 6} ${r} ${y - 8}`;
      return `<g class="wear headphones"><path d="${d}" fill="none" stroke="#000" stroke-width="10"/><path d="${d}" fill="none" stroke="#fff" stroke-width="5"/>${cup(l)}${cup(r)}</g>`;
    }
    const [x, y, a, k] = fit.crown;
    return `<g class="wear crown" transform="translate(${x} ${y}) rotate(${a}) scale(${k})"><path d="M-20 4 L-23 -20 L-10 -9 L0 -25 L10 -9 L23 -20 L20 4Z" fill="#fff" ${line}/><path d="M-15 -2 H15" stroke="var(--me)" stroke-width="4"/></g>`;
  }).join("");
}
function faceSvg(shape, feel, days = 0) {
  const F = FACES[shape] || FACES.focus, f = feel || F.rest, [a, b] = F.eyes;
  const glass = F.glasses ? `<g class="glasses">` + [a, b].map(([x, y]) => `<rect x="${x - 15}" y="${y - 12}" width="30" height="24" rx="8" style="fill:var(--mg);stroke:var(--me)" stroke-width="4"/>`).join("") + `<path d="M${a[0] + 15} ${a[1]} H${b[0] - 15}" ${ink}/></g>` : "";
  const blush = f === "joy" || f === "proud" ? [a, b].map(([x, y], i) => `<ellipse cx="${x + (i ? 9 : -9)}" cy="${y + 13}" rx="6" ry="3.5" fill="#fff" opacity=".55"/>`).join("") : "";
  return `<g class="act a-${shape} f-${f}"><g class="breathe"><g class="bod">${F.body}</g>${F.top || ""}<g class="face">${glass}${blush}<g class="gaze"><g class="read"><g class="blink">${eye(...a, f, 1)}${eye(...b, f, -1)}</g></g></g>${mouthOf(...F.mouth, f)}</g>${wearSvg(shape, days)}</g></g>`;
}
const riderFace = (shape, feel, days) => `<g class="toy">${faceSvg(shape, feel, days)}</g>`;
