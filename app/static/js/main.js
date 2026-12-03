// Who is here, which page they are on, and the frame around it.

import { get, savedKeys, signOut } from "./api.js";
import { h, icon, say } from "./ui.js";
import { timeOfDay } from "./scene.js";
import { welcome } from "./welcome.js";
import { account, waiting } from "./account.js";
import * as participant from "./participant.js";
import * as researcher from "./researcher.js";
import * as admin from "./admin.js";

const PAGES = {
  participant: { "": ["My permissions", participant.permissions], questions: ["Questions about me", participant.questions] },
  researcher: { "": ["Ask", researcher.ask], projects: ["Projects", researcher.projects], answers: ["Answers", researcher.answers] },
  admin: { "": ["Home", admin.home], projects: ["Projects", admin.projects], people: ["People", admin.people], log: ["Audit log", admin.log] },
};
const ACCOUNT = { account: ["My account", account] };

let user = null;
let drawing = 0;

function pagesFor() {
  if (!user) return { "": ["Welcome", welcome] };
  return { ...(user.status === "ACTIVE" ? PAGES[user.role] : { "": ["Home", waiting] }), ...ACCOUNT };
}

function greeting() {
  if (!user) return "Researchers can ask. Your genome stays home.";
  return `Good ${{ night: "evening", day: "afternoon" }[timeOfDay()] ?? timeOfDay()}, ${user.name.split(" ")[0]}`;
}

function bar(pages, here) {
  const link = (key, [label], mark) => h("a", { href: `#/${key}`, "aria-current": key === here && "page" }, mark && icon(mark), h("span", { class: mark && "word" }, label));
  if (!user) {
    const jump = (id, label) => h("a", { href: "#/", onclick: () => document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }) }, label);
    return [link("", ["Home"]), h("span", { class: "grow" }), jump("door", "Sign in")];
  }
  return [
    Object.entries(pages).filter(([key]) => key !== "account").map(([key, page]) => link(key, page)),
    h("span", { class: "grow" }), link("account", [user.name], "login"),
    h("button", { type: "button", onclick: leave }, icon("leave"), h("span", { class: "word" }, "Sign out")),
  ].flat();
}

async function draw({ focus = true } = {}) {
  const turn = ++drawing;
  const pages = pagesFor();
  const key = location.hash.replace(/^#\/?/, "").split("/")[0];
  const here = key in pages ? key : "";
  const [title, page] = pages[here];
  document.getElementById("greeting").textContent = greeting();
  document.getElementById("bar").replaceChildren(...bar(pages, here));
  document.title = user ? `${title} · GENESIS` : "GENESIS";

  const main = document.getElementById("main");
  main.setAttribute("aria-busy", "true");
  let content;
  try { content = await page({ user, enter, refresh: () => draw({ focus: false }) }); }
  catch (problem) {
    content = h("section", { class: "panel light" }, h("h1", {}, "This page didn't load"), h("p", {}, problem.message),
      h("button", { type: "button", class: "button pink", onclick: () => draw() }, "Try again"));
  }
  if (turn !== drawing) return;  // they have already gone somewhere else
  main.removeAttribute("aria-busy");
  main.replaceChildren(...[content].flat());
  if (focus) {
    window.scrollTo(0, 0);
    const heading = main.querySelector("h1");
    if (heading) { heading.tabIndex = -1; heading.focus({ preventScroll: true }); }
  }
}

/** Someone has just signed in. */
async function enter() {
  user = await get("/auth/me");
  if (location.hash.length > 2) location.hash = "#/";
  else await draw();
}

async function leave() {
  await signOut();
  user = null;
  if (location.hash.length > 2) location.hash = "#/";
  else await draw();
}

window.addEventListener("hashchange", () => draw());
window.addEventListener("signed-out", () => {
  if (!user) return;
  user = null;
  say("Your sign-in has ended. Please sign in again.", "problem");
  draw();
});

if (await savedKeys()) user = await get("/auth/me").catch(() => null);
await draw({ focus: false });
