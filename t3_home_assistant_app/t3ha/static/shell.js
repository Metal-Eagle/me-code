"use strict";
// The page in Home Assistant's sidebar. It shows T3 Code's own page in a frame, with a small button of the app on top of
// it that opens the app's settings. Both are outside T3 Code's page, so it's clear that they are not from T3 Code.

let running = false;

/** The frame with the app's settings, while they are open. */
let settings = null;

function openSettings() {
  if (settings) return;
  settings = document.createElement("iframe");
  settings.id = "settings-page";
  settings.title = "App settings";
  settings.src = "settings";
  document.body.append(settings);
  $("code-page").inert = true;
  $("open-settings").hidden = true;
  settings.focus();
}

/** Called by settings.js too, for its close button. */
window.closeSettings = () => {
  settings?.remove();
  settings = null;
  $("code-page").inert = false;
  $("open-settings").hidden = false;
  $("open-settings").focus();
};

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

show(firstState());
refreshLater();
