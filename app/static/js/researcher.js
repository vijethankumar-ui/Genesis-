// A researcher's pages: asking, projects, and the answers so far.

import { download, get, post } from "./api.js";
import { STATUS, button, chip, day, field, form, h, icon, list, meter, number, panel, plural, redraw, say, standing, tabbed, table, when } from "./ui.js";
import { hero, path } from "./welcome.js";

let chosen = null;  // the project they were last working on

const listed = (projects) => projects.map((p) => ({ key: p.project_id, label: p.title, note: standing(p, p.purpose_label), mark: p.purpose }));
const pick = (projects) => projects.find((p) => p.project_id === chosen) ?? projects[0];

function noProjects(approvedOnly) {
  return hero({
    title: approvedOnly ? "Your project is on its way" : "Start with a project", small: false,
    text: approvedOnly ? "An admin is looking at it. As soon as it's approved, you can ask questions here."
      : "Every question belongs to a project with one purpose. Tell us what you want to find out, and an admin will look at it.",
    extra: h("a", { class: "button pink", href: "#/projects" }, approvedOnly ? "See my projects" : "Propose a project"),
  });
}

// --- Asking --------------------------------------------------------------------------
/** A search box over a short list of choices, one of which can be picked. */
function chooser({ label, name, placeholder, search, choice, onpick, none }) {
  const options = h("div", { class: `choices ${name}`, role: "radiogroup", "aria-label": label });
  const input = h("input", { type: "search", id: `s-${name}`, placeholder, autocomplete: "off", maxlength: 50 });
  let turn = 0, timer;
  async function look() {
    const mine = ++turn;
    let found;
    try { found = await search(input.value.trim()); } catch (problem) { say(problem.message, "problem"); return; }
    if (mine !== turn) return;
    options.replaceChildren(...(found.length ? found.map((item) => {
      const { value, body } = choice(item);
      return h("label", {}, h("input", { type: "radio", name, value, required: true, onchange: () => onpick(item) }), h("span", {}, body));
    }) : [h("p", { class: "empty" }, none)]));
    onpick(null);
  }
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(look, 200); });
  input.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); });
  look();
  return h("div", { class: "field" }, h("label", { for: `s-${name}` }, label), input, options);
}

const sentence = (variant, reply, who) => {
  const version = `the ${variant.alternate} version of ${variant.variant_id}`;
  if (reply.query_type === "variant_count") {
    const people = `about ${number(reply.group_size)} people`;
    return reply.result === null ? ["Fewer than 5", `of ${people} carry ${version}. Very small counts are hidden, because they could point to someone.`]
      : [`About ${number(reply.result)}`, `of ${people} carry ${version}. That's about ${Math.round((100 * reply.result) / reply.group_size)}%. Counts are blurred a little so they can't point to anyone.`];
  }
  return {
    true: ["Yes", `${who} carries at least one copy of ${version}.`],
    false: ["No", `${who} doesn't carry ${version}. Both copies have the reference letter, ${variant.reference}.`],
    null: ["Unknown", `There's no clear reading for ${who} at ${variant.variant_id}.`],
  }[String(reply.result)];
};

export async function ask() {
  const projects = await get("/projects");
  const open = projects.filter((p) => p.status === "APPROVED");
  if (!open.length) return noProjects(projects.some((p) => p.status === "PENDING"));

  const root = h("div", { class: "pair wide" });
  const heading = hero({ title: "Ask a question", text: "" });
  let outcome = null;
  const answer = tabbed("Your answer", [
    { key: "now", label: "Answer", body: () => outcome ?? [h("h3", {}, "Your answer will appear here"), h("p", {}, "Every question goes through these six checks first."), path()] },
    { key: "recent", label: "Latest answers", body: () => recent },
  ]);
  const recent = h("div", {});
  answer.setAttribute("aria-live", "polite");

  async function loadRecent(project) {
    const rows = (await get(`/projects/${project.project_id}/questions`)).slice(0, 5);
    recent.replaceChildren(rows.length ? latest(rows) : h("p", { class: "empty" }, "No questions yet for this project."));
  }

  function draw(id) {
    chosen = id;
    const project = pick(open);
    heading.querySelector(".words p").textContent = `${plural(project.people, "person", "people")} said yes to ${project.purpose_label.toLowerCase()}, so this project can ask about them.`;
    outcome = null;
    answer.show("now");
    loadRecent(project).catch(() => {});

    let person = null, variant = null, about = "person";
    const left = h("div", { class: "left-over" });
    const who = chooser({
      label: "Who?", name: "person", placeholder: "Search, like P-0042", none: "Nobody with that ID said yes to this kind of research.",
      search: (text) => get(`/projects/${project.project_id}/participants?search=${encodeURIComponent(text)}`),
      choice: (id) => ({ value: id, body: id }),
      onpick: (id) => { person = id; showLeft(); },
    });
    const group = h("div", { class: "field", hidden: true }, h("span", { class: "label" }, "Who?"),
      h("p", { class: "group" }, icon("people"), `Everyone who said yes to ${project.purpose_label.toLowerCase()}. You'll get a rounded count, not a list of people.`));

    async function showLeft() {
      if (about === "group") { left.replaceChildren(meter(project.group.used, project.group.limit, `${project.group.remaining} of ${project.group.limit} group questions left`)); return; }
      const id = person;
      if (!id) { left.replaceChildren(h("p", { class: "quiet" }, "Your team has 10 questions for each person.")); return; }
      const budget = await get(`/projects/${project.project_id}/participants/${encodeURIComponent(id)}/budget`).catch(() => null);
      if (id === person && about === "person" && budget) left.replaceChildren(meter(budget.limit - budget.remaining, budget.limit, `${budget.remaining} of ${budget.limit} questions left about ${id}`));
    }

    const kind = (value, label, mark) => h("label", {}, h("input", {
      type: "radio", name: "about", value, checked: value === "person",
      onchange: () => {
        about = value;
        who.hidden = value !== "person";
        group.hidden = value === "person";
        who.querySelectorAll("input[type=radio]").forEach((radio) => { radio.required = value === "person"; });
        showLeft();
      },
    }), h("span", {}, icon(mark), label));

    const question = form([
      h("div", { class: "switch", role: "radiogroup", "aria-label": "Ask about" }, kind("person", "One person", "login"), kind("group", "The whole group", "people")),
      h("div", { class: "columns" },
        h("div", {}, who, group),
        chooser({
          label: "Which spot in the genome?", name: "variant", placeholder: "Search by ID, gene or position", none: "Nothing matches. Try an ID like rs738409 or a gene like APOL1.",
          search: (text) => get(`/variants?search=${encodeURIComponent(text)}`),
          choice: (v) => ({ value: v.variant_id, body: [h("b", {}, v.gene ? `${v.gene} · ${v.variant_id}` : v.variant_id), h("small", {}, v.about ?? `Position ${number(v.position)}, ${v.reference} or ${v.alternate}`)] }),
          onpick: (v) => { variant = v; },
        })),
      left,
    ], "Ask", async () => {
      const asked = { variant, person: about === "person" ? person : null };
      try {
        const reply = await post("/query", { project_id: project.project_id, variant_id: variant.variant_id, ...(asked.person ? { query_type: "variant_presence", participant_id: asked.person } : { query_type: "variant_count" }) });
        const [big, text] = sentence(asked.variant, reply, asked.person);
        outcome = [h("p", { class: "big" }, big), h("p", {}, text), asked.variant.about && h("p", { class: "quiet" }, `${asked.variant.about}.${reply.result === false ? "" : " Carrying it doesn't mean someone is ill."}`), path({ stoppedAt: null })].filter(Boolean);
        if (!asked.person) project.group = { ...project.group, ...reply.budget };
      } catch (problem) {
        if (!problem.stoppedAt) throw problem;
        outcome = [h("p", { class: "big" }, "Not answered"), h("p", {}, problem.message), path({ stoppedAt: problem.stoppedAt })];
      }
      answer.show("now");
      answer.scrollIntoView({ behavior: "smooth", block: "nearest" });
      showLeft();
      loadRecent(project).catch(() => {});
    }, { class: "asking" });
    showLeft();
    redraw(root, list("My projects", listed(open), project.project_id, draw), panel("light", { class: "detail", glow: "right" }, question));
  }
  draw(pick(open).project_id);
  return [heading, root, answer];
}

// --- Projects ------------------------------------------------------------------------
export async function projects({ user, refresh }) {
  const [all, purposes] = await Promise.all([get("/projects"), get("/purposes")]);
  const root = h("div", { class: "pair" });

  const propose = () => panel("light", { class: "detail", glow: "right" }, h("h2", {}, "Propose a project"),
    h("p", {}, "An admin reads this before you can ask anything. Keep it simple, so that anyone could follow it."),
    form([
      field("Title", "title", { minlength: 3, maxlength: 100 }),
      field("What do you want to find out?", "summary", { as: "textarea", rows: 3, minlength: 10, maxlength: 600 }),
      field("Kind of research", "purpose", { as: "select", options: Object.entries(purposes), hint: "You can only ask about people who said yes to this kind." }),
    ], "Send it in", async (values) => {
      chosen = (await post("/projects", values)).project_id;
      say("Your project is on its way to an admin.");
      await refresh();
    }));

  const detail = (project) => panel("light", { class: "detail", glow: "right" },
    h("div", { class: "row between" }, h("h2", {}, project.title), STATUS[project.status]()),
    h("p", {}, project.summary),
    project.note && h("p", { class: "aside" }, icon("answer"), h("span", {}, "A note from the admin: ", project.note)),
    h("dl", {}, [["Kind of research", project.purpose_label], ["You can ask about", plural(project.people, "person", "people")], ["Proposed", day(project.created_at)],
      ["Team", project.members.map((m) => m.name).join(", ")]].map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value)))),
    project.status === "APPROVED" && meter(project.group.used, project.group.limit, `${project.group.remaining} of ${project.group.limit} group questions left`),
    project.status === "APPROVED" && project.owner_id === user.account_id && h("details", {}, h("summary", {}, "Add a colleague"),
      form([field("Their email", "email", { type: "email", hint: "They need an approved researcher account. Your team shares one set of questions." })], "Add", async ({ email }) => {
        const { name } = await post(`/projects/${project.project_id}/members`, { email });
        say(`${name} is on the project now.`);
        await refresh();
      }, { kind: "soft", class: "inline" })),
    project.status === "APPROVED" && h("div", { class: "row" }, h("a", { class: "button pink", href: "#/" }, "Ask a question")));

  function draw(key) {
    if (key !== "new") chosen = key;
    const project = key === "new" ? null : all.find((p) => p.project_id === key);
    redraw(root, list("My projects", listed(all), key, draw, { empty: "Nothing here yet.", footer: button("New project", () => draw("new"), { kind: "pink", mark: "plus" }) }),
      project ? detail(project) : propose());
  }
  draw(all.length ? pick(all).project_id : "new");
  return [h("h1", { class: "over" }, "Projects"), root];
}

// --- Answers -------------------------------------------------------------------------
function inShort(row) {
  if (row.stopped_at) return chip("Refused", "no", "no");
  const { query_type, result, group_size } = row.answer;
  if (query_type === "variant_presence") return h("b", {}, { true: "Yes", false: "No", null: "Unknown" }[String(result)]);
  return h("b", {}, result === null ? `Fewer than 5 of ${number(group_size)}` : `About ${number(result)} of ${number(group_size)}`);
}

const latest = (rows) => h("div", {}, h("ul", { class: "questions" }, rows.map((row) => h("li", {},
  h("div", { class: "grow" }, h("b", {}, [row.participant_id ?? "The group", row.gene, row.variant_id].filter(Boolean).join(" · ")), h("small", {}, `${when(row.asked_at)} · ${row.asked_by}`)),
  inShort(row)))), h("a", { class: "more", href: "#/answers" }, "See them all"));

const answersTable = (rows) => table(["When", "Who asked", "About", "Variant", "Answer"],
  rows.map((row) => [when(row.asked_at), row.asked_by, row.participant_id ?? "The group", row.gene ? `${row.gene} · ${row.variant_id}` : row.variant_id, inShort(row)]));

export async function answers() {
  const all = (await get("/projects")).filter((p) => p.status === "APPROVED" || p.status === "CLOSED");
  if (!all.length) return noProjects(false);
  const root = h("div", { class: "pair wide" });
  async function draw(key) {
    chosen = key;
    const rows = await get(`/projects/${key}/questions`);
    if (chosen !== key) return;
    redraw(root, list("My projects", listed(all), key, draw), panel("light", { class: "detail", glow: "right" },
      h("div", { class: "row between" }, h("h2", {}, pick(all).title),
        rows.length > 0 && button("Download", () => download(`/projects/${key}/questions.csv`, "genesis-answers.csv"))),
      rows.length ? answersTable(rows) : h("p", { class: "empty" }, "No questions yet for this project."),
      h("p", { class: "quiet" }, "“Yes” means at least one copy of the version asked about. Please keep downloads somewhere safe: they're genetic information.")));
  }
  await draw(pick(all).project_id);
  return [h("h1", { class: "over" }, "Answers"), root];
}
