"use strict";
// The page in Home Assistant's sidebar. It shows T3 Code's own page in a frame, and the app's own settings over it.
// They open with me-code on top of the menu of T3 Code's settings (see t3.js), and on a big screen also with a button in
// the corner. A bar on top leads to them when there is no such menu.

let running = false;

/** The frame with the app's settings, while they are open. */
let settings = null;

/** Whether t3.js found no menu to put me-code in. */
let noMenu = false;

function openSettings() {
  if (settings) return;
  settings = document.createElement("iframe");
  settings.id = "settings-page";
  settings.title = "App settings";
  settings.src = "settings";
  document.body.append(settings);
  $("code-page").inert = true;
  settings.focus();
}

/** Called by settings.js too, for its close button. */
window.closeSettings = () => {
  settings?.remove();
  settings = null;
  $("code-page").inert = false;
  $("code-page").focus();
};

/** For t3.js, in T3 Code's page. */
window.meCode = {
  logo: $("open-settings").innerHTML.trim(),
  openSettings,
  menuFound(found) {
    noMenu = !found;
    placeButtons();
  },
};

/** Whether T3 Code shows its settings. */
function atSettings() {
  try {
    return /\/settings(\/|$)/.test($("code-page").contentWindow.location.pathname);
  } catch {
    return false; // It shows an error page of the browser.
  }
}

function placeButtons() {
  const bar = $("code-page").hidden || noMenu;
  $("settings-bar").hidden = !bar;
  $("open-settings").hidden = bar || atSettings();
}

/** T3 Code's page finds its server again by itself, but a new version or another machine needs a new page. */
function show(state) {
  running = state.state === "running";
  const code = $("code-page");
  const wanted = [state.t3, ...state.shown].join();
  if (running && code.dataset.version !== wanted) {
    code.dataset.version = wanted;
    code.src = state.page;
  }
  $("waiting").textContent = state.problem || NOT_READY[state.state] || "Loading…";
  code.hidden = !code.src;
  $("waiting").hidden = Boolean(code.src);
  placeButtons();
}

async function refresh() {
  try {
    const answer = await fetch("api/state");
    if (!answer.ok) throw new Error(`Error ${answer.status}`);
    show(await answer.json());
  } catch {
    running = false;
    $("waiting").textContent = "The app does not answer.";
  }
  refreshLater();
}

/** Look more often while there is nothing to see yet. */
function refreshLater() {
  setTimeout(refresh, running ? 5000 : 1000);
}

$("open-settings").addEventListener("click", openSettings);
$("settings-bar").addEventListener("click", openSettings);
// T3 Code changes its address without telling the page around it.
setInterval(placeButtons, 250);

show(firstState());
refreshLater();
