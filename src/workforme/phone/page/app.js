// The phone remote page. Everything is drawn with textContent (never HTML
// from the server), the token lives in localStorage and goes only in the
// Authorization header, and the page polls while it is visible.
"use strict";

const KEY = "workforme.token";
const POLL_MS = 1500;
const $ = (id) => document.getElementById(id);

let token = localStorage.getItem(KEY);
let timer = null;
let failures = 0;
let lastConfirm = null;
let previewOn = false;

function show(view) {
  $("pair-view").hidden = view !== "pair";
  $("main-view").hidden = view !== "main";
}

async function api(path, body) {
  const opts = { method: body === undefined ? "GET" : "POST", headers: {}, cache: "no-store", credentials: "omit" };
  if (token) opts.headers.Authorization = "Bearer " + token;
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (e) { data = { ok: false, error: "no answer" }; }
  if (res.status === 401 && path !== "/api/pair") {
    forget();
  }
  return { status: res.status, data };
}

function forget() {
  token = null;
  localStorage.removeItem(KEY);
  stop();
  show("pair");
}

function setError(id, text) {
  const el = $(id);
  el.textContent = text || "";
  el.hidden = !text;
}

// ---------------------------------------------------------------- pairing
function pairFromLink() {
  const m = /(?:^|[#&])pair=(\d{8})(?:&|$)/.exec(location.hash);
  if (!m) return false;
  $("pair-code").value = m[1];
  history.replaceState(null, "", location.pathname);  // the code leaves the address bar
  return true;
}

$("pair-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  setError("pair-error", "");
  const code = $("pair-code").value.replace(/\D/g, "");
  const name = $("pair-name").value.trim() || "Phone";
  try {
    const { data } = await api("/api/pair", { code, name });
    if (!data.ok) return setError("pair-error", data.error);
    token = data.token;
    localStorage.setItem(KEY, token);
    $("pair-code").value = "";
    start();
  } catch (e) {
    setError("pair-error", "Can't reach your Mac. Is the phone on the same Wi-Fi?");
  }
});

// ------------------------------------------------------------------- jobs
$("task-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const text = $("task-text").value.trim();
  if (!text) return;
  setError("task-error", "");
  $("send").disabled = true;
  try {
    const { data } = await api("/api/task", { text });
    if (!data.ok) setError("task-error", data.error);
    else $("task-text").value = "";
  } catch (e) {
    setError("task-error", "Can't reach your Mac.");
  }
  $("send").disabled = false;
  poll();
});

$("task-text").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey) {
    ev.preventDefault();
    $("task-form").requestSubmit();
  }
});

$("stop").addEventListener("click", async () => {
  try { await api("/api/stop", {}); } catch (e) { /* the next poll shows it */ }
  poll();
});

async function answer(approved) {
  if (!lastConfirm) return;
  const id = lastConfirm;
  $("confirm-yes").disabled = $("confirm-no").disabled = true;
  try {
    const { data } = await api("/api/confirm", { id, approved });
    if (!data.ok) setError("task-error", data.error);
  } catch (e) {
    setError("task-error", "Can't reach your Mac.");
  }
  poll();
}
$("confirm-yes").addEventListener("click", () => answer(true));
$("confirm-no").addEventListener("click", () => answer(false));

$("unpair").addEventListener("click", async () => {
  if (!confirm("Unpair this phone? You'll need a new code from your Mac.")) return;
  try { await api("/api/unpair", {}); } catch (e) { /* forget it here anyway */ }
  forget();
});

// ------------------------------------------------------------------ state
const TONES = { "Working": "doing", "Waiting for you": "waiting", "Not connected": "off", "Paused": "off" };

function render(s) {
  $("status").textContent = s.connected ? (s.busy && s.label === "Listening" ? "Working" : s.label) : "Mac app not connected";
  $("status").dataset.tone = TONES[s.label] || (s.busy ? "doing" : s.connected ? "idle" : "off");
  $("mode").textContent = s.mode ? s.mode.replace("-", " ") : "";
  $("device").textContent = s.device ? s.device.name : "";
  $("stop").hidden = !s.busy;
  $("send").disabled = !s.connected || s.busy;
  $("ticket").textContent = s.current ? "Work order " + String(s.current).padStart(3, "0") : "Work order";

  const c = s.confirm;
  $("confirm").hidden = !c;
  if (c) {
    if (c.id !== lastConfirm) {
      $("confirm-yes").disabled = $("confirm-no").disabled = false;
      if (navigator.vibrate) navigator.vibrate(120);
    }
    $("confirm-summary").textContent = c.summary;
    $("confirm-left").textContent = c.seconds_left + " s";
  }
  lastConfirm = c ? c.id : null;

  const steps = $("steps");
  steps.replaceChildren(...s.steps.map((line, i) => {
    const li = document.createElement("li");
    li.textContent = line;
    if (s.busy && i === s.steps.length - 1) li.className = "now";
    return li;
  }));
  $("steps-empty").hidden = s.steps.length > 0;

  const tasks = $("tasks");
  tasks.replaceChildren(...s.tasks.map((t) => {
    const li = document.createElement("li");
    const title = document.createElement("span");
    title.className = "task-title";
    title.textContent = t.title;
    const state = document.createElement("span");
    state.className = "task-state";
    state.textContent = t.state;
    li.append(title, state);
    if (t.note) {
      const note = document.createElement("span");
      note.className = "task-note";
      note.textContent = t.note;
      li.append(note);
    }
    return li;
  }));
  $("tasks-empty").hidden = s.tasks.length > 0;

  previewOn = !!s.preview;
  $("preview-block").hidden = !previewOn;
}

let previewUrl = null;
let previewAt = 0;
async function refreshPreview() {
  if (!previewOn || Date.now() - previewAt < 3000) return;
  previewAt = Date.now();
  try {
    const res = await fetch("/api/preview", { headers: { Authorization: "Bearer " + token }, cache: "no-store", credentials: "omit" });
    if (!res.ok) return;
    const url = URL.createObjectURL(await res.blob());
    $("preview").src = url;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = url;
  } catch (e) { /* next time */ }
}

async function poll() {
  if (!token) return;
  try {
    const { status, data } = await api("/api/state");
    if (status === 200 && data.ok) {
      failures = 0;
      render(data);
      refreshPreview();
    } else if (status !== 401) {
      failures++;
    }
  } catch (e) {
    failures++;
    $("status").textContent = "Can't reach your Mac";
    $("status").dataset.tone = "off";
  }
}

function start() {
  show("main");
  stop();
  poll();
  timer = setInterval(() => { if (document.visibilityState === "visible") poll(); }, POLL_MS * (failures > 3 ? 4 : 1));
}

function stop() {
  if (timer) clearInterval(timer);
  timer = null;
}

document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && token) poll(); });

const linked = pairFromLink();
if (token && !linked) start(); else show("pair");
