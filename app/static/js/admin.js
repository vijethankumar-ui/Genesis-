// An admin's pages: approvals, people, projects and the audit log.

import { get, post } from "./api.js";
import { STATUS, button, chip, day, dialog, field, form, h, icon, list, number, panel, plural, redraw, say, showCode, standing, tabbed, table, when } from "./ui.js";
import { hero } from "./welcome.js";

const ROLES = { participant: "Participant", researcher: "Researcher", admin: "Admin" };
const facts = (pairs) => h("dl", {}, pairs.filter(([, value]) => value).map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value))));

async function joiningCode() {
  const code = await post("/admin/participant-codes");
  await showCode("A new joining code", code, `Give this to the person whose genome is ${code.participant_id}, and nobody else. It connects their account to that record.`);
}

const setStatus = async (person, status, refresh) => {
  if (status === "DISABLED" && !(await dialog(`Switch off ${person.name}'s account?`, "They'll be signed out straight away. You can switch it back on later.", { confirm: "Switch off" }))) return;
  await post(`/admin/accounts/${person.account_id}/status`, { status });
  say(status === "ACTIVE" ? `${person.name} can use GENESIS now.` : `${person.name}'s account is switched off.`);
  await refresh();
};

function decide(project, refresh) {
  const send = (decision, words) => async ({ note }) => {
    await post(`/projects/${project.project_id}/decision`, { decision, note: note.trim() || null });
    say(words);
    await refresh();
  };
  const note = (hint) => field("A note for the team", "note", { required: false, maxlength: 300, hint });
  if (project.status === "PENDING") {
    return [form([note("You don't have to write one if you're approving it.")], "Approve", send("APPROVED", "The project is approved. The team can start asking."), { class: "inline" }),
      h("details", {}, h("summary", {}, "Say no instead"), form([field("Why not?", "note", { id: "f-why", maxlength: 300 })], "Decline", send("DECLINED", "The team will see your note."), { kind: "soft", class: "inline" }))];
  }
  if (project.status !== "APPROVED") return null;
  return h("details", {}, h("summary", {}, "Close this project"), form([note("The team keeps its answers, but can't ask anything new.")], "Close it", send("CLOSED", "The project is closed."), { kind: "soft", class: "inline" }));
}

const projectDetail = (project, refresh) => panel("light", { class: "detail", glow: "right" },
  h("div", { class: "row between" }, h("h2", {}, project.title), STATUS[project.status]()),
  h("p", {}, project.summary),
  facts([["Kind of research", project.purpose_label], ["From", `${project.owner}, ${project.organisation}`], ["Team", project.members.map((m) => m.name).join(", ")],
    ["Could ask about", plural(project.people, "person", "people")], ["Proposed", day(project.created_at)], ["Note", project.note]]),
  decide(project, refresh));

// --- Home ----------------------------------------------------------------------------
export async function home({ refresh }) {
  const [overview, accounts, projects] = await Promise.all([get("/admin/overview"), get("/admin/accounts"), get("/projects")]);
  const waiting = [
    ...accounts.filter((a) => a.status === "PENDING").map((a) => ({ key: a.account_id, label: a.name, note: `New ${ROLES[a.role].toLowerCase()}`, mark: "login", person: a })),
    ...projects.filter((p) => p.status === "PENDING").map((p) => ({ key: p.project_id, label: p.title, note: "New project", mark: p.purpose, project: p })),
  ];
  const root = h("div", { class: "pair" });

  function draw(key) {
    const item = waiting.find((one) => one.key === key);
    redraw(root, list("Waiting for you", waiting, key, draw, { empty: "Nothing right now. Enjoy the quiet.", footer: button("New joining code", joiningCode, { kind: "pink", mark: "key" }) }),
      !item ? panel("light", { class: "detail", glow: "right" }, h("h2", {}, "All caught up"), h("p", {}, "New researchers and projects show up here when they need a decision."),
        h("p", {}, "To let someone take part, make a joining code and give it to them in person.", overview.places ? ` There ${overview.places === 1 ? "is" : "are"} ${plural(overview.places, "free place")}.` : " There are no free places left."))
        : item.project ? projectDetail(item.project, refresh)
          : panel("light", { class: "detail", glow: "right" }, h("h2", {}, item.person.name),
            h("p", {}, "Check that this is a real person who works where they say, for example by ringing the place. Then switch their account on."),
            facts([["Works at", item.person.organisation], ["Email", item.person.email], ["Asked", when(item.person.created_at)]]),
            h("div", { class: "row" }, button("Approve", () => setStatus(item.person, "ACTIVE", refresh), { kind: "pink" }), button("Say no", () => setStatus(item.person, "DISABLED", refresh)))));
  }
  draw(waiting[0]?.key);

  const figure = (value, label) => h("div", { class: "figure" }, h("b", {}, number(value)), h("span", {}, label));
  return [
    hero({ title: waiting.length ? `${plural(waiting.length, "thing")} to look at` : "Everything is calm",
      text: `${plural(overview.answered, "question")} answered and ${number(overview.refused)} refused so far. ${plural(overview.researchers, "researcher")} can ask.` }),
    root,
    tabbed("The data", [
      { key: "numbers", label: "In numbers", body: () => h("div", { class: "figures" }, figure(overview.samples, "genomes"), figure(overview.variants, "spots in each genome"), figure(overview.agreeing, "people sharing for something"), figure(overview.places, "free places for new participants")) },
      { key: "source", label: "Where it's from", body: () => [h("h3", {}, "Real genomes, made-up permissions"),
        h("p", {}, "The genomes come from the 1000 Genomes Project (phase 3, chromosome 22). Those volunteers agreed that anyone may use their data, and nobody knows their names."),
        h("p", {}, `They never used this app, so the permissions of ${number(overview.simulated)} of them are made up to have something to work with. Only people who join here make real choices.`)] },
      { key: "safe", label: "How it's kept", body: () => [h("h3", {}, "Locked, signed and counted"),
        h("p", {}, "Each record is encrypted and signed, and it's only opened after every check has passed. Admins can't ask questions or read answers.")] },
    ]),
  ];
}

// --- Projects ------------------------------------------------------------------------
let chosen = null;
export async function projects({ refresh }) {
  const all = await get("/projects");
  if (!all.length) return hero({ title: "No projects yet", text: "When a researcher proposes one, you'll find it here." });
  const root = h("div", { class: "pair" });
  function draw(key) {
    chosen = key;
    redraw(root, list("All projects", all.map((p) => ({ key: p.project_id, label: p.title, note: standing(p, p.organisation), mark: p.purpose })), key, draw),
      projectDetail(all.find((p) => p.project_id === key), refresh));
  }
  draw((all.find((p) => p.project_id === chosen) ?? all[0]).project_id);
  return [h("h1", { class: "over" }, "Projects"), root];
}

// --- People --------------------------------------------------------------------------
export async function people({ user, refresh }) {
  const accounts = await get("/admin/accounts");
  const actions = (person) => (person.account_id === user.account_id ? "That's you" : h("div", { class: "row" },
    person.status === "ACTIVE" ? button("Switch off", () => setStatus(person, "DISABLED", refresh)) : button(person.status === "PENDING" ? "Approve" : "Switch on", () => setStatus(person, "ACTIVE", refresh)),
    person.status !== "PENDING" && button("Reset code", async () => {
      const code = await post(`/admin/accounts/${person.account_id}/reset-code`);
      await showCode(`A reset code for ${person.name}`, code, "Make sure it's really them before you pass this on. They use it on the front page to set a new password.");
    })));
  return [
    h("h1", { class: "over" }, "People"),
    panel("light", { glow: "right" },
      h("div", { class: "row between" }, h("h2", {}, plural(accounts.length, "account")), button("New joining code", joiningCode, { kind: "pink", mark: "key" })),
      table(["Name", "Role", "Where", "Status", ""], accounts.map((a) => [
        h("div", {}, h("b", {}, a.name), h("small", {}, a.email)), ROLES[a.role], a.organisation ?? a.participant_id ?? "", STATUS[a.status](), actions(a)]))),
  ];
}

// --- Audit log -----------------------------------------------------------------------
const EVENTS = {
  ACCOUNT_CREATED: "Account created", ACCOUNT_ACTIVE: "Account switched on", ACCOUNT_DISABLED: "Account switched off", SIGNED_IN: "Signed in", SIGN_IN_FAILED: "Wrong password",
  PASSWORD_CHANGED: "Password changed", RESET_CODE_ISSUED: "Reset code made", JOINING_CODE_ISSUED: "Joining code made", AUTHORIZATION: "Permission checked", VAULT_REFUSED: "Record stayed locked",
  CONSENT_GIVEN: "Said yes to sharing", CONSENT_WITHDRAWN: "Stopped sharing", PROJECT_PROPOSED: "Project proposed", PROJECT_APPROVED: "Project approved", PROJECT_DECLINED: "Project declined",
  PROJECT_CLOSED: "Project closed", PROJECT_MEMBER_ADDED: "Colleague added", ANSWERS_DOWNLOADED: "Answers downloaded", DATA_LOADED: "Genome data loaded", SIMULATED_CONSENT_LOADED: "Made-up permissions loaded",
};

export async function log() {
  const body = h("div", {});
  const result = h("p", { class: "quiet", role: "status" }, "Each entry is tied to the one before it, so changing or removing one breaks the chain.");
  let entries = await get("/admin/audit");
  const more = button("Show older entries", async () => {
    const older = await get(`/admin/audit?before=${entries.at(-1).id}`);
    entries = [...entries, ...older];
    show(older.length === 50);
  });
  function show(isMore) {
    body.replaceChildren(table(["No.", "When", "What", "Who", "About", ""], entries.map((e) => [
      String(e.id), when(e.timestamp), h("div", {}, h("b", {}, EVENTS[e.action] ?? e.action), e.reason && h("small", {}, e.reason)), e.actor ?? "", e.subject === "group" ? "The group" : e.subject ?? "",
      e.decision === "DENY" ? chip("Refused", "no", "no") : e.decision === "PERMIT" ? chip("Allowed", "yes", "yes") : ""])));
    more.hidden = !isMore;
  }
  show(entries.length === 50);
  return [
    h("h1", { class: "over" }, "Audit log"),
    panel("light", { glow: "right" },
      h("div", { class: "row between" }, result, button("Check the log", async () => {
        const { ok, checked, broken_at } = await post("/admin/audit/verify");
        result.className = ok ? "result good" : "result bad";
        result.replaceChildren(icon(ok ? "yes" : "no"), ok ? `All ${number(checked)} entries are exactly as they were written.` : `Entry ${broken_at} has been changed, or something before it is missing.`);
      }, { kind: "pink" })),
      body, h("div", { class: "row" }, more)),
  ];
}
