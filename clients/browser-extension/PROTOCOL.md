# Browser link protocol, v1

The extension's service worker keeps one WebSocket to the brain:
`ws://127.0.0.1:<port>/v1/browser` (the brain's `serve` port, 8765 by
default). Text frames, one JSON object each. Separate from the session
protocol (`protocol/workforme-protocol.v1.json`, `/v1/session`), which is
unchanged by it.

## Handshake rules (brain side, `src/workforme/server/__init__.py` origin_policy)

- Exactly one `Origin` header, `chrome-extension://` plus 32 letters a-p.
- Exactly one `Host` header naming `127.0.0.1`, `localhost` or `[::1]`.
- The peer address is loopback.

Anything else gets HTTP 403 before the WebSocket opens.

## Extension to brain

| type | fields | when |
|---|---|---|
| `hello` | `v: 1`, `brands: [string]`, and either `pair_code` (+ `name`) or `token` | first message, within 5 s |
| `result` | `id` (the request's), `ok: bool`, then the request's answer, or `error` | once per request |
| `focus` | `focused: bool` | the browser's window gained or lost focus |
| `ping` | | every 20 s (keeps the service worker alive) |

## Brain to extension

| type | fields | when |
|---|---|---|
| `welcome` | `v: 1`, `device`, `name`, `token` (only after pairing) | after a good hello |
| `refused` | `reason` | before closing with 1008 for a bad hello |
| `snapshot` | `id`, `text?: bool` | read the tab in front |
| `act` | `id`, `table`, `n`, `action` (`press`, `type`, `focus`), `text?`, `dry_run` | act on element `n` of a read |
| `pong` | | answers `ping` |

### snapshot result

```json
{"type": "result", "id": "r1", "ok": true, "table": "12.t3", "truncated": false,
 "tab": {"url": "https://example.com/a", "title": "A", "zoom": 1},
 "window": {"left": 0, "top": 25, "width": 1440, "height": 875, "state": "normal", "focused": true},
 "viewport": {"width": 1440, "height": 788, "dpr": 2},
 "elements": [{"n": 1, "role": "textbox", "name": "Email", "value": "sam@example.com",
               "x": 20, "y": 40, "w": 300, "h": 28}]}
```

`elements[]`: `n` (1-150), `role` (button, link, textbox, textarea, editor,
searchbox, checkbox, switch, radio, combobox, select, tab, menuitem, option,
slider, disclosure), `name`, and optionally `label`, `placeholder`, `help`,
`id`, `value`, `ancestor`, `dialog`, `layer` (`dialog` or `menu`, listed
first), `enabled: false`. Rects are viewport CSS pixels of the visible part.
With `text: true` the result also has `text`: the page's visible text, at most
4000 characters. Errors: `no_page` (no http or https tab in front),
`read_failed`.

### act result

`{"type": "result", "id": "r2", "ok": true, "via": "dom-click"}` (`dom-focus`,
`dom-insert`, `dom-select`, `dry-run`), or `ok: false` with `error`:
`stale_target` (the element changed, moved more than 8 px, is covered, the page
reloaded, or the tab is no longer in front), `element_disabled`,
`secure_field`, `not_editable`, `use_type` (a list: choose with `type`),
`no_option`, `focus_failed`, `type_failed`, `bad_request`.

`press` clicks a control (pointer and mouse events, then `click()`); on a text
field it focuses it. `type` focuses and inserts at the caret (the end of a
field it was not already in); `\n` in a one-line field presses Enter; on a
`select` it chooses the option with that text. `focus` focuses.

## Closing codes

- 1008: not an extension, a bad hello, not paired or unpaired, or too many or
  too large messages.
- 1013: too many failed hellos in the last minute.
