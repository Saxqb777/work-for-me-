# Work For Me browser link

A small extension for Chromium browsers (Chrome, Edge, Brave, Arc, Vivaldi,
Opera). With it, Work For Me reads the buttons, links and fields of the tab in
front and acts on them directly, by element, instead of looking for them on the
screen. That is faster and does not miss. Without it, Work For Me works on the
screen as before.

## Install (about one minute)

1. Get this folder (`clients/browser-extension`) onto your Mac: it is in the
   Work For Me source folder.
2. In the browser, open the extensions page: `chrome://extensions`
   (Edge: `edge://extensions`, Brave: `brave://extensions`, Arc: Extensions,
   then Manage extensions).
3. Turn on **Developer mode** (top right).
4. Press **Load unpacked** and choose the `browser-extension` folder.
5. Pin it: the extensions icon in the toolbar, then the pin next to Work For Me.

## Pair it (once per browser)

1. Make a code. In Work For Me: Jobs window, Browser, **Pair a browser**. Or in Terminal:

   ```bash
   workforme browser pair
   ```

   You get an 8-character code such as `KX7P-3MNQ`. It works once, for 5
   minutes, and stops after 5 wrong tries.
2. Click the Work For Me icon in the browser, type the code, keep the port at
   8765 (change it only if you started the brain with another `--port`), and
   press **Pair this browser**.
3. The status turns to **Connected**. The browser remembers the pairing; you
   do not pair again after a restart.

The pairing belongs to this copy of the extension: Chromium names an unpacked
extension after its folder, so after moving the folder, pair again.

To see paired browsers: `workforme browser`. To unpair one: `workforme browser
unpair <id>` (or no id for all of them); its open connection ends at the next
request. **Unpair this browser** in the extension forgets the pairing on the
browser's side.

## What it can see

- Only when Work For Me asks, while it works on something you asked for: the
  visible buttons, links, fields, menus and checkboxes of the tab in front, with
  their names, their labels and the text in them, the page's address and title,
  and where each one is on the page.
- **Never password fields.** A field of type password, a field the page marks
  as a password or one-time code, or a field named like one (password, PIN,
  CVC) is left out of every read and is never typed into. A field that turns
  into a password field after it was read is refused (`secure_field`).
- **Never card numbers.** Card fields (`autocomplete="cc-..."`) are listed by
  name only, without their value.
- Nothing hidden, off screen or covered by something else on the page.
- The page's text is treated as untrusted: it is labelled so for the model, and
  every action still passes Work For Me's safety checks. Sends, deletes,
  payments and anything risky still ask you first, as on the screen.

It acts only on elements of a read it made, in the same tab, while that tab is
still in front. Right before acting it reads the element again; if its role,
name or place changed, it does nothing and answers `stale_target`, and Work For
Me looks again.

## Security

- **This Mac only.** It connects to `ws://127.0.0.1:<port>/v1/browser` and
  nowhere else; its content security policy allows no other connection. The
  brain accepts that endpoint only from a loopback address, with a loopback
  `Host` and a `chrome-extension://` origin, which no web page can send. Web
  pages also cannot reach the brain's session endpoint (any `Origin` is refused).
- **Pairing.** The one-time code is traded for a random 256-bit token. The brain
  stores only its SHA-256 hash, in `~/.workforme/browser.json` (mode 0600),
  bound to this extension's origin: the token is useless from any other
  extension. Failed hellos are limited for the whole brain (10 a minute).
- **Limits.** Each connection may send 80 messages at once and 40 a second after
  that, each at most 512 KB, or it is closed.
- **No remote code.** The brain sends data, never code: each request maps to a
  fixed function in `content.js`, which runs in the extension's isolated world
  where the page cannot call it.
- **Permissions, and why:** `storage` (the token and port), `scripting` (to read
  and act on the tab in front, only when asked), `alarms` (to reconnect after
  the browser sleeps), and access to `http` and `https` pages (needed to read
  them; nothing is read until Work For Me asks). No history, cookies, downloads
  or tabs permission.

## Limits

- The top page only: content inside frames (iframes) is not listed; Work For
  Me uses the screen there.
- A click made by the extension cannot open a file picker or, on most sites, a
  new tab or window: browsers allow those only for a real click. Work For Me
  uses the screen for those.
- The circle Work For Me draws where it acts assumes the page starts right under
  the toolbar. With DevTools docked or a side panel open it may land a little
  off; the action itself goes by element and is not affected.
- Safari and Firefox are not supported yet.

## Files

| File | What it does |
|---|---|
| `manifest.json` | Manifest V3, permissions, the content security policy |
| `background.js` | The connection to the brain, pairing, requests |
| `content.js` | Reads and acts on the page (injected only when asked) |
| `popup.html`, `popup.js`, `popup.css` | Status, pairing, unpairing |
| `PROTOCOL.md` | The messages between the extension and the brain |

Tests: `tests/test_browser_e2e.py` loads this folder into Chromium with
Playwright and checks reading, acting, re-checking and that passwords never
show up.
