"use strict";
const $ = (id) => document.getElementById(id);
const conversation = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
const STATES = { starting: "T3 Code is starting. The first time it is downloaded, which can take a few minutes.", updating: "T3 Code is being updated.", running: "T3 Code is running.", problem: "T3 Code is not running." };
const TASKS = { running: "Working", question: "Has a question", approval: "Needs approval in T3 Code", completed: "Done", failed: "Failed", interrupted: "Stopped", cancelled: "Stopped", rolled_back: "Undone", lost: "Lost track" };
const ACCESS = { "auto": "asks before risky actions", "auto-accept-edits": "edits files, asks before commands", "approval-required": "asks before every change", "full-access": "never asks", "read-only": "can only read" };
const PLAIN = ["project", "effort", "speaker", "tts", "presence", "quiet_from", "quiet_to"];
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
  while (select.options.length > 1) select.remove(1);
  for (const item of items) select.add(new Option(item.name, item.id));
  if (value && ![...select.options].some((o) => o.value === value)) select.add(new Option(`${value} (not found now)`, value));
  select.value = value;
}

function modelKey(provider, model) { return provider && model ? JSON.stringify([provider, model]) : ""; }

function efforts(value) {
  const [provider, model] = $("model").value ? JSON.parse($("model").value) : [];
  const found = choices.providers.find((p) => p.id === provider)?.models.find((m) => m.id === model);
  fill($("effort"), (found?.efforts || []).map((e) => ({ id: e, name: e })), found?.efforts.includes(value) ? value : "");
}

function showSettings() {
  fill($("project"), choices.projects || [], settings.project);
  fill($("model"), choices.providers.flatMap((p) => p.models.map((m) => ({ id: modelKey(p.id, m.id), name: `${m.name} (${p.name})` }))), modelKey(settings.provider, settings.model));
  efforts(settings.effort);
  fill($("speaker"), choices.entities?.media_player || [], settings.speaker);
  fill($("tts"), choices.entities?.tts || [], settings.tts);
  fill($("presence"), choices.entities?.presence || [], settings.presence);
  for (const name of ["quiet_from", "quiet_to", "wait_seconds"]) $(name).value = settings[name];
  $("auto_update").checked = settings.auto_update;
  const known = ["stable", "nightly"].includes(settings.channel);
  $("channel").value = known ? settings.channel : "exact";
  $("exact").value = known ? "" : settings.channel;
  $("exact-label").hidden = known;
  $("notify").replaceChildren(...[...new Set([...(choices.notify || []), ...settings.notify])].map((name) => {
    const label = document.createElement("label"), box = document.createElement("input");
    label.className = "check"; box.type = "checkbox"; box.value = name; box.checked = settings.notify.includes(name);
    label.append(box, name.replace(/^notify\./, "").replaceAll("_", " "));
    return label;
  }));
}

function show(name) {
  for (const one of ["code", "voice"]) {
    const tab = $(`tab-${one}`), on = one === name;
    tab.setAttribute("aria-selected", on); tab.tabIndex = on ? 0 : -1; $(`${one}-panel`).hidden = !on;
  }
}
for (const one of ["code", "voice"]) {
  $(`tab-${one}`).addEventListener("click", () => show(one));
  $(`tab-${one}`).addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    const other = one === "code" ? "voice" : "code";
    show(other); $(`tab-${other}`).focus();
  });
}

/** T3 Code's own page. It finds its server again by itself, but a new version needs a new page. */
function showCode(now) {
  const frame = $("code-page");
  const version = [now.t3, ...now.shown].join();
  if (now.state === "running" && frame.dataset.version !== version) { frame.dataset.version = version; frame.src = now.page; frame.hidden = false; }
  $("waiting").textContent = now.problem || STATES[now.state] || now.state;
  $("waiting").hidden = !frame.hidden;
}

async function refresh() {
  const now = await api("state");
  showCode(now);
  $("machine-choice").hidden = now.links.length < 2 && (now.linked || !now.links.length);
  if (document.activeElement !== $("machine-id")) fill($("machine-id"), now.links, now.machine);
  $("status").textContent = STATES[now.state] || now.state;
  if (now.problem !== lastProblem) problem(lastProblem = now.problem);
  $("linked").hidden = !now.linked;
  const shown = now.shown.includes(now.machine);
  $("not-shown").hidden = !now.linked || shown;
  $("link").hidden = now.linked && shown && !relinking;
  if (now.linked && now.link && !accessChosen) { accessChosen = true; $("access").value = now.link.access; }
  $("try-section").hidden = !now.linked;
  if (now.linked) {
    $("machine").textContent = now.link?.label || "Linked machine";
    $("reach").textContent = !now.link ? "is not checked yet" : now.link.status === "reachable" ? "is connected" : now.link.status === "expired" ? "has to be linked again" : "does not answer now";
    $("link-detail").textContent = now.link ? `A task there ${ACCESS[now.link.access] || now.link.access}.` : "";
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
    choices = { providers: [], ...(await api("choices")) };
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
$("relink").addEventListener("click", () => { relinking = !relinking; $("link").hidden = !relinking; if (relinking) $("address").focus(); });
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
$("model").addEventListener("change", () => efforts(""));
$("channel").addEventListener("change", () => { $("exact-label").hidden = $("channel").value !== "exact"; });

async function save() {
  const [provider, model] = $("model").value ? JSON.parse($("model").value) : ["", ""];
  const next = { provider, model, wait_seconds: Number($("wait_seconds").value), auto_update: $("auto_update").checked, notify: [...$("notify").querySelectorAll("input:checked")].map((box) => box.value), channel: $("channel").value === "exact" ? $("exact").value.trim() : $("channel").value };
  for (const name of PLAIN) next[name] = $(name).value;
  await api("settings", next);
  settings = { ...settings, ...next };
}
$("settings").addEventListener("submit", (event) => {
  event.preventDefault();
  $("saved").textContent = "";
  during(event.submitter, async () => { await save(); $("saved").textContent = "Saved."; });
});
$("update").addEventListener("click", (event) => during(event.target, async () => { await save(); await api("update", {}); await refresh(); }));

refresh().catch((error) => problem(error.message));
setInterval(() => refresh().catch(() => { $("status").textContent = "The app does not answer."; }), 5000);
