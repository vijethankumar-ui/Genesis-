// The pieces every page is built from. Text always goes in as text, never as HTML.

export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name !== "value") node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  if (props?.value !== undefined) node.value = props.value;  // last, so a menu already has its options
  return node;
}

// --- Icons: fixed drawings, so these are the only strings ever parsed as markup ------
const DRAWINGS = {
  home: "M3.5 11 12 4l8.5 7M6 9.5V20h12V9.5M10 20v-5.5h4V20",
  cancer_research: "M9 20 15.5 8.5a3.6 3.6 0 1 0-7 0L15 20",
  medicine_response: "M8 20a4.6 4.6 0 0 1-3.2-7.8l7-7a4.6 4.6 0 0 1 6.5 6.5l-7 7A4.6 4.6 0 0 1 8 20ZM8.5 8.8l6.4 6.4",
  organ_health: "M12 20s-7.5-4.4-7.5-10A4.2 4.2 0 0 1 12 7.5 4.2 4.2 0 0 1 19.5 10c0 5.6-7.5 10-7.5 10ZM7 12.5h2.6l1.4-2.5 2 4.5 1.3-2H17",
  ancestry_research: "M12 21v-7M12 14c-4.5 0-7-2-7-5.2C5 6 7 4.5 9 4.8 9.8 3.4 11 3 12 3s2.2.4 3 1.8c2-.3 4 1.2 4 4 0 3.2-2.5 5.2-7 5.2ZM12 17l3-2.4M12 18.5l-3-2.2",
  login: "M12 4a4 4 0 1 1 0 8 4 4 0 0 1 0-8ZM4.5 20.5c.8-4 3.7-6 7.5-6s6.7 2 7.5 6",
  project: "M4 7.5A1.5 1.5 0 0 1 5.5 6H10l2 2.5h6.5A1.5 1.5 0 0 1 20 10v7.5a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5Z",
  consent: "M12 20s-7.5-4.4-7.5-10A4.2 4.2 0 0 1 12 7.5 4.2 4.2 0 0 1 19.5 10c0 5.6-7.5 10-7.5 10Z",
  vault: "M6.5 11V8.5a5.5 5.5 0 0 1 11 0V11M5 11h14v9H5ZM12 14.5v2.5",
  limit: "M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16ZM12 8v4.2l2.8 1.8",
  answer: "M5 5h14v10.5h-7.5L7.5 19v-3.5H5ZM9 9h6M9 12h4",
  people: "M9 5a3.3 3.3 0 1 1 0 6.6A3.3 3.3 0 0 1 9 5ZM3 19c.4-3.4 2.7-5 6-5s5.6 1.6 6 5M15.5 5.3a3.2 3.2 0 0 1 0 6M17 14.3c2.3.5 3.7 2.1 4 4.7",
  key: "M8.5 11a4 4 0 1 1 0 8 4 4 0 0 1 0-8ZM11.5 12.2 19 4.7M16 7.7l2.5 2.5",
  yes: "M5 12.5 10 17.5 19.5 7",
  no: "M6.5 6.5l11 11M17.5 6.5l-11 11",
  left: "M14.5 5.5 8 12l6.5 6.5",
  right: "M9.5 5.5 16 12l-6.5 6.5",
  wait: "M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16ZM8.5 12h.01M12 12h.01M15.5 12h.01",
  plus: "M12 5.5v13M5.5 12h13",
  log: "M6 4h9l3.5 3.5V20H6ZM9 11h6.5M9 14.5h6.5M9 7.5h3",
  leave: "M10 5H5v14h5M14 8l4 4-4 4M18 12H9.5",
};

export function icon(name) {
  const holder = document.createElement("template");
  holder.innerHTML = `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${DRAWINGS[name]}"/></svg>`;
  return holder.content.firstChild;
}

// --- Words ---------------------------------------------------------------------------
const DAY = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "long", year: "numeric" });
const SHORT = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" });
const CLOCK = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
export const number = (value) => Number(value).toLocaleString();
export const plural = (count, one, many = `${one}s`) => `${number(count)} ${count === 1 ? one : many}`;
export const day = (iso) => DAY.format(new Date(iso));
export function when(iso) {
  const date = new Date(iso);
  const today = date.toDateString() === new Date().toDateString();
  return `${today ? "Today" : SHORT.format(date)}, ${CLOCK.format(date)}`;
}

// --- Buttons and messages ------------------------------------------------------------
export function button(label, onclick, { kind = "soft", mark, ...props } = {}) {
  return h("button", { type: "button", class: `button ${kind}`, onclick: onclick && ((event) => busy(event.currentTarget, onclick)), ...props },
    mark && icon(mark), h("span", {}, label));
}

/** Run something slow from a button: no double clicks, and problems get shown. */
export async function busy(node, action) {
  if (node.getAttribute("aria-busy") === "true") return;
  node.setAttribute("aria-busy", "true");
  try { await action(); } catch (problem) { say(problem.message, "problem"); }
  finally { node.removeAttribute("aria-busy"); }
}

let fading;
export function say(message, kind = "done") {
  const box = document.getElementById("message");
  box.className = `message ${kind}`;
  box.replaceChildren(icon(kind === "done" ? "yes" : "no"), h("span", {}, message));
  clearTimeout(fading);
  fading = setTimeout(() => box.replaceChildren(), 7000);
}

/** Ask before doing something that is hard to undo, or show a code just this once. */
export function dialog(title, body, { confirm, kind = "pink", close = "Cancel" } = {}) {
  return new Promise((resolve) => {
    const finish = (answer) => { box.close(); box.remove(); resolve(answer); };
    const box = h("dialog", { class: "panel light dialog", "aria-labelledby": "dialog-title", oncancel: (event) => { event.preventDefault(); finish(false); } },
      h("h2", { id: "dialog-title" }, title),
      [body].flat().map((part) => (typeof part === "string" ? h("p", {}, part) : part)),
      h("div", { class: "row end" }, button(close, () => finish(false)), confirm && button(confirm, () => finish(true), { kind })));
    document.body.append(box);
    box.showModal();
  });
}

export function showCode(title, { code, expires_at }, note) {
  return dialog(title, [note, h("p", { class: "code" }, code), `It works once, until ${day(expires_at)}. You won't be able to see it again after closing this.`], { close: "Done" });
}

// --- Forms ---------------------------------------------------------------------------
export function field(label, name, { hint, as = "input", options, id = `f-${name}`, ...props } = {}) {
  const control = h(as, { name, id, required: true, "aria-describedby": hint && `${id}-hint`, ...props },
    options?.map(([value, text]) => h("option", { value }, text)));
  return h("div", { class: "field" }, h("label", { for: id }, label), control, hint && h("small", { id: `${id}-hint` }, hint));
}

/** A form whose problems appear right above its button. */
export function form(fields, label, onsubmit, { kind = "pink", class: look } = {}) {
  const problem = h("p", { class: "problem", role: "alert", hidden: true });
  const send = h("button", { type: "submit", class: `button ${kind}` }, h("span", {}, label));
  return h("form", {
    class: look,
    onsubmit: async (event) => {
      event.preventDefault();
      const node = event.currentTarget;
      if (send.getAttribute("aria-busy") === "true") return;
      problem.hidden = true;
      send.setAttribute("aria-busy", "true");
      try { await onsubmit(Object.fromEntries(new FormData(node)), node); }
      catch (error) { problem.textContent = error.message; problem.hidden = false; }
      finally { send.removeAttribute("aria-busy"); }
    },
  }, fields, problem, h("div", { class: "row" }, send));
}

// --- Panels --------------------------------------------------------------------------
const ring = (where) => h("i", { class: `ring ${where}`, "aria-hidden": "true" }, h("b"), h("b"), h("b"));

/** kind: light (reading and forms) or deep (the dark one lower down). glow: where the light trails go. */
export function panel(kind, props, ...children) {
  const { class: extra = "", glow = "", ...rest } = props ?? {};
  return h("section", { class: `panel ${kind} ${extra}`, ...rest },
    ring(glow), children);
}

/** The glass list on the left. Each item: {key, label, note, mark, chip}. */
export function list(title, items, selected, onselect, { footer, empty } = {}) {
  return h("nav", { class: "panel glass list", "aria-label": title },
    ring("left"),
    h("h2", {}, title),
    items.length ? h("ul", {}, items.map((item) => h("li", {},
      h("button", { type: "button", "data-key": item.key, "aria-current": item.key === selected && "true", onclick: () => onselect(item.key) },
        item.mark && icon(item.mark),
        h("span", { class: "grow" }, h("b", {}, item.label), item.note && h("small", {}, item.note)),
        item.chip)))) : h("p", { class: "empty" }, empty),
    footer && h("div", { class: "footer" }, footer));
}

/** The dark panel with tabs down its side. Each tab: {key, label, body: () => nodes}. */
export function tabbed(title, tabs) {
  const body = h("div", { class: "tab-body", role: "tabpanel", id: "tab-body", tabindex: "0" });
  const buttons = tabs.map((tab, index) => h("button", {
    type: "button", role: "tab", id: `tab-${tab.key}`, "aria-controls": "tab-body", onclick: () => show(index),
    onkeydown: (event) => {
      const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      show((index + step + tabs.length) % tabs.length, true);
    },
  }, tab.label));
  function show(index, focus) {
    buttons.forEach((node, at) => { node.setAttribute("aria-selected", at === index); node.tabIndex = at === index ? 0 : -1; });
    if (focus) buttons[index].focus();
    body.setAttribute("aria-labelledby", buttons[index].id);
    body.replaceChildren(...[tabs[index].body()].flat());
  }
  show(0);
  const node = panel("deep", { class: "tabbed", glow: "low" },
    h("div", { class: "tabs" }, h("h2", {}, title), h("div", { role: "tablist", "aria-label": title, "aria-orientation": "vertical" }, buttons)),
    body);
  node.show = (key) => show(tabs.findIndex((tab) => tab.key === key));
  return node;
}

export const chip = (text, kind, mark) => h("span", { class: `chip ${kind}` }, mark && icon(mark), text);

export const STATUS = {
  PENDING: () => chip("Waiting", "wait", "wait"), APPROVED: () => chip("Approved", "yes", "yes"), ACTIVE: () => chip("Active", "yes", "yes"),
  DECLINED: () => chip("Declined", "no", "no"), CLOSED: () => chip("Closed", "off"), DISABLED: () => chip("Switched off", "off"),
};

/** What to say under a project's name in a list. */
export const standing = (project, otherwise) => ({ PENDING: "Waiting for approval", DECLINED: "Declined", CLOSED: "Closed" }[project.status] ?? otherwise);

export function meter(used, limit, label) {
  const bar = h("i", {});
  bar.style.width = `${Math.min(100, (100 * used) / limit)}%`;
  return h("div", { class: "meter" }, h("span", {}, label), h("div", { class: "track", "aria-hidden": "true" }, bar));
}

export function table(headings, rows) {
  return h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Table" }, h("table", {},
    h("thead", {}, h("tr", {}, headings.map((text) => h("th", { scope: "col" }, text)))),
    h("tbody", {}, rows.map((cells) => h("tr", {}, cells.map((cell) => h("td", {}, cell)))))));
}

/** Redraw part of a page without losing the keyboard's place in it. */
export function redraw(root, ...children) {
  const key = root.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  root.replaceChildren(...children.flat(Infinity).filter(Boolean));
  if (key) root.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus();
}
