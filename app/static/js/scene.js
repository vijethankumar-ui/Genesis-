// The picture: a small house on lavender hills, at four times of day.
// The smoke from its chimney is a double helix. Colours are in scene.css.

const curve = (points) => "M" + points.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join("L");

function smoke() {
  const steps = Array.from({ length: 49 }, (_, n) => n / 48);
  const place = (t, side) => [352 + 30 * t * t + side * Math.sin(t * 13) * (3 + 10 * t), 110 - 92 * t];
  const rungs = steps.filter((t, n) => n % 3 === 1 && Math.abs(Math.sin(t * 13)) > 0.35)
    .map((t) => `<path d="${curve([place(t, 1), place(t, -1)])}"/>`).join("");
  return `<g class="smoke"><path d="${curve(steps.map((t) => place(t, 1)))}"/><path d="${curve(steps.map((t) => place(t, -1)))}"/><g class="rungs">${rungs}</g></g>`;
}

function lavender() {
  // Rows that run down the hill and spread out as they come closer.
  return Array.from({ length: 9 }, (_, n) => {
    const top = 18 + n * 25, bottom = -110 + n * 48;
    return `<path d="M${top} ${188 - Math.sin(n / 2.4) * 7}Q${(top + bottom) / 2 + 8} 222 ${bottom} 282"/>`;
  }).join("");
}

function daisy(x, y, size, lean) {
  const petals = Array.from({ length: 12 }, (_, n) => `<ellipse cx="0" cy="-10" rx="3.1" ry="7.8" transform="rotate(${n * 30})"/>`).join("");
  return `<g transform="translate(${x} ${y}) scale(${size})"><path class="stem" d="M0 0Q${lean} 26 ${lean * 1.6} 64"/><g transform="rotate(${lean})"><g class="petals">${petals}</g><circle class="middle" r="4.8"/></g></g>`;
}

const STARS = [[40, 30], [92, 58], [140, 22], [188, 46], [236, 18], [284, 40], [430, 26], [456, 64], [66, 88], [318, 14], [402, 52], [212, 80]];

const DRAWING = `
<svg class="scene" viewBox="0 0 480 270" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop class="sky-1" offset="0"/><stop class="sky-2" offset=".5"/><stop class="sky-3" offset=".78"/></linearGradient>
    <linearGradient id="near" x1="0" y1="0" x2="0" y2="1"><stop class="near-1" offset="0"/><stop class="near-2" offset="1"/></linearGradient>
    <radialGradient id="halo"><stop class="halo-1" offset="0"/><stop class="halo-2" offset="1"/></radialGradient>
  </defs>
  <rect width="480" height="270" fill="url(#sky)"/>
  <g class="stars">${STARS.map(([x, y], n) => `<circle cx="${x}" cy="${y}" r="${n % 3 ? 1 : 1.6}"/>`).join("")}</g>
  <g class="orb"><circle r="62" fill="url(#halo)"/><circle class="disc" r="17"/></g>
  <g class="clouds">
    <path d="M60 78a13 13 0 0 1 14-12 19 19 0 0 1 35-3 14 14 0 0 1 22 15Z"/>
    <path d="M214 52a10 10 0 0 1 11-9 15 15 0 0 1 27-2 11 11 0 0 1 17 11Z"/>
  </g>
  <path class="far" d="M0 176Q70 138 150 160T300 150T480 160V270H0Z"/>
  <path class="mid" d="M0 190Q90 166 190 184T360 176T480 184V270H0Z"/>
  <g class="lavender">${lavender()}</g>
  ${smoke()}
  <g class="tree"><path class="trunk" d="M246 186q3-20 0-34M247 168l9-9M246 172l-9-8"/><circle cx="234" cy="146" r="15"/><circle cx="260" cy="144" r="16"/><circle cx="247" cy="129" r="18"/></g>
  <g class="house">
    <path class="chimney" d="M345 110h14v24h-14Z"/>
    <path class="wall" d="M290 146h94v46h-94Z"/>
    <path class="roof" d="M278 150 312 118h52l32 32Z"/>
    <path class="gable" d="M318 146v-12l14-13 14 13v12Z"/>
    <g class="glass"><circle cx="332" cy="137" r="5"/><path d="M299 158h18v16h-18ZM357 158h18v16h-18Z"/></g>
    <path class="frames" d="M308 158v16M299 166h18M366 158v16M357 166h18"/>
    <path class="door" d="M326 192v-25a6 6 0 0 1 12 0v25Z"/>
  </g>
  <path class="near" fill="url(#near)" d="M0 238Q110 206 230 210Q330 190 480 188V270H0Z"/>
  <path class="walk" d="M326 190h12q4 22-26 40t-46 40h-34q8-26 46-44t48-36Z"/>
  <path class="fence" d="M398 182v17M412 181v17M426 181v17M440 180v17M454 180v17M468 180v17M392 187l88-3M392 193l88-3"/>
  ${daisy(54, 190, 1.250, -8)}${daisy(98, 214, 0.9, 9)}${daisy(22, 224, 0.8, 6)}${daisy(136, 236, 0.6, -6)}
</svg>`;

export function timeOfDay(hour = new Date().getHours()) {
  if (hour < 5 || hour >= 21) return "night";
  if (hour < 12) return "morning";
  return hour < 17 ? "day" : "evening";
}

export function scene(time = timeOfDay()) {
  const holder = document.createElement("template");
  holder.innerHTML = DRAWING.trim();
  const drawing = holder.content.firstChild;
  drawing.dataset.time = time;
  return drawing;
}
