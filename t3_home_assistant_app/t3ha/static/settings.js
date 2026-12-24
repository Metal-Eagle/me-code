"use strict";
const $ = (id) => document.getElementById(id);
const conversation = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
const STATES = { starting: "T3 Code is starting. The first time it is downloaded, which can take a few minutes.", updating: "T3 Code is being updated.", running: "T3 Code is running.", problem: "T3 Code is not running." };
const TASKS = { running: "Working", question: "Has a question", approval: "Needs approval in T3 Code", completed: "Done", failed: "Failed", interrupted: "Stopped", cancelled: "Stopped", rolled_back: "Undone", lost: "Lost track" };
const ACCESS = { "auto": "asks before risky actions", "auto-accept-edits": "edits files, asks before commands", "approval-required": "asks before every change", "full-access": "never asks", "read-only": "can only read" };
const PLAIN = ["project", "effort", "speaker", "tts", "presence", "ask_satellite", "control_address", "quiet_from", "quiet_to"];
const SWITCHES = ["auto_update", "ask_aloud", "ask_phone", "summary", "integration", "entities", "control"];
let settings = null, choices = { providers: [] }, relinking = false, accessChosen = false, chosenFor = null, lastProblem = "";

async function api(name, data) {
  const answer = await fetch(`api/${name}`, data === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  const body = await answer.json().catch(() => ({ error: `Error ${answer.status}` }));
  if (!answer.ok) throw new Error(body.error || `Error ${answer.status}`);
  return body;
}

function problem(text) { $("problem").textContent = text || ""; $("problem").hidden = !text; }

async function during(button, work) {
  button.disabled = true;
  problem("");
  try { await work(); } catch (error) { problem(error.message); } finally { button.disabled = false; }
}

function fill(select, items, value) {
  const wanted = [...items];
  if (value && ![...select.options].slice(0, 1).concat(items.map((item) => ({ value: item.id }))).some((o) => o.value === value)) wanted.push({ id: value, name: `${value} (not found now)` });
  const now = [...select.options].slice(1);
  if (now.length !== wanted.length || now.some((o, i) => o.value !== wanted[i].id || o.text !== wanted[i].name)) {
    now.forEach((option) => option.remove());
    for (const item of wanted) select.add(new Option(item.name, item.id));
  }
  select.value = value;
}

function modelKey(provider, model) { return provider && model ? JSON.stringify([provider, model]) : ""; }

function efforts(value) {
  const [provider, model] = $("model").value ? JSON.parse($("model").value) : [];
  const found = choices.providers.find((p) => p.id === provider)?.models.find((m) => m.id === model);
  fill($("effort"), (found?.efforts || []).map((e) => ({ id: e, name: e })), found?.efforts.includes(value) ? value : "");
}

const notifyName = (id) => id.replace(/^notify\./, "").replaceAll("_", " ");

/** More than one can be chosen. What was chosen but is gone stays in it, so it can be turned off. */
function several(name, items, nameless) {
  const gone = settings[name].filter((id) => !items.some((item) => item.id === id)).map((id) => ({ id, name: nameless(id) }));
  $(name).replaceChildren(...[...items, ...gone].map((item) => new Option(item.name, item.id, false, settings[name].includes(item.id))));
}

function showSettings() {
  fill($("project"), choices.projects || [], settings.project);
  fill($("model"), choices.providers.flatMap((p) => p.models.map((m) => ({ id: modelKey(p.id, m.id), name: `${m.name} (${p.name})` }))), modelKey(settings.provider, settings.model));
  efforts(settings.effort);
  fill($("speaker"), choices.entities?.media_player || [], settings.speaker);
  fill($("tts"), choices.entities?.tts || [], settings.tts);
  fill($("presence"), choices.entities?.presence || [], settings.presence);
  for (const name of ["control_address", "quiet_from", "quiet_to", "reply_seconds", "ask_again"]) $(name).value = settings[name];
  fill($("ask_satellite"), choices.entities?.assist_satellite || [], settings.ask_satellite);
  for (const name of SWITCHES) $(name).checked = settings[name];
  const known = ["stable", "nightly"].includes(settings.channel);
  $("channel").value = known ? settings.channel : "exact";
  $("exact").value = known ? "" : settings.channel;
  $("exact-label").hidden = known;
  several("notify", (choices.notify || []).map((id) => ({ id, name: notifyName(id) })), notifyName);
  several("ask_projects", choices.projects || [], () => "A project that is not found now");
}

/** What the page needs first: the state came with it, and the choices are on their way before anything is drawn. */
let first = JSON.parse(document.body.dataset.state), early = api("choices");
early.catch(() => {});

async function refresh() {
  const now = first || await api("state");
  first = null;
  $("machine-choice").hidden = now.links.length < 2 && (now.linked || !now.links.length);
  if (document.activeElement !== $("machine-id")) fill($("machine-id"), now.links, now.machine);
  $("app-version").textContent = `Version ${now.version}`;
  $("status").textContent = STATES[now.state] || now.state; $("status").hidden = now.state === "running";
  if (now.problem !== lastProblem) problem(lastProblem = now.problem);
  $("linked").hidden = !now.linked;
  const shown = now.shown.includes(now.machine), form = !now.linked || !shown || relinking;
  $("link").hidden = !form;
  $("link-help").firstElementChild.firstChild.textContent = now.linked && !shown ? "Its projects are not in T3 Code here yet. To show them, run " : "Run ";
  $("relink").hidden = form && !relinking;
  if (now.linked && now.link && !accessChosen) { accessChosen = true; $("access").value = now.link.access; }
  $("tasks-section").hidden = !now.linked;
  $("questions-section").hidden = !now.linked;
  $("questions-problem").textContent = !now.questions ? "" : shown ? `Can't see your threads now: ${now.questions}` : "To see your threads, connect your machine again with “Show projects and threads” on.";
  $("questions-problem").hidden = !now.questions;
  for (const id of ["agents-section", "control-section"]) $(id).hidden = !now.linked;
  $("integration-problem").textContent = now.integration.problem ? `Not working yet: ${now.integration.problem}` : ""; $("integration-problem").hidden = !now.integration.problem;
  $("integration-restart").hidden = now.integration.status !== "restart"; $("integration-add").hidden = now.integration.status !== "add";
  $("control-problem").textContent = now.home ? `Not working yet: ${now.home}` : ""; $("control-problem").hidden = !now.home;
  $("recent").hidden = !now.tasks.length;
  if (now.linked) {
    $("machine").textContent = now.link?.label || "Linked machine";
    const reach = !now.link ? "Not checked yet." : now.link.status === "reachable" ? "Connected." : now.link.status === "expired" ? "Has to be connected again." : "Does not answer now.";
    $("link-detail").textContent = now.link ? `${reach} A voice task there ${ACCESS[now.link.access] || now.link.access}.` : reach;
  }
  $("t3-version").textContent = now.t3 ? `Version ${now.t3}${now.newest && now.newest !== now.t3 ? (now.ahead ? `, newer than this channel has (${now.newest}). It switches when the channel catches up.` : `. Available: ${now.newest}`) : ""}` : "Not running";
  $("tasks").replaceChildren(...now.tasks.map((task) => {
    const row = document.createElement("li"), title = document.createElement("span"), state = document.createElement("span");
    title.textContent = task.title; state.textContent = TASKS[task.status] || task.status;
    row.append(title, state);
    return row;
  }));
  const wanted = `${now.state === "running"}/${now.linked}/${now.link?.label}`;
  if (chosenFor !== wanted) {
    chosenFor = wanted;
    settings = now.settings;
    const asked = early || api("choices");
    early = null;
    choices = { providers: [], ...(await asked) };
    showSettings();
    if (choices.error) problem(choices.error);
  }
}

$("link").addEventListener("submit", (event) => {
  event.preventDefault();
  during(event.submitter, async () => {
    await api("link", { address: $("address").value, code: $("code").value, access: $("access").value, show: $("show").checked });
    $("address").value = $("code").value = "";
    relinking = false; chosenFor = null;
    await refresh();
  });
});
$("access").addEventListener("change", () => { $("full-warning").hidden = $("access").value !== "full-access"; });
$("relink").addEventListener("click", () => { relinking = !relinking; refresh().then(() => { if (relinking) $("address").focus(); }).catch((error) => problem(error.message)); });
$("machine-id").addEventListener("change", (event) => {
  if (event.target.value) during(event.target, async () => { await api("machine", { id: event.target.value }); event.target.blur(); await refresh(); });
});
$("unlink").addEventListener("click", (event) => {
  if (confirm("Remove the link? Tasks that are running go on there, but you get no news about them here.\n\nTo end the sign-in there too, remove “T3 Home Assistant App” on that machine, in T3 Code under Settings > Sharing & access.")) during(event.target, async () => { await api("unlink", {}); chosenFor = null; await refresh(); });
});
$("try").addEventListener("submit", (event) => {
  event.preventDefault();
  $("answer").textContent = "…";
  during(event.submitter, async () => {
    try {
      $("answer").textContent = (await api("ask", { text: $("say").value, conversation, language: document.documentElement.lang })).text;
      $("say").value = "";
    } catch (error) { $("answer").textContent = ""; throw error; }
    await refresh();
  });
});
/** Every choice is saved at once, like T3 Code does it. */
let saving = Promise.resolve();
function save(change) {
  // One after the other, or a quick second choice could arrive before the first.
  return saving = saving.then(async () => {
    problem("");
    $("saved").textContent = "";
    try { await api("settings", change); settings = { ...settings, ...change }; $("saved").textContent = "Saved"; } catch (error) { problem(error.message); }
  });
}
for (const name of PLAIN) $(name).addEventListener("change", () => save({ [name]: $(name).value }));
for (const name of ["reply_seconds", "ask_again"]) $(name).addEventListener("change", () => save({ [name]: Number($(name).value) }));
for (const name of SWITCHES) $(name).addEventListener("change", () => save({ [name]: $(name).checked }));
$("integration").addEventListener("change", () => setTimeout(() => refresh().catch(() => {}), 1500));
for (const name of ["notify", "ask_projects"]) $(name).addEventListener("change", () => save({ [name]: [...$(name).selectedOptions].map((option) => option.value) }));
$("model").addEventListener("change", () => {
  efforts("");
  const [provider, model] = $("model").value ? JSON.parse($("model").value) : ["", ""];
  save({ provider, model, effort: "" });
});
$("channel").addEventListener("change", () => {
  const exact = $("channel").value === "exact";
  $("exact-label").hidden = !exact;
  if (exact) $("exact").focus(); else save({ channel: $("channel").value });
});
$("exact").addEventListener("change", () => save({ channel: $("exact").value.trim() }));
$("restart").addEventListener("click", (event) => {
  if (confirm("Restart Home Assistant now?\n\nYour automations and dashboards don't work for a minute or so.")) during(event.target, async () => { await api("restart", {}); $("saved").textContent = "Home Assistant restarts"; });
});
$("update").addEventListener("click", (event) => during(event.target, async () => { await api("update", {}); await refresh(); }));

const inside = window.parent !== window && window.parent.__t3?.closeSettings;
$("close").hidden = !inside;
$("close").addEventListener("click", () => inside());
if (inside) document.addEventListener("keydown", (event) => { if (event.key === "Escape") inside(); });

refresh().catch((error) => problem(error.message));
setInterval(() => refresh().catch(() => { $("status").textContent = "The app does not answer."; }), 5000);
