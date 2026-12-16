// Work For Me browser link: the extension's service worker.
//
// It keeps one WebSocket to the Work For Me brain on this Mac
// (ws://127.0.0.1:<port>/v1/browser; never any other host) and answers two
// requests from it: "snapshot" (the visible controls of the tab in front)
// and "act" (press, focus or type into one of them). It runs no code it is
// sent: every request maps to a fixed function in content.js.

const DEFAULT_PORT = 8765;
const PATH = "/v1/browser";
const PING_MS = 20000; // keeps the worker alive while connected (Chrome 116+)
const RETRY_MS = [1000, 2000, 5000, 10000, 30000];
const KEPT_TABS = 8;

let ws = null;
let state = { status: "idle", detail: "", device: null }; // idle | connecting | connected | unpaired | offline | refused
let retry = 0;
let retryTimer = null;
let pingTimer = null;
let waitingCode = null; // a pairing code to send in the next hello
const tableTabs = new Map(); // extension table id -> tab id it was read in

const store = {
  get: () => chrome.storage.local.get({ port: DEFAULT_PORT, token: null, name: null }),
  set: (v) => chrome.storage.local.set(v),
};

function setState(status, detail = "", device = state.device) {
  state = { status, detail, device };
  chrome.runtime.sendMessage({ kind: "state", state }).catch(() => {}); // the popup, when open
}

function brands() {
  const list = (navigator.userAgentData && navigator.userAgentData.brands) || [];
  return list.map((b) => String(b.brand)).filter((b) => b && !/not.?a.?brand/i.test(b)).slice(0, 8);
}

function validPort(p) {
  return Number.isInteger(p) && p >= 1024 && p <= 65535;
}

async function connect() {
  clearTimeout(retryTimer);
  retryTimer = null;
  if (ws && (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN)) return;
  const s = await store.get();
  const code = waitingCode;
  if (!s.token && !code) { setState("unpaired"); return; }
  if (!validPort(s.port)) { setState("offline", "the port must be 1024-65535"); return; }
  setState("connecting");
  let sock;
  try {
    sock = new WebSocket(`ws://127.0.0.1:${s.port}${PATH}`);
  } catch (e) {
    setState("offline", "cannot open the connection");
    return schedule();
  }
  ws = sock;
  sock.onopen = () => {
    const hello = { type: "hello", v: 1, brands: brands() };
    if (code) { hello.pair_code = code; hello.name = s.name || defaultName(); } else hello.token = s.token;
    sock.send(JSON.stringify(hello));
  };
  sock.onmessage = (ev) => onMessage(sock, ev.data);
  sock.onclose = (ev) => onClose(sock, ev, !!code);
}

function defaultName() {
  const b = brands().find((x) => x !== "Chromium") || "Chromium";
  return `${b} on this Mac`;
}

async function onClose(sock, ev, pairing) {
  if (ws !== sock) return;
  ws = null;
  clearInterval(pingTimer);
  if (ev.code === 1008) {
    // Refused: a wrong or expired code, or a token the brain no longer knows.
    if (pairing) {
      waitingCode = null;
      setState("refused", state.detail || "the code was not accepted");
      return;
    }
    if (/unpaired|not paired/i.test(ev.reason || "")) {
      await store.set({ token: null });
      setState("unpaired", "this browser was unpaired in Work For Me");
      return;
    }
  }
  if (ev.code === 1013) { setState("offline", "too many tries; waiting a minute"); retry = RETRY_MS.length - 1; return schedule(60000); }
  waitingCode = null;
  setState("offline", "Work For Me is not running, or uses another port");
  schedule();
}

function schedule(ms) {
  clearTimeout(retryTimer);
  const wait = ms || RETRY_MS[Math.min(retry, RETRY_MS.length - 1)];
  retry += 1;
  retryTimer = setTimeout(connect, wait);
}

async function onMessage(sock, raw) {
  let msg;
  try { msg = JSON.parse(raw); } catch (e) { return; }
  if (!msg || typeof msg !== "object") return;
  switch (msg.type) {
    case "welcome": {
      retry = 0;
      waitingCode = null;
      if (typeof msg.token === "string") await store.set({ token: msg.token });
      setState("connected", "", { id: msg.device, name: msg.name });
      clearInterval(pingTimer);
      pingTimer = setInterval(() => { if (sock.readyState === WebSocket.OPEN) sock.send('{"type":"ping"}'); }, PING_MS);
      reportFocus(sock);
      return;
    }
    case "refused":
      state.detail = typeof msg.reason === "string" ? msg.reason.slice(0, 200) : "";
      return;
    case "pong":
      return;
    case "snapshot":
    case "act": {
      if (typeof msg.id !== "string") return;
      let result;
      try {
        result = msg.type === "snapshot" ? await snapshot(msg) : await act(msg);
      } catch (e) {
        result = { ok: false, error: "browser_error" };
      }
      if (sock.readyState === WebSocket.OPEN) sock.send(JSON.stringify({ type: "result", id: msg.id, ...result }));
      return;
    }
    default:
      return;
  }
}

async function frontTab() {
  const win = await chrome.windows.getLastFocused({ populate: false, windowTypes: ["normal"] });
  if (!win || win.state === "minimized") return null;
  const [tab] = await chrome.tabs.query({ active: true, windowId: win.id });
  if (!tab || typeof tab.url !== "string" || !/^https?:\/\//.test(tab.url)) return null;
  return { win, tab };
}

async function inPage(tabId, fn, arg) {
  const call = async () => {
    const [r] = await chrome.scripting.executeScript({
      target: { tabId, frameIds: [0] },
      func: (name, a) => (globalThis.__wfm ? globalThis.__wfm[name](a) : { missing: true }),
      args: [fn, arg],
    });
    return r && r.result;
  };
  let out = await call();
  if (out && out.missing) {
    if (fn === "act") return { ok: false, error: "stale_target" }; // the page reloaded since it was read
    await chrome.scripting.executeScript({ target: { tabId, frameIds: [0] }, files: ["content.js"] });
    out = await call();
  }
  return out;
}

async function snapshot(req) {
  const front = await frontTab();
  if (!front) return { ok: false, error: "no_page" };
  const { win, tab } = front;
  const zoom = await chrome.tabs.getZoom(tab.id);
  const page = await inPage(tab.id, "snapshot", { text: req.text === true });
  if (!page || typeof page.table !== "string" || !Array.isArray(page.elements)) return { ok: false, error: "read_failed" };
  const table = `${tab.id}.${page.table}`;
  tableTabs.set(table, tab.id);
  while (tableTabs.size > KEPT_TABS) tableTabs.delete(tableTabs.keys().next().value);
  const out = {
    ok: true,
    table,
    elements: page.elements,
    truncated: page.truncated === true,
    viewport: page.viewport,
    tab: { url: tab.url, title: tab.title || "", zoom },
    window: { left: win.left, top: win.top, width: win.width, height: win.height, state: win.state, focused: win.focused },
  };
  if (typeof page.text === "string") out.text = page.text;
  return out;
}

async function act(req) {
  const tabId = tableTabs.get(req.table);
  if (tabId === undefined || !Number.isInteger(req.n)) return { ok: false, error: "stale_target" };
  // Only in the tab the table was read from, while it is still the tab in front.
  const front = await frontTab();
  if (!front || front.tab.id !== tabId) return { ok: false, error: "stale_target" };
  const pageTable = req.table.slice(String(tabId).length + 1);
  const action = ["press", "type", "focus"].includes(req.action) ? req.action : null;
  if (!action) return { ok: false, error: "bad_request" };
  const text = action === "type" && typeof req.text === "string" ? req.text.slice(0, 4000) : undefined;
  const out = await inPage(tabId, "act", { table: pageTable, n: req.n, action, text, dry_run: req.dry_run === true });
  return out && typeof out.ok === "boolean" ? out : { ok: false, error: "act_failed" };
}

async function reportFocus(sock = ws) {
  if (!sock || sock.readyState !== WebSocket.OPEN) return;
  let focused = false;
  try {
    const win = await chrome.windows.getLastFocused({ windowTypes: ["normal"] });
    focused = !!(win && win.focused);
  } catch (e) { focused = false; }
  sock.send(JSON.stringify({ type: "focus", focused }));
}

chrome.windows.onFocusChanged.addListener(() => reportFocus());

// The popup: status, pair with a code, forget the pairing, change the port.
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !msg || typeof msg !== "object") return false;
  (async () => {
    switch (msg.cmd) {
      case "status": {
        const s = await store.get();
        if (!ws && s.token && state.status !== "connecting") connect();
        return { state, port: s.port, paired: !!s.token };
      }
      case "pair": {
        const code = typeof msg.code === "string" ? msg.code.replace(/[\s\-_.]/g, "").toUpperCase() : "";
        if (!/^[A-Z0-9]{8}$/.test(code)) return { error: "the code has 8 letters and digits" };
        const port = Number(msg.port);
        if (!validPort(port)) return { error: "the port must be 1024-65535" };
        await store.set({ port, token: null });
        if (ws) { const old = ws; ws = null; old.close(); }
        waitingCode = code;
        retry = 0;
        await connect();
        return { ok: true };
      }
      case "forget": {
        await store.set({ token: null });
        waitingCode = null;
        if (ws) { const old = ws; ws = null; old.close(); }
        setState("unpaired", "", null);
        return { ok: true };
      }
      default:
        return { error: "unknown" };
    }
  })().then(reply, () => reply({ error: "failed" }));
  return true;
});

chrome.alarms.create("wfm-reconnect", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "wfm-reconnect" && !ws && !retryTimer) connect(); });
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();
