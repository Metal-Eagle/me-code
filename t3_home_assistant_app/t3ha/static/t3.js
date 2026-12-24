// Runs before T3 Code's own page. T3 Code thinks it is at "/", while its files and
// requests are really under BASE. See proxy.py.
(() => {
  const BASE = "%BASE%";
  /** Machines the app is connected to. Each gets an address that doesn't exist, which `fix` sends through the app. */
  const MACHINES = "%MACHINES%";
  const OURS = ".t3-home-assistant-app.invalid";
  const real = window.location;
  const under = (path) => path === BASE || path.startsWith(BASE + "/");
  /** The real address of something T3 Code asks for from its own server. Others stay the same. */
  const fix = (value) => {
    if (value === null || value === undefined || value === "") return value;
    let url;
    try { url = new URL(value, real.href); } catch { return value; }
    if (url.hostname.endsWith(OURS)) {
      const there = new URL(`${BASE}/~env/${url.hostname.slice(0, -OURS.length)}${url.pathname}${url.search}`, real.origin);
      if (url.protocol.startsWith("ws")) there.protocol = real.protocol === "https:" ? "wss:" : "ws:";
      return there.href;
    }
    if (url.host !== real.host || !/^(https?|wss?):$/.test(url.protocol) || under(url.pathname)) return value;
    url.pathname = BASE + url.pathname;
    return url.href;
  };

  const go = real.pathname.slice(BASE.length) || "/";
  history.replaceState(history.state, "", go + real.search + real.hash);

  const here = () => BASE + real.pathname + real.search + real.hash;
  window.__t3 = {
    reload: () => { const to = here(); history.replaceState(history.state, "", to); real.reload(); },
    assign: (to) => real.assign(fix(to)),
    replace: (to) => real.replace(fix(to)),
  };

  const { fetch, open, Request, WebSocket, EventSource, Worker, SharedWorker } = window;
  window.fetch = (input, init) => fetch(input instanceof Request ? again(input) : fix(input), init);
  const again = (request) => { const to = fix(request.url); return to === request.url ? request : new Request(to, request); };
  window.open = (url, ...rest) => open.call(window, fix(url), ...rest);
  const wrap = (Kind) => Kind && new Proxy(Kind, { construct: (target, [url, ...rest], made) => Reflect.construct(target, [fix(url), ...rest], made) });
  Object.assign(window, { WebSocket: wrap(WebSocket), EventSource: wrap(EventSource), Worker: wrap(Worker) });
  if (SharedWorker) window.SharedWorker = wrap(SharedWorker);
  const { open: ask } = XMLHttpRequest.prototype;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) { return ask.call(this, method, fix(url), ...rest); };
  const beacon = navigator.sendBeacon;
  navigator.sendBeacon = (url, data) => beacon.call(navigator, fix(url), data);

  // T3 Code keeps its list of other machines in this browser. Put the app's machines in it before
  // T3 Code opens it: what asks first is served first. The sign-in itself never comes here.
  const ours = (id) => typeof id === "string" && id.endsWith(OURS);
  const put = (text) => {
    const list = text ? JSON.parse(text) : { schemaVersion: 1, targets: [], profiles: [], credentials: [], remoteDpopTokens: [], disabledEnvironmentIds: [], pinnedEnvironmentIds: [] };
    for (const part of ["targets", "profiles", "credentials"]) list[part] = list[part].filter((one) => !ours(one.connectionId));
    for (const { id, name, label } of MACHINES) {
      const host = name + OURS, connectionId = `bearer:${id}:https://${host}`, same = { connectionId, environmentId: id, label };
      list.targets.push({ _tag: "BearerConnectionTarget", ...same });
      list.profiles.push({ _tag: "BearerConnectionProfile", ...same, httpBaseUrl: `https://${host}/`, wsBaseUrl: `wss://${host}/` });
      list.credentials.push({ connectionId, credential: { _tag: "BearerConnectionCredential", token: "kept-in-the-app" } });
    }
    return JSON.stringify(list);
  };
  try {
    const opening = indexedDB.open("t3code:connection-runtime");
    opening.onupgradeneeded = () => opening.result.createObjectStore("catalog");
    opening.onsuccess = () => {
      const database = opening.result;
      database.onversionchange = () => database.close();
      try {
        const work = database.transaction("catalog", "readwrite"), store = work.objectStore("catalog"), old = store.get("document");
        old.onsuccess = () => { try { store.put(put(old.result), "document"); } catch (error) { console.warn("Could not add the app's machines", error); } };
        work.oncomplete = work.onabort = () => database.close();
      } catch { database.close(); }
    };
  } catch { /* No storage in this browser: T3 Code says so itself. */ }

  // Pictures, sound, documents and downloads. Other links are T3 Code's own pages, which it opens itself.
  const loads = { IMG: ["src"], SCRIPT: ["src"], IFRAME: ["src"], AUDIO: ["src"], VIDEO: ["src", "poster"], SOURCE: ["src"], TRACK: ["src"], EMBED: ["src"], LINK: ["href"], A: ["href"] };
  const wanted = (element, name, value) => {
    if (!loads[element.tagName]?.includes(name)) return value;
    if (element.tagName !== "A") return fix(value);
    try { const to = new URL(value, real.href); return to.hostname.endsWith(OURS) || to.pathname.startsWith("/api/") ? fix(value) : value; } catch { return value; }
  };
  const set = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) { return set.call(this, name, wanted(this, String(name).toLowerCase(), value)); };
  for (const [Kind, name] of [[HTMLImageElement, "src"], [HTMLScriptElement, "src"], [HTMLIFrameElement, "src"], [HTMLMediaElement, "src"], [HTMLVideoElement, "poster"], [HTMLSourceElement, "src"], [HTMLTrackElement, "src"], [HTMLEmbedElement, "src"], [HTMLLinkElement, "href"], [HTMLAnchorElement, "href"]]) {
    const old = Object.getOwnPropertyDescriptor(Kind.prototype, name);
    Object.defineProperty(Kind.prototype, name, { ...old, set(value) { old.set.call(this, wanted(this, name, value)); } });
  }
})();
