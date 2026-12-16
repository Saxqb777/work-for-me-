// Work For Me: reads and acts on the page in front, only when the brain asks
// (background.js injects this file and calls globalThis.__wfm). It runs in
// the extension's isolated world: the page cannot call it or see its state.
//
// Never read or typed: password fields (type=password, or autocomplete
// current-password / new-password / one-time-code). Card fields (autocomplete
// cc-*) are listed without their value. Everything else it returns is the
// page's own text: untrusted, and treated so by the brain.
(() => {
  if (globalThis.__wfm) return;

  const MAX_ELEMENTS = 150;
  const MAX_TEXT = 200;
  const KEPT_TABLES = 3;
  const DRIFT_PX = 8; // an element that moved more than this since the read is stale
  const tables = new Map(); // table id -> Map(n -> record)
  let serial = 0;

  const ROLE_ATTR = {
    button: "button", link: "link", textbox: "textbox", searchbox: "searchbox",
    checkbox: "checkbox", switch: "switch", radio: "radio", combobox: "combobox",
    tab: "tab", menuitem: "menuitem", menuitemcheckbox: "menuitem", menuitemradio: "menuitem",
    option: "option", slider: "slider", spinbutton: "textbox",
  };
  const BUTTON_INPUTS = new Set(["button", "submit", "reset", "image", "file", "color"]);
  const TEXT_INPUTS = new Set(["", "text", "email", "url", "tel", "number", "date", "datetime-local",
    "month", "week", "time"]);
  const SECRET_AUTOCOMPLETE = /\b(current-password|new-password|one-time-code)\b/i;
  // Letters around a word, not \b: "password_visible" and "user_pin" count too.
  const SECRET_NAME = /pass(?:word|wd|code)?(?![a-z])|passwort|contrase|mot de passe|(?<![a-z])(?:pwd|pin|otp|cvc|cvv|csc)(?![a-z])|security code/i;
  const SELECTOR = [
    "a[href]", "button", "input", "select", "textarea", "summary", "[role]",
    "[contenteditable='']", "[contenteditable='true']", "[contenteditable='plaintext-only']",
  ].join(",");

  const clean = (s, max = MAX_TEXT) => {
    if (typeof s !== "string") return "";
    return s.replace(/[\u0000-\u001f\u007f-\u009f​-‏‪-‮⁦-⁩]/g, " ")
      .replace(/\s+/g, " ").trim().slice(0, max);
  };

  function isSecret(el) {
    if (!(el instanceof HTMLElement)) return false;
    if (el instanceof HTMLInputElement) {
      if (el.type === "password") return true;
      if (SECRET_AUTOCOMPLETE.test(el.getAttribute("autocomplete") || "")) return true;
      // A "show password" toggle turns the field into type=text: its name
      // still says what it holds.
      const labels = labelsOf(el);
      const named = [el.name, el.id, el.getAttribute("aria-label"), el.getAttribute("placeholder"), ...labels].join(" ");
      if (SECRET_NAME.test(named)) return true;
    }
    // A password field's own label or container cannot make it readable, and
    // a wrapper around one (a custom widget) is not typed into either.
    return !!(el.querySelector && el.querySelector("input[type=password]") && el.matches("[contenteditable],[role=textbox]"));
  }

  function isCard(el) {
    const ac = (el.getAttribute && el.getAttribute("autocomplete")) || "";
    return /\bcc-/i.test(ac);
  }

  function roleOf(el) {
    const attr = (el.getAttribute("role") || "").trim().split(/\s+/)[0].toLowerCase();
    if (attr) return ROLE_ATTR[attr] || null;
    const tag = el.tagName;
    if (tag === "A") return el.hasAttribute("href") ? "link" : null;
    if (tag === "BUTTON") return "button";
    if (tag === "SELECT") return "select";
    if (tag === "TEXTAREA") return "textarea";
    if (tag === "SUMMARY") return "disclosure";
    if (tag === "INPUT") {
      const type = (el.getAttribute("type") || "").toLowerCase();
      if (type === "hidden" || type === "password") return null;
      if (BUTTON_INPUTS.has(type)) return "button";
      if (type === "checkbox") return "checkbox";
      if (type === "radio") return "radio";
      if (type === "range") return "slider";
      if (type === "search") return "searchbox";
      return TEXT_INPUTS.has(type) ? "textbox" : null;
    }
    if (el.isContentEditable) return "editor";
    return null;
  }

  // A label's own words: not the text of the control inside it (a select's
  // options, a field's value) nor anything hidden.
  function labelText(label) {
    let out = "";
    const walk = (node) => {
      for (const c of node.childNodes) {
        if (c.nodeType === Node.TEXT_NODE) out += c.textContent;
        else if (c.nodeType === Node.ELEMENT_NODE) {
          if (c.matches("input, select, textarea, button, [contenteditable], script, style")) continue;
          const st = getComputedStyle(c);
          if (st.display === "none" || st.visibility === "hidden") continue;
          walk(c);
          out += " ";
        }
      }
    };
    walk(label);
    return clean(out);
  }

  function labelsOf(el) {
    return el.labels ? Array.from(el.labels).map(labelText).filter(Boolean) : [];
  }

  function textOf(ids) {
    return clean(ids.split(/\s+/).map((id) => {
      const ref = id && document.getElementById(id);
      return ref ? ref.innerText || ref.textContent || "" : "";
    }).join(" "));
  }

  function nameOf(el, role) {
    const by = el.getAttribute("aria-labelledby");
    if (by) { const t = textOf(by); if (t) return t; }
    const aria = clean(el.getAttribute("aria-label") || "");
    if (aria) return aria;
    const labels = labelsOf(el);
    if (labels.length) return clean(labels.join(" "));
    if (el instanceof HTMLInputElement && BUTTON_INPUTS.has(el.type)) {
      const t = clean(el.value || el.alt || "");
      if (t) return t;
    }
    if (["button", "link", "tab", "menuitem", "option", "checkbox", "radio", "switch", "disclosure"].includes(role)) {
      const t = clean(el.innerText || el.textContent || "");
      if (t) return t;
      const img = el.querySelector && el.querySelector("img[alt], svg[aria-label]");
      if (img) { const a = clean(img.getAttribute("alt") || img.getAttribute("aria-label") || ""); if (a) return a; }
    }
    return clean(el.getAttribute("title") || "");
  }

  function valueOf(el, role) {
    if (isCard(el)) return "";
    if (role === "checkbox" || role === "radio" || role === "switch") {
      const checked = el instanceof HTMLInputElement ? el.checked : el.getAttribute("aria-checked") === "true";
      return checked ? "checked" : "unchecked";
    }
    if (el instanceof HTMLSelectElement) {
      const o = el.selectedOptions && el.selectedOptions[0];
      return o ? clean(o.label || o.text || "") : "";
    }
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
      if (role === "button") return "";
      return clean(el.value || "");
    }
    if (role === "editor") return clean(el.innerText || "");
    const now = el.getAttribute("aria-valuetext") || el.getAttribute("aria-valuenow");
    return clean(now || "");
  }

  function layerOf(el) {
    const d = el.closest("dialog[open], [role=dialog], [role=alertdialog], [aria-modal=true]");
    if (d) return { layer: "dialog", box: d };
    const m = el.closest("[role=menu], [role=listbox], [role=menubar]");
    if (m && (m.getAttribute("role") !== "menubar")) return { layer: "menu", box: m };
    return null;
  }

  function dialogText(box) {
    if (!box) return "";
    const by = box.getAttribute("aria-labelledby");
    const title = (by && textOf(by)) || clean(box.getAttribute("aria-label") || "");
    const body = clean(box.innerText || "", 200);
    return clean(title ? `${title}: ${body}` : body);
  }

  function ancestorName(el) {
    const a = el.parentElement && el.parentElement.closest("[aria-label], fieldset, [title]");
    if (!a) return "";
    if (a.tagName === "FIELDSET") {
      const legend = a.querySelector("legend");
      return clean(legend ? legend.innerText : "");
    }
    return clean(a.getAttribute("aria-label") || a.getAttribute("title") || "");
  }

  function enabled(el) {
    if (el.matches(":disabled")) return false;
    return !el.closest("[aria-disabled=true]");
  }

  function deepHit(x, y) {
    let hit = document.elementFromPoint(x, y);
    while (hit && hit.shadowRoot) {
      const inner = hit.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    return hit;
  }

  function composedContains(outer, inner) {
    for (let n = inner; n; n = n.parentNode || n.host) {
      if (n === outer) return true;
    }
    return false;
  }

  // The visible part of el in viewport CSS pixels, or null when nothing of it
  // shows (off screen, hidden, or covered by something on top at its centre).
  function visibleBox(el) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return null;
    const vw = window.innerWidth, vh = window.innerHeight;
    const x0 = Math.max(0, r.left), y0 = Math.max(0, r.top);
    const x1 = Math.min(vw, r.right), y1 = Math.min(vh, r.bottom);
    if (x1 - x0 < 2 || y1 - y0 < 2) return null;
    const style = getComputedStyle(el);
    if (style.visibility !== "visible" || style.display === "none") return null;
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    const hit = deepHit(cx, cy);
    if (hit && !composedContains(el, hit) && !(hit instanceof HTMLLabelElement && hit.control === el)) {
      // A styled checkbox hides its input under its label; anything else on
      // top (a banner, an overlay) covers it.
      const label = hit.closest && hit.closest("label");
      if (!(label && label.control === el)) return null;
    }
    return { x: x0, y: y0, w: x1 - x0, h: y1 - y0, rect: { x: r.left, y: r.top, w: r.width, h: r.height } };
  }

  function collect(root, out, seen) {
    for (const el of root.querySelectorAll(SELECTOR)) {
      if (!seen.has(el)) { seen.add(el); out.push(el); }
    }
    for (const host of root.querySelectorAll("*")) {
      if (host.shadowRoot) collect(host.shadowRoot, out, seen);
    }
  }

  function describe(el) {
    if (!(el instanceof HTMLElement) || isSecret(el)) return null;
    const role = roleOf(el);
    if (!role) return null;
    const box = visibleBox(el);
    if (!box) return null;
    const layer = layerOf(el);
    const d = { role, name: nameOf(el, role), x: box.x, y: box.y, w: box.w, h: box.h, rect: box.rect };
    const label = labelsOf(el)[0] || "";
    if (label && label !== d.name) d.label = label;
    const placeholder = clean(el.getAttribute("placeholder") || "");
    if (placeholder) d.placeholder = placeholder;
    const help = clean(el.getAttribute("title") || el.getAttribute("aria-description") || "");
    if (help && help !== d.name) d.help = help;
    if (el.id) d.id = clean(el.id, 64);
    const value = valueOf(el, role);
    if (value) d.value = value;
    if (!d.name) { const a = ancestorName(el); if (a) d.ancestor = a; }
    if (!enabled(el)) d.enabled = false;
    if (layer) { d.layer = layer.layer; const t = dialogText(layer.box); if (t && layer.layer === "dialog") d.dialog = t; }
    return d;
  }

  function snapshot(req) {
    const els = [];
    collect(document, els, new Set());
    const found = [];
    for (const el of els) {
      const d = describe(el);
      if (d) found.push([el, d]);
      if (found.length > 600) break;
    }
    // On top first (an open dialog or menu), then the page in reading order.
    found.sort((a, b) => (b[1].layer ? 1 : 0) - (a[1].layer ? 1 : 0));
    const id = `t${++serial}`;
    const records = new Map();
    const elements = [];
    for (const [el, d] of found.slice(0, MAX_ELEMENTS)) {
      const n = elements.length + 1;
      records.set(n, { ref: new WeakRef(el), role: d.role, name: d.name, rect: d.rect });
      const item = { n, role: d.role, name: d.name, x: Math.round(d.x), y: Math.round(d.y), w: Math.round(d.w), h: Math.round(d.h) };
      for (const k of ["label", "placeholder", "help", "id", "value", "ancestor", "dialog", "layer"]) {
        if (d[k] !== undefined) item[k] = d[k];
      }
      if (d.enabled === false) item.enabled = false;
      elements.push(item);
    }
    tables.set(id, records);
    while (tables.size > KEPT_TABLES) tables.delete(tables.keys().next().value);
    const out = {
      table: id,
      elements,
      truncated: found.length > MAX_ELEMENTS,
      viewport: { width: window.innerWidth, height: window.innerHeight, dpr: window.devicePixelRatio },
    };
    if (req && req.text) out.text = clean(document.body ? document.body.innerText : "", 4000);
    return out;
  }

  function stale() { return { ok: false, error: "stale_target" }; }

  function setValue(el, value) {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
    setter.call(el, value);
  }

  function insertText(el, text) {
    if (!text) return true;
    const isField = el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement;
    const before = isField ? el.value : el.innerText;
    let done = false;
    try { done = document.execCommand("insertText", false, text); } catch (e) { done = false; }
    const after = isField ? el.value : el.innerText;
    if (done && after !== before) return true;
    if (!isField) return false;
    // execCommand refused (a background window, a date field): set the
    // value the way a user's typing would end, and tell the page.
    const start = el.selectionStart ?? el.value.length, end = el.selectionEnd ?? el.value.length;
    let next;
    try { next = el.value.slice(0, start) + text + el.value.slice(end); } catch (e) { next = el.value + text; }
    setValue(el, next);
    el.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, inputType: "insertText", data: text }));
    return el.value === next;
  }

  function enter(el) {
    const opts = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true };
    const go = el.dispatchEvent(new KeyboardEvent("keydown", opts));
    el.dispatchEvent(new KeyboardEvent("keypress", opts));
    el.dispatchEvent(new KeyboardEvent("keyup", opts));
    if (go && el.form && el instanceof HTMLInputElement) el.form.requestSubmit();
  }

  function focus(el) {
    if (document.activeElement !== el) {
      el.focus({ preventScroll: true });
      if ((el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) && typeof el.selectionStart === "number") {
        try { el.setSelectionRange(el.value.length, el.value.length); } catch (e) { /* number fields have no selection */ }
      }
    }
    return document.activeElement === el || composedContains(el, document.activeElement);
  }

  function press(el, box) {
    const x = box.x + box.w / 2, y = box.y + box.h / 2;
    const base = { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, button: 0, view: window };
    el.dispatchEvent(new PointerEvent("pointerdown", { ...base, pointerType: "mouse", isPrimary: true, buttons: 1 }));
    el.dispatchEvent(new MouseEvent("mousedown", { ...base, buttons: 1 }));
    el.focus({ preventScroll: true });
    el.dispatchEvent(new PointerEvent("pointerup", { ...base, pointerType: "mouse", isPrimary: true }));
    el.dispatchEvent(new MouseEvent("mouseup", base));
    el.click();
  }

  function pickOption(el, text) {
    const want = clean(text).toLowerCase();
    const opts = Array.from(el.options).filter((o) => !o.disabled);
    const o = opts.find((o) => clean(o.label || o.text).toLowerCase() === want)
      || opts.find((o) => clean(o.label || o.text).toLowerCase().startsWith(want));
    if (!o) return false;
    el.value = o.value;
    el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
    el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    return true;
  }

  function act(req) {
    const records = tables.get(req && req.table);
    const rec = records && records.get(req.n);
    const el = rec && rec.ref.deref();
    if (!el || !el.isConnected) return stale();
    if (isSecret(el)) return { ok: false, error: "secure_field" };
    // Re-read the element right before acting: the same role and name, about
    // the same place, still visible on top. Anything else: stale_target.
    const now = describe(el);
    if (!now || now.role !== rec.role || now.name !== rec.name) return stale();
    for (const k of ["x", "y", "w", "h"]) {
      if (Math.abs(now.rect[k] - rec.rect[k]) > DRIFT_PX) return stale();
    }
    if (now.enabled === false) return { ok: false, error: "element_disabled" };
    const action = req.action;
    const typing = action === "type";
    if (typing && typeof req.text !== "string") return { ok: false, error: "bad_request" };
    const textual = el instanceof HTMLTextAreaElement || el.isContentEditable
      || (el instanceof HTMLInputElement && TEXT_INPUTS.has(el.type || "")) || (el instanceof HTMLInputElement && el.type === "search");
    if (typing && !textual && !(el instanceof HTMLSelectElement)) return { ok: false, error: "not_editable" };
    if (action === "press" && el instanceof HTMLSelectElement) return { ok: false, error: "use_type" };
    if (!["press", "type", "focus"].includes(action)) return { ok: false, error: "bad_request" };
    if (req.dry_run) return { ok: true, via: "dry-run" };
    if (action === "focus") return focus(el) ? { ok: true, via: "dom-focus" } : { ok: false, error: "focus_failed" };
    if (action === "press") {
      if (textual) return focus(el) ? { ok: true, via: "dom-focus" } : { ok: false, error: "focus_failed" };
      press(el, now);
      return { ok: true, via: "dom-click" };
    }
    if (el instanceof HTMLSelectElement) return pickOption(el, req.text) ? { ok: true, via: "dom-select" } : { ok: false, error: "no_option" };
    if (!focus(el)) return { ok: false, error: "focus_failed" };
    const single = el instanceof HTMLInputElement;
    const parts = single ? req.text.split("\n") : [req.text];
    for (let i = 0; i < parts.length; i++) {
      if (!insertText(el, parts[i])) return { ok: false, error: "type_failed" };
      if (i < parts.length - 1) enter(el);
    }
    return { ok: true, via: "dom-insert" };
  }

  globalThis.__wfm = {
    snapshot: (req) => { try { return snapshot(req); } catch (e) { return { error: "read_failed" }; } },
    act: (req) => { try { return act(req); } catch (e) { return { ok: false, error: "act_failed" }; } },
  };
})();
