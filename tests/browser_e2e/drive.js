// Drives Chromium with the unpacked Work For Me extension for tests/test_browser_e2e.py:
// pairs it through its own popup page, opens the test form, prints READY, then
// stays until "quit" arrives on stdin.
//   node drive.js <extension dir> <brain port> <pairing code> <form url> <profile dir>
const { chromium } = require("playwright");
const readline = require("readline");

async function main() {
  const [ext, port, code, formUrl, profile] = process.argv.slice(2);
  const context = await chromium.launchPersistentContext(profile, {
    channel: "chromium", // the full browser in new headless mode: it runs extensions
    headless: true,
    viewport: { width: 1000, height: 700 },
    args: [`--disable-extensions-except=${ext}`, `--load-extension=${ext}`],
  });
  let [worker] = context.serviceWorkers();
  if (!worker) worker = await context.waitForEvent("serviceworker", { timeout: 15000 });
  const id = new URL(worker.url()).host;
  const popup = await context.newPage();
  await popup.goto(`chrome-extension://${id}/popup.html`);
  await popup.fill("#code", code);
  await popup.fill("#port", port);
  await popup.click("#pairButton");
  await popup.waitForFunction(() => document.getElementById("status").textContent === "Connected", null, { timeout: 15000 });
  const status = await popup.textContent("#status");
  await popup.close();
  for (const p of context.pages()) if (p.url() === "about:blank") await p.close();
  const page = await context.newPage();
  await page.goto(formUrl);
  await page.bringToFront();
  console.log(JSON.stringify({ ready: true, status, id }));
  const rl = readline.createInterface({ input: process.stdin });
  for await (const line of rl) {
    if (line.trim() === "quit") break;
  }
  await context.close();
}

main().catch((e) => {
  console.log(JSON.stringify({ ready: false, error: String(e && e.stack || e) }));
  process.exit(1);
});
