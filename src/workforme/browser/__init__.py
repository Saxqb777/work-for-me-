"""Browser control: a Work For Me extension in Chromium browsers reads and acts
on the web page in front, by element, instead of screenshots and pixels.

- store.py: pairing codes and paired browsers (data_dir/browser.json).
- bridge.py: the extension's loopback WebSocket (/v1/browser) and its requests.
- page.py: a page snapshot as an element table in the frame's pixels, and the
  element source a session's planner reads.

What the extension can see and do: clients/browser-extension/README.md.
"""
