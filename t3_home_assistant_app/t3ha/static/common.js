"use strict";
// What both of the app's pages use: shell.js (around T3 Code) and settings.js.

const $ = (id) => document.getElementById(id);

/** What the page says while T3 Code can't be shown, by the app's state. See App.state in app.py. */
const NOT_READY = {
  starting: "T3 Code is starting. The first time it is downloaded, which can take a few minutes.",
  updating: "T3 Code is being updated.",
  problem: "T3 Code is not running.",
};

/** The state that web.py puts in the page, so the page doesn't have to ask for it first. */
const firstState = () => JSON.parse(document.body.dataset.state);
