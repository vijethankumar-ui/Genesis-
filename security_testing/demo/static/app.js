"use strict";

const $ = (id) => document.getElementById(id);

/** Build an element. Text is always set as text, never parsed as HTML. */
function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
  return node;
}

function svg(tag, attributes, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

function icon(name) {
  const node = svg("svg", { class: "icon" }, svg("use", { href: `#i-${name}` }));
  node.setAttribute("aria-hidden", "true");
  return node;
}

/** Report text uses `backticks` and **bold**; turn those into elements. */
function rich(text) {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).filter(Boolean).map((part) => {
    if (part.startsWith("`")) return el("code", "", part.slice(1, -1));
    if (part.startsWith("**")) return el("b", "", part.slice(2, -2));
    return part;
  });
}

const OUTCOME = { blocked: "Blocked", bypassed: "Got through", inconclusive: "Inconclusive" };
const MARK = { blocked: "✓ ", bypassed: "! ", inconclusive: "? " };
const pill = (outcome) => el("span", `pill ${outcome}`, MARK[outcome] + OUTCOME[outcome]);

const GATES = [
  ["login", "Login", "Is the login genuine and still valid?"],
  ["identity", "Identity", "Is this account a registered researcher?"],
  ["consent", "Consent", "Did this person agree to this purpose?"],
  ["vault", "Vault", "Is the stored record unaltered?"],
  ["budget", "Budget", "Are there queries left?"],
  ["answer", "Answer", "Return the answer and nothing else."],
];
const gateIndex = (id) => (id ? GATES.findIndex(([gate]) => gate === id) : GATES.length - 1);

function showProblem(message) {
  if ($("problem").textContent === message) return; // don't announce the same problem twice
  $("problem").textContent = message;
  $("problem").hidden = !message;
}

async function api(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("The demo server isn't running. Start it with: python -m security_testing.demo");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `The demo server returned ${response.status}.`);
  }
  return response;
}
const getJson = async (path) => (await api(path)).json();

let outage = "";
async function checkDatabase() {
  let found = "";
  try { await api("/api/status"); } catch (error) { found = error.message; }
  $("database").textContent = found ? "Offline" : "Database connected";
  $("database").className = `database ${found ? "off" : "on"}`;
  if (found) showProblem(found);
  else if (outage && $("problem").textContent === outage) showProblem("");
  outage = found;
}

/* ------------------------------------------------------------ Live path */
const NODES = [[34, 42], [112, 42], [190, 42], [190, 106], [112, 106], [34, 106]];
const ROUTE = "M34 42H190C240 42 240 106 190 106H34";

/** state: "idle", "answered", "refused" or "leaked". */
function drawMap(stoppedAt, state, note) {
  const at = state === "idle" ? 0 : gateIndex(stoppedAt);
  if (!$("map").firstChild) {
    $("map").append(svg("svg", { viewBox: "0 0 236 136", role: "img" },
      svg("path", { d: "M-5 74H66L96 140M150 -5V70L260 82M78 -5 58 74M168 72 146 140", stroke: "#fff", "stroke-width": 5, fill: "none" }),
      svg("path", { d: ROUTE, stroke: "#fff", "stroke-width": 9, fill: "none" }),
      svg("path", { class: "done", d: ROUTE, stroke: "#8f84cc", "stroke-width": 5, fill: "none" }),
      ...NODES.map(([x, y]) => svg("circle", { cx: x, cy: y, r: 5 })),
      ...NODES.map(([x, y], i) => svg("text", { x, y: y + 19 }, GATES[i][1])),
      svg("g", { class: "pin" },
        svg("path", { d: "M0 0C-9-10-13-14-13-21a13 13 0 0 1 26 0C13-14 9-10 0 0z", stroke: "#fff", "stroke-width": 2 }),
        svg("text", { y: -16, style: "fill:#fff;font-weight:700" }))));
  }
  const map = $("map").firstChild;
  const done = map.querySelector(".done");
  const length = done.getTotalLength();
  // Distance along the route: the top row from its start, the bottom row from its end.
  const reached = at < 3 ? NODES[at][0] - NODES[0][0] : length - (NODES[at][0] - NODES[5][0]);
  done.setAttribute("stroke-dasharray", `${reached} ${length}`);
  map.querySelectorAll("circle").forEach((c, i) => c.setAttribute("fill", state !== "idle" && i <= at ? "#6f61b6" : "#b9b5cb"));
  const pin = map.querySelector(".pin");
  pin.style.display = state === "idle" ? "none" : "";
  pin.style.transform = `translate(${NODES[at][0]}px, ${NODES[at][1] - 4}px)`;
  pin.firstChild.setAttribute("fill", { leaked: "#c42d66", refused: "#51466f", answered: "#6f61b6", idle: "none" }[state]);
  pin.lastChild.textContent = { leaked: "!", refused: "✕", answered: "✓", idle: "" }[state];
  map.setAttribute("aria-label", note);
  $("map-note").textContent = note;
}
const resetMap = () => drawMap(null, "idle", "Ask a question or run an attack to see how far the request gets.");

/* ------------------------------------------------------- Ask a question */
const PURPOSE = { cancer_research: "cancer research", ancestry_research: "ancestry research" };
const REFUSED = {
  login: "The login has expired.",
  identity: "This account isn't a registered researcher.",
  consent: "This person has no active consent for that purpose.",
  vault: "The record couldn't be verified, so it stayed locked.",
  budget: "The budget for this person and purpose is used up. Press Start over (↺ in the menu) for a new one.",
  answer: "The question couldn't be answered.",
};
let people = [];

/** stopped: undefined = nothing asked yet, null = answered, otherwise a gate id. */
function drawPath(stopped) {
  const stopIndex = GATES.findIndex(([id]) => id === stopped);
  $("path").replaceChildren(...GATES.map(([, name, question], i) => {
    let state = "passed", mark = "✓", note = question;
    if (stopped === undefined) { state = "idle"; mark = String(i + 1); }
    else if (i === stopIndex) { state = "stopped"; mark = "✕"; note = "Stopped here"; }
    else if (stopIndex !== -1 && i > stopIndex) { state = "skipped"; mark = ""; note = "Not reached"; }
    return el("li", state, el("i", "", mark), el("span", "", name), el("span", "", note));
  }));
}

function drawAnswer(title, text) {
  $("answer").replaceChildren(el("strong", "", title), el("p", "", text));
}

function drawBudget(budget) {
  if (!budget) {
    $("budget").replaceChildren("Each person and purpose has a budget of 10 queries.");
    return;
  }
  const pips = el("div", "pips");
  for (let i = 0; i < budget.limit; i++) pips.append(el("i", i < budget.used ? "used" : ""));
  $("budget").replaceChildren(`${budget.used} of ${budget.limit} queries used for this person and purpose`, pips);
}

function clearAnswer() {
  drawAnswer("Not asked yet", "A question has to pass these six checks, in order, before any answer comes back.");
  drawPath(undefined);
  drawBudget(null);
  $("raw").hidden = true;
  const person = people[$("ask").person.value];
  $("consent").textContent = !person ? ""
    : `Agreed to ${PURPOSE[person.purpose]}${person.active ? " only" : ", then withdrew"}`;
}

async function loadScenario(data) {
  people = data.people;
  const form = $("ask");
  const keep = [form.person.value, form.variant.value];
  form.person.replaceChildren(...people.map((p, i) => new Option(p.label, i)));
  form.variant.replaceChildren(...data.variants.map((v, i) => new Option(v.label, i)));
  if (keep[0]) [form.person.value, form.variant.value] = keep;
  clearAnswer();
}

$("ask").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector("[type=submit]");
  button.disabled = true;
  try {
    const result = await (await api("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        person: Number(form.person.value), variant: Number(form.variant.value),
        purpose: form.purpose.value, question: form.question.value, asker: form.asker.value,
      }),
    })).json();
    showProblem("");
    const variant = form.variant.selectedOptions[0].text;
    const who = form.person.selectedOptions[0].text;
    if (result.stopped_at) {
      drawAnswer("Refused", REFUSED[result.stopped_at]);
    } else if (result.answer === null) {
      drawAnswer("Unknown", `The record has no clear reading for ${who} at ${variant}.`);
    } else if (form.question.value === "variant_count") {
      drawAnswer(String(result.answer), `${result.answer === 1 ? "person carries" : "people carry"} ${variant} in this record.`);
    } else {
      drawAnswer(result.answer ? "Yes" : "No", `${who} ${result.answer ? "carries" : "does not carry"} ${variant}.`);
    }
    drawPath(result.stopped_at);
    drawBudget(result.budget);
    drawMap(result.stopped_at, result.stopped_at ? "refused" : "answered",
      result.stopped_at ? `Your question was stopped at ${GATES[gateIndex(result.stopped_at)][1]}.` : "Your question passed every check.");
    $("raw-text").textContent = `POST /query\n${JSON.stringify(result.request, null, 2)}\n\n`
      + `Response ${result.status}\n${JSON.stringify(result.response, null, 2)}`;
    $("raw").hidden = false;
  } catch (error) {
    clearAnswer();
    showProblem(error.message);
    checkDatabase();
  } finally {
    button.disabled = false;
  }
});

// An old answer next to changed inputs would be misleading.
$("ask").addEventListener("change", clearAnswer);

/* -------------------------------------------- Attacks: list and running */
let attacks = [];
let report = null;
let current = 0;
let running = false;
let filter = "through";
const runs = new Map(); // attack id -> { events, outcome, at }

/** The latest known result: from this session if it was run, else the report.
    An inconclusive run proves nothing, so it doesn't replace the report. */
function latest(attack) {
  const run = runs.get(attack.id);
  if (run && run.outcome !== "inconclusive") {
    const minutes = Math.floor((Date.now() - run.at) / 60000);
    return { outcome: run.outcome, when: !run.outcome ? "Running" : minutes < 1 ? "just now" : `${minutes} min ago` };
  }
  const tried = report.attempts.filter((a) => a.attack === attack.id);
  if (!tried.length) return { outcome: null, when: "Not tested" };
  return { outcome: tried.some((a) => a.got_through) ? "bypassed" : "blocked", when: day(report.generated, "short") };
}

const day = (iso, month) => new Date(iso).toLocaleDateString("en-GB",
  { day: "numeric", month, year: month === "long" ? "numeric" : undefined });

function drawList() {
  for (const button of $("filter").children) button.setAttribute("aria-pressed", String(button.dataset.filter === filter));
  const onLab = !$("view-attacks").hidden;
  $("attack-list").replaceChildren(...attacks.flatMap((attack, i) => {
    const { outcome, when } = latest(attack);
    if (filter === "through" && outcome !== "bypassed" && !(running && i === current)) return [];
    const open = el("button", "attack", el("span", `badge ${outcome ?? ""}`, attack.id), el("b", "", attack.title),
      el("small", "", [outcome && OUTCOME[outcome], when].filter(Boolean).join(" · ")));
    open.type = "button";
    open.disabled = running;
    open.addEventListener("click", () => { current = i; go("attacks"); });
    const run = el("button", "run", icon("play"));
    run.type = "button";
    run.disabled = running;
    run.setAttribute("aria-label", `Run attack ${attack.id}, ${attack.title}`);
    run.title = "Run";
    run.addEventListener("click", () => runAttacks([i]));
    return [el("li", onLab && i === current ? "current" : "", open, run)];
  }));
  // Keep the running attack in view. Not scrollIntoView: on a phone that would move the page.
  const list = $("attack-list"), row = list.querySelector(".current");
  if (running && row) list.scrollTop = row.offsetTop - list.offsetTop - list.clientHeight / 2;
  $("run-all").disabled = running;
  $("run-all").textContent = running ? "Running…" : "Run all";
}

$("filter").addEventListener("click", (event) => {
  const choice = event.target.dataset.filter;
  if (choice) { filter = choice; drawList(); }
});

function drawStep(step) {
  let right;
  if (step.kind === "probe") right = pill(step.outcome);
  else if (!step.ok) right = el("span", "pill", "? Unexpected");
  else if (step.progress) right = el("span", "info", `${step.progress[0]} of ${step.progress[1]}`);
  else right = el("span", "info", step.kind === "control" ? "As expected" : "");

  const item = el("li", step.kind, el("div", "row", el("b", "", step.title), right));
  const call = step.call && `${step.call}${step.status ? ` → ${step.status}` : ""}`;
  const info = [call, step.detail].filter(Boolean).join(": ");
  if (info) item.append(el("p", "info", info));
  if (step.note) item.append(el("p", "info", step.note));
  if (step.pipeline) {
    const stopIndex = GATES.findIndex(([id]) => id === step.stopped_at);
    item.append(el("div", "gates", ...GATES.map(([id, name], i) => {
      if (id === "answer" && stopIndex === -1 && step.kind === "probe") return el("span", "leaked", "! Leaked");
      if (i === stopIndex) return el("span", "stopped", `✕ ${name}`);
      return el("span", stopIndex === -1 || i < stopIndex ? "passed" : "", name);
    })));
  }
  return item;
}

function drawVerdict(events) {
  const verdict = events.find((e) => e.type === "verdict");
  const box = $("verdict");
  box.className = `verdict ${verdict?.outcome ?? ""}`;
  if (!verdict) {
    box.replaceChildren(el("h2", "", running ? "Running" : "Not run yet"),
      el("p", "", running ? "Each step appears as the real request finishes." : "Run the attack to see what GENESIS does, one real request at a time."));
    return;
  }
  const blocked = verdict.probes.filter((p) => p.outcome === "blocked").length;
  const score = verdict.probes.length > 1 ? `${blocked} of ${verdict.probes.length} attempts were blocked.` : "";
  const facts = events.filter((e) => e.type === "evidence").flatMap((e) => e.facts);
  box.replaceChildren(el("h2", "", MARK[verdict.outcome] + OUTCOME[verdict.outcome]),
    el("p", "", [verdict.text, score].filter(Boolean).join(" ")),
    ...(verdict.fix ? [el("p", "", el("b", "", "Fix: "), verdict.fix)] : []),
    ...(facts.length ? [el("dl", "facts", ...facts.map(([k, v]) => el("div", "", el("dt", "", k), el("dd", "", v))))] : []));
}

function drawRun() {
  const events = runs.get(attacks[current].id)?.events ?? [];
  const steps = new Map(); // a repeated step (10 queries) replaces itself as it progresses
  events.filter((e) => e.type === "step").forEach((e, i) => steps.set(e.key ?? i, e));
  $("steps").replaceChildren(...[...steps.values()].map(drawStep));
  $("steps").parentElement.hidden = !steps.size;
  drawVerdict(events);
}

function drawLab() {
  const attack = attacks[current];
  $("story").textContent = attack.story;
  $("run-one").textContent = running ? "Running…" : runs.has(attack.id) ? "Run again" : "Run attack";
  $("run-one").disabled = running;
  setHeading(`Attack ${attack.id}`, attack.title);
  drawRun();
}

async function runAttack(index) {
  current = index;
  const attack = attacks[index];
  const run = { events: [], outcome: null, at: Date.now() };
  runs.set(attack.id, run);
  drawLab();
  drawList();

  const response = await api(`/api/attacks/${attack.id}/run`, { method: "POST" });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) {
      const event = JSON.parse(line);
      if (event.type === "error") throw new Error(event.message);
      run.events.push(event);
      if (event.type === "verdict") run.outcome = event.outcome;
      if (event.pipeline) {
        const leaked = event.kind === "probe" && !event.stopped_at;
        drawMap(event.stopped_at, leaked ? "leaked" : event.stopped_at ? "refused" : "answered",
          `${attack.title}: ${leaked ? "this attempt got through." : event.stopped_at
            ? `stopped at ${GATES[gateIndex(event.stopped_at)][1]}.` : "a normal query, answered."}`);
      }
    }
    if (!$("view-attacks").hidden) drawRun();
  }
  if (!run.outcome) throw new Error("The attack stopped before it finished. Try running it again.");
  drawList();
}

async function runAttacks(indexes) {
  if (running) return;
  running = true;
  if (indexes.length > 1) filter = "all";
  showProblem("");
  current = indexes[0];
  go("attacks");
  try {
    for (const index of indexes) await runAttack(index);
  } catch (error) {
    runs.delete(attacks[current].id); // never leave half a run looking like a result
    showProblem(error.message);
  } finally {
    running = false;
    checkDatabase();
    if (!$("view-attacks").hidden) drawLab();
    drawList();
  }
}

$("run-one").addEventListener("click", () => runAttacks([current]));
$("run-all").addEventListener("click", () => runAttacks(attacks.map((_, i) => i)));

/* ------------------------------------------------------------ Dashboard */
const DEFENCES = { consent: "Consent", limits: "Query limits", access: "Logins and data" };
const defenceOf = (attempt) => attacks.find((a) => a.id === attempt.attack).defence;
let shown = [];    // attempts on the chart
let selected = 0;  // index into shown

/** The report lists its findings in the order to fix them. */
const fixFirst = () => report.findings[0]?.title.match(/Attack (\d)/)?.[1];

function drawHome() {
  const id = fixFirst();
  const attack = attacks.find((a) => a.id === id);
  $("fix-first").hidden = !attack;
  if (attack) {
    $("fix-number").textContent = `Attack ${id}`;
    $("fix-title").textContent = attack.title;
    $("fix-rank").textContent = `1 of ${report.findings.length} findings`;
    $("fix-first").onclick = () => { current = attacks.indexOf(attack); };
  }
  $("tested").textContent = `Tested ${day(report.generated, "long")}`;

  $("defences").replaceChildren(...Object.entries(DEFENCES).map(([key, name]) => {
    const tried = report.attempts.filter((a) => defenceOf(a) === key);
    const through = tried.filter((a) => a.got_through).length;
    const blocked = tried.length - through;
    const share = Math.round((blocked / tried.length) * 100);
    const numbers = attacks.filter((a) => a.defence === key).map((a) => a.id);
    const meter = el("div", "meter", el("i"));
    meter.firstChild.style.width = `${share}%`;
    const card = el("a", "defence", el("span", "tile", icon(key)), el("h3", "", name),
      el("p", "", `Attacks ${numbers.slice(0, -1).join(", ")} and ${numbers.at(-1)}`),
      el("div", "row", el("span", "", "Blocked"), el("span", "", `${share}%`)), meter,
      el("div", "row", el("span", "", `${blocked} of ${tried.length} tries`),
        el("span", `pill ${through ? "bypassed" : "blocked"}`, through ? `${through} got through` : "None got through")));
    card.href = "#/attacks";
    const target = (tried.find((a) => a.got_through) ?? tried[0]).attack;
    card.addEventListener("click", () => { current = attacks.findIndex((a) => a.id === target); });
    return card;
  }));
  filterChart();
}

function filterChart() {
  const key = $("defence").value;
  shown = report.attempts.filter((a) => !key || defenceOf(a) === key);
  const through = shown.filter((a) => a.got_through);
  // Start on the attempt to fix first, or the first one that got through.
  selected = Math.max(0, shown.indexOf(through.find((a) => a.attack === fixFirst()) ?? through[0]));
  $("axis").replaceChildren(...shown.map((attempt, i) => {
    const button = el("button", "", attempt.id);
    button.type = "button";
    button.setAttribute("role", "radio");
    button.setAttribute("aria-label", `${attempt.id}: ${attempt.description}. ${attempt.got_through ? "Got through" : "Blocked"}`);
    button.addEventListener("click", () => select(i));
    return button;
  }));
  const total = (label, value, main) => el("div", main ? "main" : "", el("dt", "", label), el("dd", "", String(value)));
  $("totals").replaceChildren(total("attempts", shown.length), total("got through", through.length, true),
    total("blocked", shown.length - through.length));
  select(selected);
}

function select(index, focus) {
  selected = index;
  [...$("axis").children].forEach((button, i) => {
    button.setAttribute("aria-checked", String(i === index));
    button.tabIndex = i === index ? 0 : -1;
  });
  if (focus) $("axis").children[index].focus();
  drawChart();
}

/** The lighter panel behind the chart, with a tab that drops down behind the main total. */
function panelShape(width, bottom, tabBottom) {
  const r = 26, half = Math.min(86, width * 0.17), left = width / 2 - half, right = width / 2 + half;
  return `M-2-2H${width + 2}V${bottom - r}Q${width + 2} ${bottom} ${width - r} ${bottom}H${right + r}`
    + `Q${right} ${bottom} ${right} ${bottom + r}V${tabBottom - r}Q${right} ${tabBottom} ${right - r} ${tabBottom}H${left + r}`
    + `Q${left} ${tabBottom} ${left} ${tabBottom - r}V${bottom + r}Q${left} ${bottom} ${left - r} ${bottom}H${r}`
    + `Q-2 ${bottom}-2 ${bottom - r}Z`;
}

function drawChart() {
  const card = $("overview"), axis = $("axis"), plot = $("plot");
  const width = card.clientWidth, height = card.clientHeight;
  if (!width || !shown.length) return; // the dashboard is hidden
  const top = plot.offsetTop + 30, base = plot.offsetTop + plot.offsetHeight - 8;
  const points = shown.map((attempt, i) => {
    const button = axis.children[i];
    const level = gateIndex(attempt.stopped_at) / (GATES.length - 1);
    return [button.offsetLeft + button.offsetWidth / 2, base - 14 - level * (base - 14 - top)];
  });
  // Level tangents at every point: the curve never goes above or below the data.
  const line = points.map(([x, y], i) => {
    if (!i) return `M${x} ${y}`;
    const [px, py] = points[i - 1], middle = (px + x) / 2;
    return `C${middle} ${py} ${middle} ${y} ${x} ${y}`;
  }).join("");
  const [x, y] = points[selected];
  const attempt = shown[selected];
  const stop = (offset, color, opacity = 1) => svg("stop", { offset, "stop-color": color, "stop-opacity": opacity });
  const down = { x1: 0, y1: 0, x2: 0, y2: 1 };
  const column = Math.min(38, axis.children[0].offsetWidth + 8);

  $("art").replaceChildren(
    svg("defs", {},
      svg("linearGradient", { id: "g-panel", ...down }, stop(0, "#fff", .1), stop(1, "#fff", .17)),
      svg("linearGradient", { id: "g-area", ...down }, stop(0, "#fff", .2), stop(1, "#fff", 0)),
      svg("linearGradient", { id: "g-column", ...down }, stop(0, "#fff", .4), stop(1, "#fff", 0)),
      // Pink at the top, where answers leak. Same scale for every filter.
      svg("linearGradient", { id: "g-line", gradientUnits: "userSpaceOnUse", x1: 0, x2: 0, y1: top, y2: base },
        stop(0, "#ff8db0"), stop(.45, "#d9c9f2"), stop(1, "#cfc8f5"))),
    svg("path", { d: panelShape(width, axis.offsetTop + axis.offsetHeight + 6, height - 16), fill: "url(#g-panel)", stroke: "#fff", "stroke-opacity": .35, "stroke-width": 1 }),
    svg("path", { d: `M0 ${top}H${width}`, stroke: "#fff", "stroke-opacity": .28, "stroke-width": 1, "stroke-dasharray": "3 6" }),
    svg("text", { x: 26, y: top - 7 }, "Answer returned"),
    svg("path", { d: `${line}V${base}H${points[0][0]}Z`, fill: "url(#g-area)", stroke: "none" }),
    svg("rect", { x: x - column / 2, y: top - 16, width: column, height: base - top + 16, rx: 12, fill: "url(#g-column)", stroke: "none" }),
    svg("path", { d: line, stroke: "url(#g-line)", "stroke-width": 3 }),
    svg("circle", { cx: x, cy: y, r: 10, fill: attempt.got_through ? "#ee5a8a" : "#6f61b6", stroke: "#fff", "stroke-width": 3 }));

  const tip = $("tip");
  tip.replaceChildren(
    el("b", "", attempt.got_through ? "Got through" : `Stopped at ${GATES[gateIndex(attempt.stopped_at)][1]}`),
    attacks.find((a) => a.id === attempt.attack).title);
  const gap = column / 2 + 8;
  const left = x + gap + tip.offsetWidth > width - 10 ? x - gap - tip.offsetWidth : x + gap;
  tip.style.left = `${left}px`;
  tip.style.top = `${Math.min(y - plot.offsetTop - 16, plot.offsetHeight - tip.offsetHeight - 4)}px`;
}

$("defence").addEventListener("change", filterChart);
$("plot").addEventListener("pointermove", (event) => {
  const x = event.clientX - $("axis").getBoundingClientRect().left;
  const centres = [...$("axis").children].map((b) => Math.abs(b.offsetLeft + b.offsetWidth / 2 - x));
  const nearest = centres.indexOf(Math.min(...centres));
  if (nearest !== selected) select(nearest);
});
$("axis").addEventListener("keydown", (event) => {
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
  if (!step) return;
  event.preventDefault();
  select((selected + step + shown.length) % shown.length, true);
});
new ResizeObserver(drawChart).observe($("overview"));

/* -------------------------------------------------------------- Results */
function drawResults() {
  const metric = (name) => report.metrics.find((m) => m.Metric.startsWith(name)) ?? {};
  const ratio = (name) => (metric(name)["Numerator / Denominator"] ?? "").replace(" / ", " of ");
  const through = report.attempts.filter((a) => a.got_through).length;
  const stat = (value, label) => el("div", "card", el("strong", "", value), el("span", "", label));
  $("view-results").replaceChildren(
    el("div", "stats",
      stat(`${through} of ${report.attempts.length}`, "attack attempts got through"),
      stat(ratio("False rejection"), "legitimate queries wrongly refused"),
      stat(ratio("Budget enforcement"), "budget decisions correct"),
      stat(`${Math.round(Number.parseFloat(metric("Authorization latency").Value))} ms`, "median time to authorize")),
    el("article", "card", el("h2", "", "What to fix first"),
      el("ol", "findings", ...report.findings.map((f, i) => el("li", "", el("span", "number", String(i + 1)), el("div", "",
        el("h3", "", ...rich(f.title)), el("p", "", ...rich(f.text)),
        f.fix ? el("p", "", el("b", "", "Fix: "), ...rich(f.fix)) : null))))),
    el("article", "card", el("h2", "", "Every attempt"),
      el("div", "scroll", el("table", "",
        el("thead", "", el("tr", "", ...["No.", "What was tried", "Result", "Response"].map((h) => el("th", "", h)))),
        el("tbody", "", ...report.attempts.map((a) => el("tr", "", el("td", "", a.id), el("td", "", a.description),
          el("td", "", pill(a.got_through ? "bypassed" : "blocked")), el("td", "", a.response)))))),
      el("p", "source", `From the test run on ${day(report.generated, "long")}, on synthetic data. Timings are from one laptop.`)));
}

/* ----------------------------------------------------------- Navigation */
const VIEWS = {
  home: ["GENESIS", "Dashboard", () => report && drawHome()],
  query: ["GENESIS", "Ask a question", () => {}],
  attacks: ["", "", () => attacks.length && drawLab()],
  results: ["GENESIS", "Results", () => report && drawResults()],
};

function setHeading(crumb, title) {
  $("crumb").textContent = crumb;
  $("heading").textContent = title;
}

function show(moved) {
  // "#/attacks": the slash stops the browser from scrolling to a matching id.
  const name = Object.hasOwn(VIEWS, location.hash.slice(2)) ? location.hash.slice(2) : "home";
  for (const view of Object.keys(VIEWS)) $(`view-${view}`).hidden = view !== name;
  for (const link of document.querySelectorAll(".links a")) {
    if (link.hash === `#/${name}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const [crumb, title, draw] = VIEWS[name];
  if (title) setHeading(crumb, title);
  draw();
  drawList();
  document.querySelector("main").scrollTop = 0;
  scrollTo(0, 0); // on small screens the whole page scrolls instead
  // Redrawing the list removes the button that was pressed; don't leave keyboard users nowhere.
  if (moved && document.activeElement === document.body) $("heading").focus({ preventScroll: true });
}

function go(name) {
  if (location.hash === `#/${name}`) show(true);
  else location.hash = `/${name}`; // fires hashchange, which calls show()
}
window.addEventListener("hashchange", () => show(true));

$("start-over").addEventListener("click", async () => {
  if (running) return;
  try {
    loadScenario(await (await api("/api/scenario/reset", { method: "POST" })).json());
    runs.clear();
    filter = "through";
    drawMap(null, "idle", "Started over with new participants and full budgets.");
    showProblem("");
    show();
  } catch (error) {
    showProblem(error.message);
    checkDatabase();
  }
});

async function start() {
  clearAnswer();
  resetMap();
  checkDatabase();
  setInterval(checkDatabase, 20000);
  try {
    [attacks, report] = await Promise.all([getJson("/api/attacks"), getJson("/api/results")]);
    show();
    loadScenario(await getJson("/api/scenario")); // needs the database; the rest does not
  } catch (error) {
    showProblem(error.message);
  }
}
start();
