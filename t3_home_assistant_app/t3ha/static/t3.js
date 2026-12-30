// Put in T3 Code's own page by proxy.py, and runs before anything of T3 Code itself. T3 Code thinks it is at "/",
// while its files and requests are really under BASE. This makes up for that, adds the machines the app is connected to,
// and puts me-code on top of the menu of T3 Code's settings. Its settings themselves are in the page around this one.
//
// It leans on how T3 Code is built inside. After a new T3 Code, look here first when something in its page is broken.
(() => {
  // proxy.py fills in these two.
  const BASE = "%BASE%";
  /** Each: id, label, and name: the short one in its address. */
  const MACHINES = "%MACHINES%";

  /** Another machine gets an address that doesn't exist, which `fix` sends through the app. */
  const MACHINE_HOST = ".t3-home-assistant-app.invalid";
  const real = window.location;

  // ------------------------------------------------------------- addresses

  const isFixed = (path) => path === BASE || path.startsWith(`${BASE}/`);

  /** The real address of something T3 Code asks for from its own server. Others stay the same. */
  function fix(address) {
    if (address === null || address === undefined || address === "") return address;
    let url;
    try {
      url = new URL(address, real.href);
    } catch {
      return address;
    }
    if (url.hostname.endsWith(MACHINE_HOST)) return throughApp(url);
    const toServer = url.host === real.host && /^(https?|wss?):$/.test(url.protocol);
    if (!toServer || isFixed(url.pathname)) return address;
    url.pathname = BASE + url.pathname;
    return url.href;
  }

  function throughApp(url) {
    const name = url.hostname.slice(0, -MACHINE_HOST.length);
    const there = new URL(`${BASE}/~env/${name}${url.pathname}${url.search}`, real.origin);
    if (url.protocol.startsWith("ws")) there.protocol = real.protocol === "https:" ? "wss:" : "ws:";
    return there.href;
  }

  /** proxy.py makes T3 Code's scripts call these instead of the ones of window.location. */
  window.__t3 = {
    reload() {
      history.replaceState(history.state, "", BASE + real.pathname + real.search + real.hash);
      real.reload();
    },
    assign: (address) => real.assign(fix(address)),
    replace: (address) => real.replace(fix(address)),
  };

  // T3 Code looks at the path to know which of its pages to show.
  const path = real.pathname.slice(BASE.length) || "/";
  history.replaceState(history.state, "", path + real.search + real.hash);

  // -------------------------------------------------------------- requests

  function fixRequests() {
    const { fetch, open, Request } = window;
    const fixRequest = (request) => {
      const address = fix(request.url);
      return address === request.url ? request : new Request(address, request);
    };
    window.fetch = (input, init) => fetch(input instanceof Request ? fixRequest(input) : fix(input), init);
    window.open = (address, ...rest) => open.call(window, fix(address), ...rest);

    for (const name of ["WebSocket", "EventSource", "Worker", "SharedWorker"]) {
      if (!window[name]) continue;
      window[name] = new Proxy(window[name], {
        construct: (target, [address, ...rest], made) => Reflect.construct(target, [fix(address), ...rest], made),
      });
    }

    const { open: openRequest } = XMLHttpRequest.prototype;
    XMLHttpRequest.prototype.open = function (method, address, ...rest) {
      return openRequest.call(this, method, fix(address), ...rest);
    };
    const { sendBeacon } = navigator;
    navigator.sendBeacon = (address, data) => sendBeacon.call(navigator, fix(address), data);
  }

  // -------------------------------------------------------------- elements

  /** Pictures, sound, documents and downloads: which attributes of which elements have an address. */
  const ADDRESSES = [
    [HTMLImageElement, "IMG", "src"],
    [HTMLScriptElement, "SCRIPT", "src"],
    [HTMLIFrameElement, "IFRAME", "src"],
    [HTMLMediaElement, "AUDIO", "src"],
    [HTMLMediaElement, "VIDEO", "src"],
    [HTMLVideoElement, "VIDEO", "poster"],
    [HTMLSourceElement, "SOURCE", "src"],
    [HTMLTrackElement, "TRACK", "src"],
    [HTMLEmbedElement, "EMBED", "src"],
    [HTMLLinkElement, "LINK", "href"],
    [HTMLAnchorElement, "A", "href"],
  ];

  function fixElements() {
    const hasAddress = new Set(ADDRESSES.map(([, tag, name]) => `${tag} ${name}`));

    const fixAttribute = (element, name, value) => {
      if (!hasAddress.has(`${element.tagName} ${name}`)) return value;
      return element.tagName === "A" ? fixLink(value) : fix(value);
    };

    /** Only links to files. The others are T3 Code's own pages, which it opens itself. */
    const fixLink = (value) => {
      try {
        const url = new URL(value, real.href);
        return url.hostname.endsWith(MACHINE_HOST) || url.pathname.startsWith("/api/") ? fix(value) : value;
      } catch {
        return value;
      }
    };

    const { setAttribute } = Element.prototype;
    Element.prototype.setAttribute = function (name, value) {
      return setAttribute.call(this, name, fixAttribute(this, String(name).toLowerCase(), value));
    };
    const done = new Set();
    for (const [Kind, , name] of ADDRESSES) {
      if (done.has(Kind)) continue; // Audio and video share one.
      done.add(Kind);
      const own = Object.getOwnPropertyDescriptor(Kind.prototype, name);
      Object.defineProperty(Kind.prototype, name, {
        ...own,
        set(value) {
          own.set.call(this, fixAttribute(this, name, value));
        },
      });
    }
  }

  // -------------------------------------------------------------- machines

  /** T3 Code's own list of other machines, with those of the app in it instead of what was there of them before. */
  function withMachines(saved) {
    const list = saved
      ? JSON.parse(saved)
      : {
          schemaVersion: 1,
          targets: [],
          profiles: [],
          credentials: [],
          remoteDpopTokens: [],
          disabledEnvironmentIds: [],
          pinnedEnvironmentIds: [],
        };
    const isOurs = ({ connectionId }) => typeof connectionId === "string" && connectionId.endsWith(MACHINE_HOST);
    for (const part of ["targets", "profiles", "credentials"]) list[part] = list[part].filter((one) => !isOurs(one));
    for (const { id, name, label } of MACHINES) {
      const host = name + MACHINE_HOST;
      const connectionId = `bearer:${id}:https://${host}`;
      const machine = { connectionId, environmentId: id, label };
      list.targets.push({ _tag: "BearerConnectionTarget", ...machine });
      list.profiles.push({
        _tag: "BearerConnectionProfile",
        ...machine,
        httpBaseUrl: `https://${host}/`,
        wsBaseUrl: `wss://${host}/`,
      });
      // The sign-in itself never comes here: proxy.py adds it.
      list.credentials.push({
        connectionId,
        credential: { _tag: "BearerConnectionCredential", token: "kept-in-the-app" },
      });
    }
    return JSON.stringify(list);
  }

  /** T3 Code keeps its list in this browser. Change it before T3 Code opens it: what asks first is served first. */
  function addMachines() {
    let opening;
    try {
      opening = indexedDB.open("t3code:connection-runtime");
    } catch {
      return; // No storage in this browser: T3 Code says so itself.
    }
    opening.onupgradeneeded = () => opening.result.createObjectStore("catalog");
    opening.onsuccess = () => {
      const database = opening.result;
      database.onversionchange = () => database.close();
      try {
        const work = database.transaction("catalog", "readwrite");
        work.oncomplete = work.onabort = () => database.close();
        const store = work.objectStore("catalog");
        const saved = store.get("document");
        saved.onsuccess = () => {
          try {
            store.put(withMachines(saved.result), "document");
          } catch (error) {
            console.warn("Could not add the app's machines", error);
          }
        };
      } catch {
        database.close();
      }
    };
  }

  // ----------------------------------------------------- me-code in the menu

  // On top of the menu of T3 Code's settings, with its own logo and a line under it: it is not a setting of T3 Code.
  // When that menu looks different one day, the page around this one shows a bar instead: see menuFound in shell.js.

  /** What shell.js gives. Not there when this page is opened on its own. */
  const app = (() => {
    try {
      return window.parent.meCode;
    } catch {
      return undefined;
    }
  })();
  const SECTION = "[data-settings-section]";
  /** How long T3 Code may take to draw its menu. */
  const MENU_TIMEOUT = 5000;

  /** A copy of one of T3 Code's own items, so it fits in the menu. Null when that has no button with an icon. */
  function makeMenuItem(original) {
    const item = original?.closest("li")?.cloneNode(true);
    const button = item?.querySelector("button");
    const icon = button?.querySelector("svg");
    if (!icon) return null;
    for (const element of [item, ...item.querySelectorAll("[id]")]) element.removeAttribute("id");
    button.removeAttribute("data-settings-section");
    button.removeAttribute("aria-current");
    button.dataset.meCode = "";
    button.dataset.active = "false";
    button.setAttribute("aria-label", "me-code settings");
    button.title = "me-code settings";
    const texts = document.createTreeWalker(button, NodeFilter.SHOW_TEXT);
    while (texts.nextNode()) {
      if (!texts.currentNode.data.trim()) continue;
      texts.currentNode.data = "me-code";
      texts.currentNode.parentElement.style.cssText = "font-weight:600;color:var(--foreground)";
      break;
    }
    const logo = document.createElement("span");
    logo.style.cssText =
      "display:grid;flex:none;place-items:center;width:24px;height:24px;margin-inline:-4px;background:#14161f;border-radius:7px";
    logo.innerHTML = app.logo;
    logo.firstElementChild.style.cssText = "width:18px;height:18px;opacity:1";
    icon.replaceWith(logo);
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      app.openSettings();
    });
    return item;
  }

  function makeLine() {
    const line = document.createElement("li");
    line.setAttribute("role", "separator");
    line.style.cssText = "flex:none;height:2px;margin:6px 4px 8px;background:#ff8000;border-radius:1px;list-style:none";
    return line;
  }

  /** Whether me-code is in the menu, now or already. */
  function addToMenu() {
    const nav = document.querySelector('nav[data-workspace-area="settings-nav"]');
    if (!nav) return false;
    if (nav.querySelector("[data-me-code]")) return true;
    const first = nav.querySelector(SECTION);
    const item = makeMenuItem(first);
    if (!item) return false;
    first.closest("li").before(item, makeLine());
    return true;
  }

  /** T3 Code draws its settings whenever they are opened, so keep looking for the menu. */
  function watchForMenu() {
    const inSettings = () => real.pathname.startsWith("/settings");
    let giveUp = 0;
    let looking = false;

    const look = () => {
      looking = false;
      if (addToMenu()) {
        clearTimeout(giveUp);
        giveUp = 0;
        app.menuFound(true);
      } else if (inSettings() && !giveUp) {
        giveUp = setTimeout(() => {
          giveUp = 0;
          if (!addToMenu() && inSettings()) app.menuFound(false);
        }, MENU_TIMEOUT);
      }
    };
    new MutationObserver(() => {
      if (looking) return;
      looking = true;
      setTimeout(look, 0);
    }).observe(document, { childList: true, subtree: true });
  }

  fixRequests();
  fixElements();
  addMachines();
  if (app) watchForMenu();
})();
