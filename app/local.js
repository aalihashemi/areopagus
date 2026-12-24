// Lets app/index.html run in a plain browser window. window.py serves the page and puts this file in front of it.
// It offers the few functions the page uses from the Claude desktop app and speaks to window.py on this computer only.
(() => {
  const LOCAL = "LOCAL_SETTINGS", page = crypto.randomUUID();
  const post = (path, body = "", more = {}) => fetch(path, { method: "POST", body, headers: { "X-Areopagus": LOCAL.key, "X-Page": page }, ...more }).then(async r => { if (!r.ok) throw new Error(await r.text()); });
  function spawn() {
    const heard = {}, stop = new AbortController(), on = map => (e, f) => { (heard[map + e] ||= []).push(f); }, tell = (e, x) => (heard[e] || []).forEach(f => f(x));
    let open = true, ready, last = new Promise(ok => { ready = ok; }); // messages leave in order, after the stream is open
    const end = why => { if (!open) return; open = false; ready(); tell("error", new Error(why)); };
    (async () => {
      const r = await fetch("/events", { headers: { "X-Areopagus": LOCAL.key, "X-Page": page }, signal: stop.signal });
      if (!r.ok) throw new Error(await r.text());
      ready();
      const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
      for (;;) { const { value, done } = await reader.read(); if (done) break; tell("out.data", value); }
      end("The connection to the engine ended. It was closed, or this page was opened in another tab.");
    })().catch(e => end(e.name === "TypeError" ? "The engine does not answer." : e.message));
    return {
      stdout: { on: on("out.") }, stderr: { on: on("err.") }, on: on(""),
      stdin: { write: line => {
        if (/"cmd":"(start|resume)"/.test(line) && window.Notification?.permission === "default") Notification.requestPermission();
        const now = /"cmd":"draft"/.test(line) && line.length < 30000; // unsent text does not wait for its turn, so it still leaves while the window closes
        const send = () => post("/send", line, now ? { keepalive: true } : {}), sent = now ? send() : last.then(send);
        if (now) return sent;
        last = sent.catch(() => {}); return sent;
      } },
      kill: async () => { open = false; stop.abort(); },
    };
  }
  const granted = { "full-access": "granted", notifications: "granted" };
  const desktop = {
    os: { platform: async () => LOCAL.platform, homedir: async () => "" },
    fs: { exists: async () => true, readdir: async () => [] },
    childProcess: { spawn },
    permissions: { state: async x => granted[x], request: async () => granted, manage: async () => {} },
    shell: { showItemInFolder: path => post("/show", path) },
    notification: { show: async x => { if (window.Notification?.permission === "granted") new Notification("Areopagus", x); } },
    window: { setOptions: async () => {} },
    app: { dock: { setIcon: async href => { document.head.append(Object.assign(document.createElement("link"), { rel: "icon", href })); } } },
  };
  window.areopagusFolder = LOCAL.folder;
  window.claude = { use: async name => (name === "desktop" ? desktop : null) };
  addEventListener("pagehide", () => { post("/bye", "", { keepalive: true }).catch(() => {}); });
})();
