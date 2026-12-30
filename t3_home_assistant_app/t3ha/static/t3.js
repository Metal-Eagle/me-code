// Put in T3 Code's own page by proxy.py, and runs before anything of T3 Code itself. T3 Code thinks it is at "/",
// while its files and requests are really under BASE. This makes up for that, and adds the machines the app is connected
// to. It adds nothing to see: the app's own button and settings are in the page around this one, see shell.js.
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

  fixRequests();
  fixElements();
  addMachines();
})();
