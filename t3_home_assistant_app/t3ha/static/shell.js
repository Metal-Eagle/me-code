"use strict";
const $ = (id) => document.getElementById(id);
const STATES = { starting: "T3 Code is starting. The first time it is downloaded, which can take a few minutes.", updating: "T3 Code is being updated.", problem: "T3 Code is not running." };
let settingsOpen = false, version = "", running = false;

const remember = {
  get noMenu() { try { return localStorage.getItem("t3-home-assistant-app:no-menu") === version; } catch { return false; } },
  set noMenu(on) { try { localStorage.setItem("t3-home-assistant-app:no-menu", on ? version : ""); } catch { /* The bar is then found again next time. */ } },
};
let noMenu = false;
/** Called by t3.js: whether the app's settings found their place in T3 Code's settings. */
window.menuFound = (found) => { noMenu = !found; remember.noMenu = !found; draw(); };

function draw() {
  const frame = $("code-page"), settings = $("settings-page"), bar = !running || noMenu;
  if (!bar) settingsOpen = false;
  $("bar").hidden = !bar;
  if (settingsOpen && !settings.src) settings.src = "settings";
  settings.hidden = !settingsOpen;
  frame.hidden = settingsOpen || !frame.src;
  $("waiting").hidden = settingsOpen || Boolean(frame.src);
  $("to-code").setAttribute("aria-pressed", !settingsOpen);
  $("to-settings").setAttribute("aria-pressed", settingsOpen);
}
$("to-code").addEventListener("click", () => { settingsOpen = false; draw(); });
$("to-settings").addEventListener("click", () => { settingsOpen = true; draw(); });

/** T3 Code's page finds its server again by itself, but a new version or another machine needs a new page. */
async function refresh() {
  const answer = await fetch("api/state");
  if (!answer.ok) throw new Error(`Error ${answer.status}`);
  show(await answer.json());
}
function show(now) {
  const wanted = [now.t3, ...now.shown].join();
  running = now.state === "running";
  if (running && $("code-page").dataset.version !== wanted) {
    version = now.t3; noMenu = remember.noMenu;
    $("code-page").dataset.version = wanted; $("code-page").src = now.page;
  }
  $("waiting").textContent = now.problem || STATES[now.state] || "Loading…";
  draw();
}
show(JSON.parse(document.body.dataset.state));
/** Look more often while there is nothing to see yet. */
const again = () => setTimeout(() => refresh().catch(() => { running = false; $("waiting").textContent = "The app does not answer."; }).then(again), running ? 5000 : 1000);
again();
