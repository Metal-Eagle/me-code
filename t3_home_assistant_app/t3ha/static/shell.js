"use strict";
// The page in Home Assistant's sidebar. It shows T3 Code's own page in a frame. The app's settings are normally in
// T3 Code's own settings menu (see t3.js). Only when they can't be there, a bar on top leads to them.

let settingsOpen = false;
let version = "";
let running = false;

/** Whether this browser already found out that this version of T3 Code has no place for the app's settings. */
const remembered = {
  key: "t3-home-assistant-app:no-menu",
  get noMenu() {
    try {
      return localStorage.getItem(this.key) === version;
    } catch {
      return false;
    }
  },
  set noMenu(on) {
    try {
      localStorage.setItem(this.key, on ? version : "");
    } catch {
      // No storage in this browser. It is then found out again next time.
    }
  },
};
let noMenu = false;

/** Called by t3.js: whether the app's settings found their place in T3 Code's settings. */
window.menuFound = (found) => {
  noMenu = !found;
  remembered.noMenu = !found;
  draw();
};

function draw() {
  const code = $("code-page");
  const settings = $("settings-page");
  const showBar = !running || noMenu;
  if (!showBar) settingsOpen = false;
  if (settingsOpen && !settings.src) settings.src = "settings";
  $("bar").hidden = !showBar;
  settings.hidden = !settingsOpen;
  code.hidden = settingsOpen || !code.src;
  $("waiting").hidden = settingsOpen || Boolean(code.src);
  $("to-code").setAttribute("aria-pressed", !settingsOpen);
  $("to-settings").setAttribute("aria-pressed", settingsOpen);
}

/** T3 Code's page finds its server again by itself, but a new version or another machine needs a new page. */
function show(state) {
  running = state.state === "running";
  const code = $("code-page");
  const wanted = [state.t3, ...state.shown].join();
  if (running && code.dataset.version !== wanted) {
    version = state.t3;
    noMenu = remembered.noMenu;
    code.dataset.version = wanted;
    code.src = state.page;
  }
  $("waiting").textContent = state.problem || NOT_READY[state.state] || "Loading…";
  draw();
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

$("to-code").addEventListener("click", () => {
  settingsOpen = false;
  draw();
});
$("to-settings").addEventListener("click", () => {
  settingsOpen = true;
  draw();
});

show(firstState());
refreshLater();
