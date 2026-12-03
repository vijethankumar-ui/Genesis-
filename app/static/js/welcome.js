// The front door: what GENESIS is, signing in and joining.

import { post, signIn } from "./api.js";
import { button, field, form, h, icon, list, panel, redraw, say } from "./ui.js";
import { scene } from "./scene.js";

const SLIDES = [
  ["morning", "You choose what your genome is used for",
    "Say yes to the kinds of research you care about, and pick an end date. You can change your mind whenever you like, and it takes effect straight away."],
  ["day", "Researchers ask one question at a time",
    "They get a single answer, like yes or no. They never see or download your genome, and there's a limit to how much anyone can ask about you."],
  ["evening", "You can see every question",
    "Who asked, what they asked about, and whether they got an answer. It's all waiting for you here."],
];

const CHECKS = [["login", "Sign-in"], ["project", "Project"], ["consent", "Permission"], ["vault", "Vault"], ["limit", "Limit"], ["answer", "Answer"]];

/** The six checks as a row of steps. ``stoppedAt`` shows how far a question got (null: all the way). */
export function path({ stoppedAt } = {}) {
  const stop = stoppedAt === undefined ? -1 : stoppedAt === null ? CHECKS.length : CHECKS.findIndex(([key]) => key === stoppedAt);
  return h("ol", { class: "path" }, CHECKS.map(([key, label], at) => {
    const state = stop < 0 ? "idle" : at < stop ? "passed" : at === stop ? "stopped" : "missed";
    const words = { passed: "passed", stopped: "stopped here", missed: "not reached" }[state];
    return h("li", { class: state }, h("i", {}, icon(state === "passed" ? "yes" : state === "stopped" ? "no" : key)), h("b", {}, label), words && h("small", {}, words));
  }));
}

const NEW_PASSWORD = { type: "password", minlength: 10, autocomplete: "new-password", hint: "At least 10 characters. A few random words work well." };

export function hero({ title, text, extra, time, small = true, controls }) {
  return panel("light", { class: `hero ${small ? "small" : ""}`, glow: "high" },
    h("div", { class: "words" }, h("h1", {}, title), [text].flat().map((part) => (typeof part === "string" ? h("p", {}, part) : part)), extra),
    h("div", { class: "frame" }, scene(time), controls));
}

function slideshow() {
  let at = 0;
  const title = h("h1", {});
  const text = h("p", { "aria-live": "polite" });
  const dots = h("div", { class: "dots" }, SLIDES.map(([, label], index) =>
    h("button", { type: "button", "aria-label": label, onclick: () => show(index) })));
  const arrow = (side, step) => h("button", { type: "button", class: `arrow ${side}`, "aria-label": step > 0 ? "Next" : "Previous", onclick: () => show((at + step + SLIDES.length) % SLIDES.length) }, icon(side));
  const node = hero({ title: "", text: text, small: false, controls: [arrow("left", -1), arrow("right", 1)] });
  node.querySelector("h1").replaceWith(title);
  node.querySelector(".words").append(button("Join GENESIS", () => {
    document.querySelector('[data-key="participant"]').click();
    document.getElementById("door").scrollIntoView({ behavior: "smooth" });
  }, { kind: "pink" }));
  node.append(dots);
  function show(index) {
    at = index;
    title.textContent = SLIDES[at][1];
    text.textContent = SLIDES[at][2];
    node.querySelector(".scene").dataset.time = SLIDES[at][0];
    [...dots.children].forEach((dot, n) => dot.setAttribute("aria-current", n === at));
  }
  show(0);
  return node;
}

function door(enter) {
  const root = h("div", { class: "pair", id: "door" });
  const ways = [
    { key: "sign-in", label: "Sign in", note: "If you have an account", mark: "login" },
    { key: "participant", label: "Join as a participant", note: "You need a joining code", mark: "consent" },
    { key: "researcher", label: "Join as a researcher", note: "An admin approves you first", mark: "project" },
    { key: "reset", label: "I have a reset code", note: "To set a new password", mark: "key" },
  ];
  const join = (role, after) => async (values) => {
    await post("/auth/join", { role, ...values });
    await signIn(values.email, values.password);
    say(after);
    await enter();
  };
  const forms = {
    "sign-in": () => ["Welcome back", "", h("div", { class: "beside" }, form([
      field("Email", "email", { type: "email", autocomplete: "username" }),
      field("Password", "password", { type: "password", autocomplete: "current-password" }),
    ], "Sign in", async ({ email, password }) => { await signIn(email, password); await enter(); }),
      h("p", { class: "aside" }, icon("consent"), "New here? Choose one of the ways to join."))],
    participant: () => ["Take part in research", "The team looking after your genome gives you a joining code. It connects your account to your own record.", form([
      field("Joining code", "code", { autocomplete: "off", placeholder: "ABCD-EFGH-JKLM-NPQR", class: "mono" }),
      field("Your name", "name", { autocomplete: "name" }),
      field("Email", "email", { type: "email", autocomplete: "username" }),
      field("Choose a password", "password", NEW_PASSWORD),
    ], "Join", join("participant", "Welcome! Nothing is shared until you say so."), { class: "paired" })],
    researcher: () => ["Ask questions for your research", "An admin checks who you are before you can ask anything.", form([
      field("Your name", "name", { autocomplete: "name" }),
      field("Where you work", "organisation", { autocomplete: "organization" }),
      field("Work email", "email", { type: "email", autocomplete: "username" }),
      field("Choose a password", "password", NEW_PASSWORD),
    ], "Ask to join", join("researcher", "Thank you. An admin will look at this soon."), { class: "paired" })],
    reset: () => ["Set a new password", "Forgotten it? An admin can give you a reset code.", form([
      field("Email", "email", { type: "email", autocomplete: "username" }),
      field("Reset code", "code", { autocomplete: "off", placeholder: "ABCD-EFGH-JKLM-NPQR", class: "mono" }),
      field("New password", "new", NEW_PASSWORD),
    ], "Save password", async (values) => { await post("/auth/reset", values); say("Your new password is saved. You can sign in with it now."); show("sign-in"); }, { class: "paired" })],
  };
  function show(key) {
    const [title, text, body] = forms[key]();
    redraw(root, list("Come in", ways, key, show), panel("light", { class: "detail", glow: "right" }, h("h2", {}, title), text && h("p", {}, text), body));
  }
  show("sign-in");
  return root;
}

export const welcome = ({ enter }) => [slideshow(), door(enter)];
