"use strict";
// The app's settings page. Most fields have the id of the setting they change (see settings.py), and are listed here
// by kind. Every change is saved at once, like T3 Code does it.

const TEXT_SETTINGS = [
  "project",
  "effort",
  "speaker",
  "tts",
  "ask_satellite",
  "control_address",
  "quiet_from",
  "quiet_to",
];
const NUMBER_SETTINGS = ["reply_seconds", "ask_again"];
const SWITCH_SETTINGS = ["auto_update", "ask_aloud", "ask_phone", "summary", "integration", "entities", "control"];
const LIST_SETTINGS = ["notify", "ask_projects", "speak_when", "silent_when"];

const TASK_STATUS = {
  running: "Working",
  question: "Has a question",
  approval: "Needs approval in T3 Code",
  completed: "Done",
  failed: "Failed",
  interrupted: "Stopped",
  cancelled: "Stopped",
  rolled_back: "Undone",
  lost: "Lost track",
};
const LINK_STATUS = { reachable: "Connected.", expired: "Has to be connected again." };
const ACCESS = {
  auto: "asks before risky actions",
  "auto-accept-edits": "edits files, asks before commands",
  "approval-required": "asks before every change",
  "full-access": "never asks",
  "read-only": "can only read",
};

/** The settings as they are saved, and what there is to choose from. */
let settings = null;
let choices = { providers: [] };
/** For which state of the machine `choices` was asked. Another one, or null, asks again. */
let choicesFor = null;
/** The user wants to connect again, so the form shows although there is a link. */
let relinking = false;
let accessShown = false;
let lastProblem = "";

/** The first state came with the page, and the choices are on their way before anything is drawn. */
let earlyState = firstState();
let earlyChoices = api("choices");
earlyChoices.catch(() => {}); // Whoever waits for it gets the error.

// ------------------------------------------------------------------ helpers

async function api(name, data) {
  const post = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) };
  const answer = await fetch(`api/${name}`, data === undefined ? {} : post);
  const body = await answer.json().catch(() => ({ error: `Error ${answer.status}` }));
  if (!answer.ok) throw new Error(body.error || `Error ${answer.status}`);
  return body;
}

/** Puts a text in an element, and hides the element when there is none. */
function showText(id, text) {
  $(id).textContent = text || "";
  $(id).hidden = !text;
}

const showProblem = (text) => showText("problem", text);

/** Does the work of a button, which can't be pressed again meanwhile. */
async function during(button, work) {
  button.disabled = true;
  showProblem("");
  try {
    await work();
  } catch (error) {
    showProblem(error.message);
  } finally {
    button.disabled = false;
  }
}

/** Fills a menu with { id, name } items, after its own first option. A value that is gone stays in it. */
function fillMenu(select, items, value) {
  const wanted = [...items];
  const known = [select.options[0]?.value, ...items.map((item) => item.id)];
  if (value && !known.includes(value)) wanted.push({ id: value, name: `${value} (not found now)` });
  const now = [...select.options].slice(1);
  const same =
    now.length === wanted.length &&
    now.every((option, i) => option.value === wanted[i].id && option.text === wanted[i].name);
  if (!same) {
    now.forEach((option) => option.remove());
    for (const item of wanted) select.add(new Option(item.name, item.id));
  }
  select.value = value;
}

/** Fills a menu in which more than one can be chosen. What was chosen but is gone stays, so it can be turned off. */
function fillList(name, items, nameOfGone) {
  const chosen = settings[name];
  const gone = chosen.filter((id) => !items.some((item) => item.id === id)).map((id) => ({ id, name: nameOfGone(id) }));
  const options = [...items, ...gone].map((item) => new Option(item.name, item.id, false, chosen.includes(item.id)));
  $(name).replaceChildren(...options);
}

/** In a long list, what is chosen would be hard to find back. */
const chosenFirst = (items, chosen) => [
  ...items.filter((item) => chosen.includes(item.id)),
  ...items.filter((item) => !chosen.includes(item.id)),
];

/** A model is chosen together with its provider, so the menu's value has both. */
const modelValue = (provider, model) => (provider && model ? JSON.stringify([provider, model]) : "");
const chosenModel = () => ($("model").value ? JSON.parse($("model").value) : ["", ""]);

const notifyName = (id) => id.replace(/^notify\./, "").replaceAll("_", " ");

// ------------------------------------------------------------- the settings

function showEfforts(value) {
  const [providerId, modelId] = chosenModel();
  const provider = choices.providers.find((one) => one.id === providerId);
  const efforts = provider?.models.find((one) => one.id === modelId)?.efforts || [];
  fillMenu(
    $("effort"),
    efforts.map((effort) => ({ id: effort, name: effort })),
    efforts.includes(value) ? value : "",
  );
}

function showSettings() {
  const { projects = [], providers, entities = {}, notify = [] } = choices;
  const models = providers.flatMap((provider) =>
    provider.models.map((model) => ({
      id: modelValue(provider.id, model.id),
      name: `${model.name} (${provider.name})`,
    })),
  );
  fillMenu($("project"), projects, settings.project);
  fillMenu($("model"), models, modelValue(settings.provider, settings.model));
  showEfforts(settings.effort);
  fillMenu($("speaker"), entities.media_player || [], settings.speaker);
  fillMenu($("tts"), entities.tts || [], settings.tts);
  fillMenu($("ask_satellite"), entities.assist_satellite || [], settings.ask_satellite);
  fillList(
    "notify",
    notify.map((id) => ({ id, name: notifyName(id) })),
    notifyName,
  );
  for (const name of ["speak_when", "silent_when"]) {
    fillList(name, chosenFirst(entities.on_or_home || [], settings[name]), (id) => `${id} (not found now)`);
  }
  fillList("ask_projects", projects, () => "A project that is not found now");
  for (const name of ["control_address", "quiet_from", "quiet_to", ...NUMBER_SETTINGS]) $(name).value = settings[name];
  for (const name of SWITCH_SETTINGS) $(name).checked = settings[name];

  const isChannel = ["stable", "nightly"].includes(settings.channel);
  $("channel").value = isChannel ? settings.channel : "exact";
  $("exact").value = isChannel ? "" : settings.channel;
  $("exact-label").hidden = isChannel;
}

let saving = Promise.resolve();

/** One after the other, or a quick second choice could arrive before the first. */
function save(change) {
  saving = saving.then(async () => {
    showProblem("");
    $("saved").textContent = "";
    try {
      await api("settings", change);
      settings = { ...settings, ...change };
      $("saved").textContent = "Saved";
    } catch (error) {
      showProblem(error.message);
    }
  });
}

// ------------------------------------------------- how things are right now

function showApp(state) {
  $("app-version").textContent = `Version ${state.version}`;
  showText("status", state.state === "running" ? "" : NOT_READY[state.state] || state.state);
  if (state.problem !== lastProblem) {
    lastProblem = state.problem;
    showProblem(state.problem);
  }
  showVersion(state);
}

/** Seconds since 1970, as a date and a time. */
const when = (seconds) => new Date(seconds * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

function showVersion(state) {
  const { t3, newest, ahead, checked, updated } = state;
  const isBusy = ["starting", "updating"].includes(state.state);
  const hasUpdate = Boolean(newest) && newest !== t3 && !ahead;
  const isPinned = !["stable", "nightly"].includes(state.settings.channel);
  $("t3-version").textContent = versionText(state);
  $("update").hidden = !hasUpdate;
  $("check").hidden = hasUpdate || (isPinned && newest === t3);
  $("update").disabled = $("check").disabled = isBusy;
  $("update").textContent = state.state === "updating" ? "Updating…" : "Update now";
  $("updated").textContent = updated ? when(updated) : "Not yet";
  $("checked").textContent = checked ? `Last looked for a new version: ${when(checked)}` : "";
}

function versionText({ t3, newest, ahead }) {
  if (!t3) return "Not running";
  if (!newest || newest === t3) return `Version ${t3}`;
  if (!ahead) return `Version ${t3}. Available: ${newest}`;
  return `Version ${t3}, newer than this channel has (${newest}). It switches when the channel catches up.`;
}

function showMachine(state) {
  const { linked, link, links } = state;
  // Whether T3 Code's page shows its projects and threads.
  const inT3Code = state.shown.includes(state.machine);
  const showForm = !linked || !inT3Code || relinking;

  $("machine-choice").hidden = links.length < 2 && (linked || !links.length);
  if (document.activeElement !== $("machine-id")) fillMenu($("machine-id"), links, state.machine);

  $("linked").hidden = !linked;
  if (linked) {
    $("machine").textContent = link?.label || "Linked machine";
    $("link-detail").textContent = link
      ? `${LINK_STATUS[link.status] || "Does not answer now."} A voice task there ${ACCESS[link.access] || link.access}.`
      : "Not checked yet.";
  }

  $("link").hidden = !showForm;
  $("relink").hidden = showForm && !relinking;
  $("link-help-start").textContent =
    linked && !inT3Code ? "Its projects are not in T3 Code here yet. To show them, run" : "Run";
  if (linked && link && !accessShown) {
    accessShown = true;
    $("access").value = link.access;
  }
}

function showSections(state) {
  for (const id of ["tasks-section", "questions-section", "agents-section", "control-section"]) {
    $(id).hidden = !state.linked;
  }
  const signedIn = state.shown.includes(state.machine);
  const noThreads = signedIn
    ? `Can't see your threads now: ${state.questions}`
    : "To see your threads, connect your machine again with “Show projects and threads” on.";
  showText("questions-problem", state.questions && noThreads);

  const { status, problem } = state.integration;
  showText("integration-problem", problem && `Not working yet: ${problem}`);
  $("integration-restart").hidden = status !== "restart";
  $("integration-add").hidden = status !== "add";
  showText("control-problem", state.home && `Not working yet: ${state.home}`);
}

function showTasks(tasks) {
  $("recent").hidden = !tasks.length;
  const rows = tasks.map((task) => {
    const row = document.createElement("li");
    const title = document.createElement("span");
    const status = document.createElement("span");
    title.textContent = task.title;
    status.textContent = TASK_STATUS[task.status] || task.status;
    row.append(title, status);
    return row;
  });
  $("tasks").replaceChildren(...rows);
}

/** One row for each agent. Drawn only when something changed, so a button keeps the focus. */
let agentsDrawn = "";
function showAgents(agents) {
  const now = JSON.stringify(agents);
  if (now === agentsDrawn) return;
  agentsDrawn = now;
  $("agents").replaceChildren(...agents.map(agentRow));
}

function agentRow({ id, name, installed, busy, problem }) {
  const make = (tag, className, text) => Object.assign(document.createElement(tag), { className, textContent: text });
  const button = (what, text, className = "") => {
    const made = make("button", className, text);
    made.type = "button";
    made.disabled = Boolean(busy);
    made.setAttribute("aria-label", `${text} ${name}`);
    made.addEventListener("click", () => {
      if (what === "remove" && !confirm(`Remove ${name} from this app? Its sign-in stays.`)) return;
      during(made, async () => {
        await api("agent", { id, do: what });
        await refresh();
      });
    });
    return made;
  };
  const row = make("div", "row", "");
  const text = make("span", "what", "");
  const actions = make("span", "actions", "");
  const state = { install: "Installing, one at a time. This can take a few minutes.", remove: "Removing." }[busy];
  text.append(make("span", "name", name), make("span", "hint", state || (installed ? "Installed" : "Not installed")));
  if (problem) text.append(make("span", "hint problem", problem));
  actions.append(button("install", installed ? "Update" : "Install"));
  if (installed) actions.append(button("remove", "Remove", "danger"));
  row.append(text, actions);
  return row;
}

/** The choices take longer to get, so only when they can be others. */
async function refreshChoices(state) {
  const wanted = `${state.state === "running"}/${state.linked}/${state.link?.label}`;
  if (choicesFor === wanted) return;
  choicesFor = wanted;
  settings = state.settings;
  const asked = earlyChoices || api("choices");
  earlyChoices = null;
  try {
    choices = { providers: [], ...(await asked) };
  } catch (error) {
    choicesFor = null; // Try again at the next look.
    throw error;
  }
  showSettings();
  if (choices.error) showProblem(choices.error);
}

async function refresh() {
  const state = earlyState || (await api("state"));
  earlyState = null;
  showApp(state);
  showMachine(state);
  showSections(state);
  showTasks(state.tasks);
  showAgents(state.agents);
  await refreshChoices(state);
}

// ------------------------------------------------------ connecting a machine

$("link").addEventListener("submit", (event) => {
  event.preventDefault();
  during(event.submitter, async () => {
    await api("link", {
      address: $("address").value,
      code: $("code").value,
      access: $("access").value,
      show: $("show").checked,
    });
    $("address").value = "";
    $("code").value = "";
    relinking = false;
    choicesFor = null;
    await refresh();
  });
});

$("access").addEventListener("change", () => {
  $("full-warning").hidden = $("access").value !== "full-access";
});

$("relink").addEventListener("click", async () => {
  relinking = !relinking;
  try {
    await refresh();
    if (relinking) $("address").focus();
  } catch (error) {
    showProblem(error.message);
  }
});

$("machine-id").addEventListener("change", ({ target }) => {
  if (!target.value) return;
  during(target, async () => {
    await api("machine", { id: target.value });
    target.blur();
    await refresh();
  });
});

$("unlink").addEventListener("click", ({ target }) => {
  const sure = confirm(
    "Remove the link? Tasks that are running go on there, but you get no news about them here.\n\n" +
      "To end the sign-in there too, remove “T3 Home Assistant App” on that machine, in T3 Code under " +
      "Settings > Sharing & access.",
  );
  if (!sure) return;
  during(target, async () => {
    await api("unlink", {});
    choicesFor = null;
    await refresh();
  });
});

// --------------------------------------------------------- changing settings

for (const name of TEXT_SETTINGS) $(name).addEventListener("change", () => save({ [name]: $(name).value }));
for (const name of NUMBER_SETTINGS) $(name).addEventListener("change", () => save({ [name]: Number($(name).value) }));
for (const name of SWITCH_SETTINGS) $(name).addEventListener("change", () => save({ [name]: $(name).checked }));
for (const name of LIST_SETTINGS) {
  $(name).addEventListener("change", () =>
    save({ [name]: [...$(name).selectedOptions].map((option) => option.value) }),
  );
}

// The app then copies the integration, which decides what the page says next.
$("integration").addEventListener("change", () => setTimeout(() => refresh().catch(() => {}), 1500));

$("model").addEventListener("change", () => {
  showEfforts("");
  const [provider, model] = chosenModel();
  save({ provider, model, effort: "" });
});

$("channel").addEventListener("change", () => {
  const channel = $("channel").value;
  $("exact-label").hidden = channel !== "exact";
  if (channel === "exact") $("exact").focus();
  else save({ channel });
});
$("exact").addEventListener("change", () => save({ channel: $("exact").value.trim() }));

// ------------------------------------------------------------- other buttons

/** Keeps what is tried here together, as one conversation. */
const conversation = Array.from(crypto.getRandomValues(new Uint8Array(12)), (byte) =>
  byte.toString(16).padStart(2, "0"),
).join("");

$("try").addEventListener("submit", (event) => {
  event.preventDefault();
  $("answer").textContent = "…";
  during(event.submitter, async () => {
    try {
      const said = { text: $("say").value, conversation, language: document.documentElement.lang };
      $("answer").textContent = (await api("ask", said)).text;
      $("say").value = "";
    } catch (error) {
      $("answer").textContent = "";
      throw error;
    }
    await refresh();
  });
});

$("restart").addEventListener("click", ({ target }) => {
  const sure = confirm("Restart Home Assistant now?\n\nYour automations and dashboards don't work for a minute or so.");
  if (!sure) return;
  during(target, async () => {
    await api("restart", {});
    $("saved").textContent = "Home Assistant restarts";
  });
});

$("check").addEventListener("click", ({ target }) =>
  during(target, async () => {
    await api("check", {});
    await refresh();
    if ($("update").hidden) $("saved").textContent = "No new version";
  }),
);

$("update").addEventListener("click", ({ target }) =>
  during(target, async () => {
    await api("update", {});
    await refresh();
  }),
);

/** Only there when this page is shown inside T3 Code, see t3.js. */
const closeSettings = window.parent !== window && window.parent.__t3?.closeSettings;
$("close").hidden = !closeSettings;
if (closeSettings) {
  $("close").addEventListener("click", () => closeSettings());
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeSettings();
  });
}

// -------------------------------------------------------------------- start

refresh().catch((error) => showProblem(error.message));
setInterval(async () => {
  try {
    await refresh();
  } catch {
    showText("status", "The app does not answer.");
  }
}, 5000);
