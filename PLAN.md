# Work For Me: plan and memory

This file is the project's memory across chats. Read it first in a new session,
and keep it current.

## What this is

- A voice and screen agent for macOS: you talk, it clicks and types for you.
- Built on [freefall](https://github.com/walidboulanouar/freefall) 0.2.0 (MIT),
  imported at upstream commit `2c67a77`, then renamed and extended.
- Main target: the owner's M1 MacBook. Windows and Linux clients came with the
  base and are kept building, but are not the focus.
- Default AI: Claude (Anthropic). Any model still works.

## Owner's rules

- Keep replies simple, in bullets. Explain in depth only when asked.
- Never change or build anything without a full, final yes.
- No "AI slop" design: no gradients, glows, sparkles, robot mascots or
  "AI magic" wording.
- Develop on branch `claude/cool-johnson-msub6e`. The repo is public.
- Never commit keys. The owner's Anthropic key goes in the app (Keychain), or in
  the cloud environment's settings as `ANTHROPIC_API_KEY`, never in chat or git.

## How it is built and checked

- Python brain: `src/workforme/`, tests in `tests/` (`.venv/bin/python -m pytest -n 8`).
- Swift Mac app: `app/` (only builds on macOS, so the cloud session cannot
  build it).
- `.github/workflows/mac-app.yml` builds `WorkForMe-macOS.dmg` on GitHub's Mac
  machines for every push to `main` or `claude/**`. Download it from that run's
  Artifacts. It is ad-hoc signed: the first open needs System Settings >
  Privacy & Security > Open Anyway.
- `.github/workflows/ci.yml` runs every test (Python, Rust, Swift) on push.
- App screenshots: `app/scripts/ui-shots.sh` (Mac only), also run in CI.

## Design: "work order"

You hand it a job; it works through the job like a carbon-copy work ticket.

| Role | Color | Hex |
|---|---|---|
| What you asked (paper) | white | `#F7F8F9` |
| What it is doing now | canary | `#F5D94A` |
| Needs your OK | pink copy | `#F2A7B8` |
| Its marks on screen | ballpoint blue | `#2140B8` |
| Dark mode background | carbon | `#151A2E` |

- Type: the system font (SF Pro) for UI text; Courier Prime for the typed step
  list; a condensed face for small form labels, used sparingly.
- Signature: before a click, a ballpoint circle draws itself around the target;
  a finished step gets an ink tick. That is the only animation.
- Words: buttons say what they do ("Do it", "Stop", "Undo that").
- Fonts: Courier Prime (SIL OFL 1.1) in `app/Resources/Fonts`, copied into the
  app by `app/scripts/bundle.sh`.
- App icon: `python3 app/scripts/make_icon.py` (needs Pillow) writes
  `app/Resources/AppIcon.icns`. Menu-bar icon: the ink loop (`StatusIcon`).

## Feature list (all approved by the owner, built together)

Status: [ ] not started, [~] in progress, [x] done and tested.

- [x] Base: import, rename to Work For Me, Mac DMG build in CI
- [x] New UI in the work-order style: command bar, job receipt, ink circle,
      Jobs window, Settings, onboarding (screenshots checked, light and dark)
- [x] Speed: prompt caching (Claude), start planning on partial speech,
      smarter end of speech, skip the safety model for clearly safe clicks
- [x] Act through apps directly (AppleScript, Shortcuts, URL schemes)
- [x] Skill packs (Gmail, Slack, Excel and more)
- [x] Direct browser control (read and act on the page, not pixels)
- [x] Memory: people, preferences, past tasks ("email John" knows which John)
- [x] Teach mode: do it once, it repeats it with new values
- [x] Scheduled tasks (off by default)
- [x] Undo recent actions
- [x] Phone remote (off by default, home Wi-Fi only, pairing code)
- [x] Claude (Auto): Haiku for small jobs, Sonnet for chains, one model up when
      a step fails twice. Cost on each receipt, $5 daily cap that asks first.
- [x] One switch instead of hold-to-talk: on, it listens and does what is said;
      off, it sleeps with the microphone closed. Always off at launch. Needs the
      speech model on the Mac. Tested with stand-ins for the microphone, not
      yet with a real one
- [x] A new picture of the screen whenever a job needs one, also when nothing
      moves; the capture starts again after sleep or an error
- [x] Its own key presses never flip the switch; ⌘ and ⇧⌘ keys are refused as
      shortcuts; the model knows the words were heard and may be misheard
- [x] Errors in plain words. The receipt has an X, a click elsewhere closes it,
      errors leave by themselves
- [x] A small bar of one line instead of the big popup; a click opens the whole
      receipt (`Strip.swift`)
- [x] Your words show on the bar while you talk
- [x] Faster start: plans in the pause after a clear request; "Open X and ..."
      opens X before the model is asked; one connection for all steps of a job
- [x] Updates keep the permissions (signature that names the app, proven on
      GitHub's Mac for every build)
- [x] Check my Mac: seven small real checks with their times (`MacCheck.swift`)
- [x] No constant asking: in the owner's own jobs only paying, deleting,
      passwords, and sending or closing something they did not ask for

- [x] Works in front of you with the real mouse and keyboard; a real move of
      the mouse stops it (`ClientSession.takesOver`)
- [x] Simple jobs without a model: apps, websites, web searches, sums, and
      chains of these (`quick.py`, `sums.py`)
- [x] One conversation: "plus 50" and "do it" go on from the last job, the bar
      stays while it is on, and it says what it did not take as meant for it
- [x] A tick only when it happened: opened means in front, keys count only
      when they went to the job's app, a question back is no tick
- [x] Types one key at a time; 20 steps for a job, more for a chain
- [x] Every build does real jobs in the real Calculator and Chrome on GitHub's
      Mac, typed and spoken, and reads the result off the screen
      (`scripts/check_real_jobs.sh`)

"Tested" means the automated tests, with stand-ins for the AI. Nothing has run
against the real Claude API yet, so caching, Auto and the costs still need one
live check with the owner's key.

Safety: it asks before paying, deleting or passwords, and before sending what
was not asked for (`safety/trust.py`). Jobs that are not in the owner's words
(MCP clients, tasks a model added) stay strict. Esc twice stops everything.

## Test scenarios to keep working

- Long chains across apps, for example: "open Teams, download this file, open
  Claude, attach it to this chat and tell it to do X". It works through every
  step, and sends without asking when the owner said to.
- Everyday jobs never ask (`tests/test_own_jobs.py`): a shopping list in Notes,
  a web search, finding a file, a WhatsApp message, closing a tab.

## Log

- 2026-12-16: imported freefall 0.2.0, renamed everything, added the Mac DMG
  workflow. 3647 Python tests and all Rust tests pass in the cloud session.
- 2026-12-16: new look (work order) pushed; the Mac DMG built green on the
  base. Five feature streams run in parallel worktrees (`wt/speed`,
  `wt/actions`, `wt/browser`, `wt/memory`, `wt/schedules`), merged when done.
- 2026-12-22: merged the five feature streams. Claude (Auto), costs and the
  daily cap added (`brain/route.py`, `spend.py`, `decide/claude.py`,
  `WorkForMeCore/Spend.swift`). A question now waits 60 seconds for an OK (it
  was 3, too short for "stop before the send"). Chains get 30 turns and 10
  minutes.
- 2026-12-23: the owner found holding a key and saying "go ahead" for every
  step useless. Now: the switch (`server/listening.py`, `AppState.switchOn`),
  and asking by what a step does (`safety/trust.py`). Before a click on a bare
  point the app says what is there (`ax.query` with x and y).
- 2026-12-24: the first run on the owner's Mac failed with "waiting for a fresh
  frame": ScreenCaptureKit says nothing while the screen stands still, and
  never again after some sleeps. Now `PictureWatch` takes pictures by hand and
  tells a dead stream from a still screen. ⌘L as the switch clashed with the
  browser keys a job presses (`OwnPresses`).
- 2026-12-24: on the owner's Mac "open Chrome" took 20 seconds (every app's
  translated names were read), a search was ticked that never opened, and
  "100 plus 100" did nothing. The app worked behind the windows, so none of it
  was seen. Now it works in front, checks what is in front, and has to pass
  real jobs on a real Mac first.
- 2026-12-24: the real jobs pass, typed and spoken, most in under a second.
  They found two faults first: the speech model's address was gone, and a sum
  right after "open Chrome" was typed into the page and ticked.
- Later: the Rust line parser lacks `action`; "Clear memory" should also clear
  people; a setting for which Shortcuts may run; a Mac notification when a
  scheduled job waits for an OK.
