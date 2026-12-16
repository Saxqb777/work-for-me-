// The popup: shows the link's state, pairs with a code from Work For Me, unpairs.
const $ = (id) => document.getElementById(id);
const WORDS = {
  idle: "Starting",
  connecting: "Connecting",
  connected: "Connected",
  unpaired: "Not paired",
  refused: "Code not accepted",
  offline: "Work For Me not reachable",
};

function show(answer) {
  if (!answer || !answer.state) return;
  const st = answer.state;
  const chip = $("status");
  chip.textContent = WORDS[st.status] || st.status;
  chip.className = `chip ${st.status}`;
  $("detail").hidden = !st.detail;
  $("detail").textContent = st.detail || "";
  const paired = answer.paired !== undefined ? answer.paired : st.status === "connected";
  $("pair").hidden = paired && st.status !== "refused";
  $("paired").hidden = !paired;
  $("device").textContent = (st.device && st.device.name) || "this browser";
  if (answer.port) $("port").value = String(answer.port);
}

async function ask(msg) {
  try { return await chrome.runtime.sendMessage(msg); } catch (e) { return { error: "the extension is restarting" }; }
}

async function refresh() { show(await ask({ cmd: "status" })); }

$("pairButton").addEventListener("click", async () => {
  $("pairButton").disabled = true;
  const out = await ask({ cmd: "pair", code: $("code").value, port: Number($("port").value) });
  $("pairButton").disabled = false;
  if (out && out.error) {
    $("detail").hidden = false;
    $("detail").textContent = out.error;
    return;
  }
  $("code").value = "";
  refresh();
});

$("forget").addEventListener("click", async () => {
  await ask({ cmd: "forget" });
  refresh();
});

chrome.runtime.onMessage.addListener((msg) => {
  if (msg && msg.kind === "state") refresh();
});

refresh();
