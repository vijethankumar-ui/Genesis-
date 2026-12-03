// A participant's pages: what they allow, and who has asked about them.

import { get, post } from "./api.js";
import { button, chip, day, dialog, field, form, h, icon, list, meter, panel, plural, redraw, say, tabbed, when } from "./ui.js";
import { hero } from "./welcome.js";

const ABOUT = {
  cancer_research: "Finding out why some people get cancer and others don't, and how to catch it earlier.",
  medicine_response: "Finding out why the same medicine helps one person, does nothing for another, and makes a third feel ill.",
  organ_health: "Finding out why livers and kidneys stop working well, and who could be helped sooner.",
  ancestry_research: "Learning how people moved and mixed over thousands of years. This is about history, not health.",
};
const PERIODS = [["6", "6 months"], ["12", "1 year"], ["24", "2 years"], ["48", "4 years"]];
const REFUSED = {
  consent: "Refused: you hadn't said yes to this", limit: "Refused: they had no questions left",
  vault: "Refused: your record failed its safety check", answer: "No reading for this in your record",
};

function outcome(question) {
  return question.stopped_at ? chip(REFUSED[question.stopped_at] ?? "Refused", "no", "no") : chip("Answered", "yes", "yes");
}

function rows(questions, { short } = {}) {
  return h("ul", { class: "questions" }, questions.map((q) => h("li", {},
    h("div", { class: "grow" },
      h("b", {}, q.about ?? `A spot on chromosome 22 (${q.variant_id})`),
      !short && h("span", {}, `${q.organisation}, for “${q.project}”`),
      h("small", {}, (short ? [q.organisation, when(q.asked_at)] : [when(q.asked_at), q.gene && `${q.gene} gene, ${q.variant_id}`]).filter(Boolean).join(" · "))),
    outcome(q))));
}

function summary(purposes) {
  const yes = purposes.filter((p) => p.policy_id);
  if (!yes.length) return ["Nobody can ask about you", "You haven't said yes to any research, so every question about you is refused. Have a look below and see if anything feels right."];
  const names = yes.map((p) => p.label.toLowerCase());
  return [yes.length === purposes.length ? "You share with all kinds of research here" : `You share with ${plural(yes.length, "kind")} of research`,
    `You've said yes to ${new Intl.ListFormat("en").format(names)}. Questions for anything else are refused.`];
}

export async function permissions({ refresh }) {
  const [{ purposes, most_questions }, asked] = await Promise.all([get("/consents"), get("/consents/questions")]);
  const root = h("div", { class: "pair" });
  let selected = history.state?.purpose ?? purposes[0].purpose;

  const allow = (purpose, label) => form([
    field("For how long?", "months", { as: "select", options: PERIODS, value: "12" }),
  ], label, async ({ months }) => {
    const until = new Date();
    until.setMonth(until.getMonth() + Number(months));
    await post("/consents", { approved_purpose: purpose.purpose, expiry_date: until.toISOString() });
    say(`You've said yes to ${purpose.label.toLowerCase()} until ${day(until)}.`);
    await refresh();
  }, { class: "inline" });

  async function stop(purpose) {
    const sure = await dialog(`Stop sharing for ${purpose.label.toLowerCase()}?`,
      ["New questions will be refused straight away. Answers researchers already have can't be taken back.", "You can say yes again at any time."],
      { confirm: "Stop sharing", close: "Keep sharing" });
    if (!sure) return;
    await post(`/consents/${purpose.policy_id}/revoke`);
    say("Done. Nobody can ask about you for this any more.");
    await refresh();
  }

  function detail(purpose) {
    const on = Boolean(purpose.policy_id);
    return panel("light", { class: "detail", glow: "right" },
      h("div", { class: "row between" }, h("h2", {}, purpose.label), on ? chip("Sharing", "yes", "yes") : chip("Not sharing", "off")),
      h("p", {}, ABOUT[purpose.purpose]),
      on ? [
        h("p", {}, "You've said yes until ", h("b", {}, day(purpose.until)), ". After that it stops by itself."),
        meter(purpose.answered, most_questions, `${plural(purpose.answered, "question")} answered so far. The most there can ever be is ${most_questions}.`),
        h("details", {}, h("summary", {}, "Change the end date"), allow(purpose, "Save")),
        h("div", { class: "row" }, button("Stop sharing", () => stop(purpose), { kind: "soft" })),
      ] : [
        h("p", {}, `If you say yes, approved projects of this kind can ask up to ${most_questions} questions about you in total.`),
        allow(purpose, "Yes, share for this"),
      ]);
  }

  function draw(key) {
    selected = key;
    history.replaceState({ purpose: key }, "");
    redraw(root, list("What I share", purposes.map((p) => ({
      key: p.purpose, label: p.label, mark: p.purpose, note: p.policy_id ? `Until ${day(p.until)}` : "Not sharing",
      chip: p.policy_id && h("span", { class: "lamp", role: "img", "aria-label": "Sharing" }),
    })), selected, draw), detail(purposes.find((p) => p.purpose === key)));
  }
  draw(selected);

  const [title, text] = summary(purposes);
  const more = tabbed("Good to know", [
      { key: "latest", label: "Latest questions", body: () => (asked.length
        ? [rows(asked.slice(0, 3), { short: true }), h("a", { class: "more", href: "#/questions" }, "See them all")]
        : h("p", { class: "empty" }, "Nobody has asked about you yet. When someone does, you'll see it here.")) },
      { key: "see", label: "What researchers see", body: () => [h("h3", {}, "One small answer at a time"),
        h("p", {}, "A researcher picks one spot in the genome and asks if you carry a certain version of it. They get back yes, no or unknown, next to your research ID.")] },
      { key: "never", label: "What they never see", body: () => [h("h3", {}, "Your name, your email or your genome"),
        h("p", {}, "Your genome stays encrypted here. Nobody can browse it or download it, and your research ID isn't linked to your name in anything a researcher can open.")] },
  ]);
  if (!asked.length) more.show("see");
  return [hero({ title, text }), root, more];
}

export async function questions() {
  const asked = await get("/consents/questions");
  const answered = asked.filter((q) => !q.stopped_at).length;
  return [
    hero({
      title: "Questions about me",
      text: asked.length ? `${plural(asked.length, "question")} so far. ${answered} ${answered === 1 ? "was" : "were"} answered and ${asked.length - answered} refused.`
        : "Nobody has asked about you yet. When someone does, you'll see who it was and what they wanted to know.",
    }),
    asked.length ? panel("light", { glow: "right" }, h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Questions about me" }, rows(asked)),
      h("p", { class: "aside" }, icon("answer"), "The answers aren't shown here. A genetic result can be worrying or easy to misread, so it's best heard from someone who can explain it, like a doctor or a genetic counsellor.")) : null,
  ].filter(Boolean);
}
