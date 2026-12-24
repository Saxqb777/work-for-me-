# Work For Me manual

The full reference: install, command line, models, voice, Live mode, the app, command grammar, safety. Start with [README.md](README.md).

## Install

macOS 14 or later on Apple silicon; Intel Macs are not supported ([see below](#intel-mac)).

The Mac app is built by GitHub for every push: open the repository's **Actions** tab, pick the latest **Mac app** run, and download **WorkForMe-macOS** under Artifacts (you need to be signed in to GitHub). It holds `WorkForMe-macOS.dmg` and its SHA-256.

From source (needs the Command Line Tools, `xcode-select --install`, no Xcode, and Python 3.11+ or [uv](https://docs.astral.sh/uv/)):

```bash
git clone https://github.com/saxqb777/work-for-me- && cd work-for-me-
make app                      # Python brain in .venv + WorkForMe.app, one command
open app/build/WorkForMe.app
```

**First open of the DMG.** Work For Me is not signed with an Apple Developer ID yet, so macOS blocks the first open:

1. Drag Work For Me to Applications and open it once. macOS says it cannot check it.
2. Open System Settings > Privacy & Security and click **Open Anyway** (on macOS 14 you can instead right-click the app and choose **Open**).

Once is enough.

The app starts its own brain. Onboarding asks for three permissions, lets you pick a model and paste its key (saved in your login Keychain), tells you plainly what it will send and to whom (see [What leaves your computer](#what-leaves-your-computer)), then runs a **dry run**: Work For Me plans steps on your real screen and shows where it would act, and clicks nothing. No key yet? Pick **Demo**, a scripted model that needs no key and no network.

To try the same demo from the command line, run `workforme run --provider fake:demo --decider local --text hi`. If the demo's usual click falls outside the screenshot, it uses the center instead.

Terminal only, no app:

```bash
make demo                     # scripted dry run, no key needed
make doctor                   # what is missing, and how to fix it, in plain words
```

To test provider access, run `workforme doctor --ping`. This sends a short text request to each
supported provider with a key and may incur charges. It uses your configured model for a matching
text provider and defaults for the others. To test just one model, use
`workforme doctor --ping --ping-spec gemini:YOUR_MODEL_ID`. A ping that returns no text within
20 tokens is inconclusive about model access and appears as a failed check.

## How it works

```mermaid
flowchart LR
    S[Screen stream<br/>change-gated, timestamped] --> P
    V[Voice<br/>partial transcripts] --> D
    D{Decision model<br/>for me? done? risky?} --> P
    P[Planner model<br/>one command per line] -->|each line as it is written| G
    D --> G
    G[Safety gate<br/>rules, risk, confirmation] --> E[Executor<br/>mouse and keyboard]
    E --> M[Your Mac]
    M -->|fresh frames| S
    U[You: Esc twice,<br/>mouse or keyboard] -.->|stop or pause| E
```

## Features

- **Native macOS app.** A menu-bar app with one switch (click the icon or press ⌃Space: on, it listens and does what you say; off, it sleeps), an on-screen companion that shows where it is about to act, and four input modes: Drive (works in front of you with the real mouse and keyboard, the default), Background (works inside another app while your pointer stays put), Dry-run, and Guide (explains, points and draws, never acts). See [The macOS app](#the-macos-app).
- **Spoken replies, off by default.** Answers are written on screen. Turn on Speak replies (Settings > Voice) and every reply is spoken as it arrives, on your Mac with no key and no network. An OpenAI voice is optional. The talk shortcut (⌃Space by default) or Esc stops it at once.
- **Any model.** One `vendor:model` string picks the planner: OpenAI, Anthropic, Gemini, OpenRouter, Ollama, LM Studio, vLLM or any OpenAI-compatible server. Or your ChatGPT plan, with no API key, through the Codex CLI you already signed in with. No vendor SDKs; every adapter is a thin HTTP client.
- **Continuous screen.** ScreenCaptureKit capture that only sends changed frames, downscaled and timestamped. Retina and multi-display aware. Hide any app from capture with `--exclude-app <bundle id>`.
- **Voice in.** Live microphone or a WAV file. Partial transcripts are checked while you speak, and the agent starts as soon as the request is complete.
- **Voice that stays on your Mac.** `--stt whisper-local` (Settings > Voice > "Use my own Whisper server") turns speech into text on a local Whisper server on 127.0.0.1; other hosts, redirects and proxies are refused. See [Voice that stays on your Mac](#voice-that-stays-on-your-mac).
- **Speak your language.** `--stt-language es` (or fr, de, pt-BR, ar, hi, zh, ja, ko, ru ...) goes to speech-to-text and tells the planner how to read you; commands stay English.
- **Instant commands, no model.** "Scroll down", "next tab", "zoom in", "press cmd+t", "click", "type hello", "open Safari", and "again" or "a little more" after a scroll run in about a millisecond with no model call and no key, through the same safety gate and mode as everything else. So do websites, web searches, sums in Calculator, and any chain of these ("open Chrome and search for flights to Rome"). Anything else goes to the model. See [Command grammar](#command-grammar).
- **Commands run as they stream.** The planner writes one command per line (`click`, `type`, `press`, `drag`, `scroll`, ...) and each line runs the moment it is complete.
- **Fast decision model.** Bounded questions (is this speech for me, is the step done, is this action risky, is the plan stale) go to a typed decision backend: OpenAI Decisions, structured output from any provider, TypeSafe, or an offline heuristic.
- **Realtime and computer-use models.** OpenAI Realtime, Gemini Live and Gemini Computer Use are supported providers.
- **Live mode (preview).** An always-on voice and screen session: one realtime model hears you, watches the screen and acts through tools while you talk. See [Live mode](#live-mode-preview).
- **Six clocks.** Every action logs observation, transport, inference, dispatch, app response and feedback time to local JSONL. `workforme replay` prints the table; `workforme bench` measures capture and provider latency.
- **MCP server.** `workforme mcp` lets other agents (Claude Code, Codex, Cursor) watch the screen, start tasks and send commands through the same safety gate. See [Use it from other agents](#use-it-from-other-agents-mcp).
- **Brain server.** `workforme serve` runs the planner, decision model, safety gate and task list behind a local WebSocket. The macOS app streams frames and audio to it.
- **In front of you.** The app works where you can see it, stops when you move your mouse, and asks only before sending, deleting, paying or entering a password. Esc twice stops everything. The command line stays dry-run unless you pass `--live`. See [Safety](#safety).

## Command line

`make app` (or `make brain-only` to skip the app) puts the `workforme` command in `.venv`. To install by hand instead:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"            # add ,voice for the microphone: ".[dev,voice]"
```

Grant Screen Recording, Accessibility and Input Monitoring to the terminal you run it from, then check your setup. `doctor` shows permissions, which API keys it can see (names only, never values), the selected model and whether its key is available (here, and in the app), and which models answer, then lists what to fix in plain words, with the exact System Settings page to open:

```bash
workforme doctor
```

Dry run on your real screen. It prints the commands and the OS events they would cause, and injects nothing:

```bash
export OPENROUTER_API_KEY=...       # and OPENAI_API_KEY for the decision model
workforme run --dry-run --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

When the dry run looks right, go live. Work For Me asks you to confirm first. Press **Esc twice** within one second to stop everything; touching the mouse or keyboard pauses the agent.

```bash
workforme run --live --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

Talk instead of typing:

```bash
workforme run --voice --provider gemini:gemini-3.1-flash-lite           # microphone
workforme run --voice-file hello.wav --provider gemini:gemini-3.1-flash-lite
workforme run --voice-file hola.wav --stt whisper-local --stt-language es   # voice stays on this Mac (below)
workforme replay runs/                                                  # timing table of the last run
```

### Voice that stays on your Mac

`--stt whisper-local` (in the app: Settings > Voice > "Use my own Whisper server") turns speech into text on a Whisper server on this Mac. Work For Me sends the audio only to a literal loopback address (127.0.0.1 or ::1), never follows a redirect, ignores proxy settings for this call and sends no key. Live mode is refused while it is on, because Live streams the microphone to its model. The text of your request still goes to the model you picked. No model is bundled; install the server once (tested with whisper.cpp v1.9.5, commit `d1be6fde11ac6e0407606b4e42fe72d34add8037`):

```bash
git clone --depth 1 --branch v1.9.5 https://github.com/ggml-org/whisper.cpp
cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_SERVER=ON -DWHISPER_SDL2=OFF -DWHISPER_CURL=OFF
cmake --build whisper.cpp/build -j 8 --target whisper-server
curl -L --fail -o whisper.cpp/models/ggml-base.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin
shasum -a 256 whisper.cpp/models/ggml-base.bin   # 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe
whisper.cpp/build/bin/whisper-server --host 127.0.0.1 --port 8178 \
  --inference-path /v1/audio/transcriptions -l auto -m whisper.cpp/models/ggml-base.bin
workforme doctor --stt whisper-local --stt-language es   # does the local server answer?
```

Use a multilingual model (not `.en`) for other languages, and `-l auto` (the server's own default is English). Another port: `WORKFORME_WHISPER_LOCAL_BASE_URL=http://127.0.0.1:PORT/v1`. `--stt-language` takes an ISO 639-1 code (`es`, `fr`, `de`, `pt-BR`, `ar`, `hi`, `zh`, `ja`, `ko`, `ru` ...).

Per-app notes are instructions the model follows in one app only. They are sent with a request only while that app is the target app or in front, never for other apps, and they never turn confirmations off. Up to 10 apps, 5 notes each; stored in `~/.workforme/app-notes.json`. In the app: Settings > Privacy > Notes for one app, which lists the apps that are running under the names your Mac gives them (so on a French Mac, Mail is Courrier). Set `app_notes = false` in the config to never send them:

```bash
workforme notes add Mail "Sign emails with 'Best, Sam'"
workforme notes                                                         # list them
workforme notes remove Mail                                             # or: workforme notes clear
```

## Live mode (preview)

Live mode keeps one realtime multimodal model connected: it hears you continuously, sees the screen as it changes (about one frame per second while you talk, fewer when idle) and acts through tool calls while you are still speaking. It is separate from the `--live` flag, which only turns off dry-run.

- **Tools.** `act` runs command lines, `find` resolves a described target from the target app's accessibility tree first and falls back to a grounding model, `check` asks the decision model whether something is done, `say` shows text in the speech bubble, and `task` hands longer multi-step work to the regular planner.
- **Same safety.** Every action goes through the same gate as the rest of Work For Me: confirmation for sends, deletes, payments and credentials, the Dry-run, Background and Drive modes, and Esc twice. Raw coordinates are only accepted near something `find` returned.
- **Privacy.** Live streams your voice and the whole screen to the Live model while it is on. In Private mode only the app you pick is captured and read: accessibility lookups read that app only and anything outside its windows is masked out of the frames. Password field values are never read in either mode.
- **Providers.** `live_provider` in `workforme.toml`: `gemini-live:<model>` (default) or `openai-realtime:<model>`. `qwen:<model>` (Qwen Omni realtime) is experimental and untested: the CLI can use it, the app never offers it. `fake:fixture` runs offline for tests.

Turn it on with **Live** in the app's popover, or headless with `app/build/workforme-client connect --target-app FixtureApp --mode background --live`. `workforme bench live` compares Live mode with the planner loop on `FixtureApp`. It reports the runs, success rate, and median and p95 latencies. For the first action it also splits the time into capture to model response, model response to input posted, and posted to result back. Add `--clients headless,overlay` to run the same requests with the companion overlay the app shows. Every run, failures included, goes to `results.json`.

Live mode is a preview. Results with real models are still being measured, and the OpenAI Realtime backend has not been run against the live API yet.

## The macOS app

Work For Me for Mac is a menu-bar app in `app/` (Swift, macOS 14 or later). It captures the screen, streams it with your voice to the Work For Me brain, and runs the brain's commands. Build it with the Command Line Tools; Xcode is not needed.

```bash
make app                             # .venv brain + app/build/WorkForMe.app, ad-hoc signed
make app-debug                       # same with a faster debug build
```

**Updates keep your permissions.** macOS remembers Screen Recording, Accessibility and Microphone together with a rule for which app may use them. For an ad-hoc signature that rule is normally the exact build, so every update lost them. Work For Me is signed with a rule that names the app instead (`scripts/dmg_brain.py requirement`), and every Mac build proves on a throwaway Mac that a second version still has them (`scripts/check_permissions_kept.sh`).

- The price: a program already running on your Mac that calls itself `ai.workforme.app` could use those permissions too. A Developer ID signature has no such gap. `make app-stable` closes it for your own builds: it signs with an identity made on your Mac (`app/scripts/local-identity.sh`).
- Going from an older version, or from one kind of signature to the other, needs one last round: run `tccutil reset All ai.workforme.app`, open the app, and allow them again. It opens its Permissions page when one is missing.
- macOS can still ask once per update for your Mac password, for the saved model key. "Always Allow" ends it for that version.

When nothing answers at the brain URL (`ws://127.0.0.1:8765/v1/session` by default), the app starts the brain from this folder's `.venv` (or with `uv run`) using the model you picked, and stops it when you quit. The key you paste in onboarding or Settings is stored in your login Keychain and handed only to that brain process, as its environment: never over the network, never to files or logs. Saving a key or picking another model restarts that brain, so a pasted key works right away. If something is missing, the popover says what to run. The brain's log is `~/Library/Logs/WorkForMe/brain.log`.

To run the brain yourself (another port, a remote machine, your own keys from the environment), start it first and the app uses it as is, or turn off "Start the brain automatically" in Settings. Keys saved in the app are not sent to a brain you started; export them before `workforme serve`:

```bash
workforme serve --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

**Talk: switch it on.** Click the loop in the menu bar or press ⌃Space (Control and Space) once, from any app. The loop fills in, the menu bar says Listening, and you just talk. The same click or key switches it off, and so does saying "go to sleep". The default key is ⌃⇧Space (Control+Shift+Space) on a Mac with more than one keyboard layout, because macOS switches the input source on ⌃Space there; change it in Settings > Shortcuts. Keys that belong to the app in front (⌘ or ⇧⌘ with a letter, such as ⌘L in a browser) are refused: a job presses them itself. Or press ⇧⌘Space and type. Right-click the loop for the receipt, the Jobs window, Settings and Check My Mac.

| You say or do | What happens |
|---|---|
| "Open Teams and download the report" | A job starts. A pause in the middle is fine: half a sentence waits for the rest |
| More words while a job runs | They go to that job |
| "Stop", "wait", or Stop on the bar | The job ends; it keeps listening |
| "Yes", "no", "no, open Claude instead" | Answers its question |
| "Go to sleep", the icon, ⌃Space | Off: the microphone closes and a running job stops |
| Esc twice | The same, from any app |

- Your words show on the small bar while you talk. They are worked out on this Mac, may still change, and are never saved; only a finished request is acted on.
- When you pause after a clear request, it already asks the model, and shows and does nothing until it is sure you are finished. "Open Teams and ..." opens Teams without asking the model first.
- It always starts off. It also goes off when the Mac locks, sleeps or another user takes over. When only the screen goes dark, a running job finishes first.
- It needs a speech model on this Mac (Settings > Voice). An open microphone is never sent to a company, and the sound is never saved. Only the words of a job go to your model.
- Talk that does not sound like a request is checked first, by its words alone, and ignored when it was not meant for the app. It cannot tell one voice from another: switch it off in meetings.
- While it speaks a reply it does not listen, so it does not take its own voice for a job.
- Speech can mishear a name ("Jimin" for Gmail). The model is told the words were heard, so it goes by what you most likely meant.

**The small bar.** One line under the menu-bar icon. It comes by itself and never takes the keyboard from the app you are in.

| It shows | When |
|---|---|
| Your words | While you talk |
| The step it is on, and Stop | While a job runs |
| The question in pink, with its two buttons | A step needs your OK |
| The answer, what came of it, or what went wrong | At the end |

- Click it for the whole receipt: every step, the time and the cost. A click anywhere else folds it back.
- The X puts it away. The job goes on, and the bar comes back when the job needs your OK or ends.
- An answer stays until you close it. Everything else goes away by itself after a few seconds.

**Check my Mac.** Right-click the loop > Check My Mac, or Settings > General. It runs seven small real checks one after the other: the permissions, a picture of the screen, its brain, a spoken "Open Calculator" (made by the Mac's own voice, without a sound; your microphone stays closed), Calculator opening, Claude looking at the screen, and Claude doing 12 × 12 in Calculator. Each line shows if it worked and how long it took, and the end shows where a Claude step spends its time.

- It costs a cent or two and takes about a minute. The Claude jobs send a picture of the screen, as any job does.
- The window shows no names, keys or screen contents, so you can send a picture of it. A misheard "Open Calculator" is shown as it was understood.
- Afterwards it closes Calculator, unless it was open before, and puts the switch back as it was.

Before you have a model key, try an instant command such as "scroll down" from the onboarding dry run.

If short clips are transcribed in the wrong language, add an ISO 639-1 language code (such as `fr` for French or `zh` for Chinese) at the top level of the brain's `~/.config/workforme/config.toml`:

```toml
stt_language = "fr"
```

Restart the brain for the change to take effect (quit and reopen the app if it starts the brain for you). For a brain you start yourself, you can also set `WORKFORME_STT_LANGUAGE=fr`. The code goes to speech-to-text (OpenAI, Groq, a compatible server, whisper-local or Gemini) and tells the planner how to read you; Live mode detects the language itself. Leave it unset or empty to keep automatic language detection.

The on-device Canary model uses this setting for English (`en`), French (`fr`), German (`de`) and Spanish (`es`). With `auto` or another language, Canary keeps its usual language preference. On-device Parakeet and Whisper still detect the language themselves.

**Permissions.** Onboarding walks you through each one and opens the right System Settings page.

| Permission | Why |
|---|---|
| Screen Recording | frames for the model |
| Accessibility | pressing buttons, focusing fields and inserting text; posting input; noticing when you touch the mouse or keyboard |
| Microphone | open only while the switch (or Live) is on; off, it is closed |

While the switch is on or a job runs, Work For Me takes a new picture of the screen every second even when nothing moves, and one at once when a job needs it. After sleep, a change of screens or an error it starts the capture again by itself. If you stop the sharing from macOS's own menu, it stays stopped until you switch Work For Me off and on.

If screen capture cannot start, the overlay says why. Check Screen Recording for Work For Me under System Settings > Privacy & Security; after granting it, quit and reopen Work For Me, since macOS applies the permission only to a new launch. In Private mode, select an app and keep its window visible on the current desktop, then reconnect. Private mode never falls back to sharing your whole display.

**Four modes.** Pick one in Settings > General. The rest of this manual uses the short names in brackets.

| Mode | What it does | Your pointer | When you touch the mouse or keyboard |
|---|---|---|---|
| Practice (Dry-run) | Plans the input and shows the companion at the target. Posts nothing. | untouched | the current command stops |
| Do it (Drive, the default) | Works in front of you with the real mouse and keyboard, like a person. Settings > Safety > "Let it use my mouse" turns it off. | moves | you take over: the job stops and held keys and buttons are released |
| In background (Background) | Acts in the app it is working on through Accessibility (press, focus, insert text), else sends input to that app only. Another app can stay in front. Some apps do not take input this way. | never moves | nothing: keep working in other apps |
| Show me (Guide) | Answers "how do I...?" out loud, then flies the companion to the right spot with a label and can circle, highlight or draw an arrow. Never clicks or types: the app refuses every acting command in this mode. | never moves | nothing: you are meant to follow along |

In Drive and Dry-run, your mouse and keyboard stop a job once it has done its first step. Before that you may still be letting go of the mouse, so only Esc stops it; and a move or scroll counts from 1.5 seconds after the first step. A nudge does not count (Settings > Safety > When I move my mouse). When Work For Me asks for approval, answer the question as usual: that does not interrupt it.

In Drive, something counts as open only once it is in front of you. If it does not get there within 6 seconds, the step has failed and the job says so.

In every mode, **Esc twice** within one second stops everything. A step that needs your OK shows a question with a countdown, for example "Delete this? It wants to press “Move to Trash” in Finder." Say "yes" or "no", or click. It waits up to 60 seconds (Settings > Safety), and no answer means no.

The companion shows what Work For Me is doing at a glance:

In Background mode, Work For Me checks that Cmd+A selected the entire text field before replacing its contents.

Background mode is tested end to end against `FixtureApp`, a small test app in the package: Work For Me typed into its search field and pressed Search, the result label read back "Results for Jev" through Accessibility, and the frontmost app stayed the same.

For scripts and CI there is a headless client with the same stack and no UI:

```bash
app/build/workforme-client doctor           # permissions, displays, keyboard layout
app/build/workforme-client connect --brain ws://127.0.0.1:8765 --mode background --target-app FixtureApp
```

Swift tests run offline (no capture, no microphone, no posted input; one test starts the brain from `.venv` on a free local port when it exists):

```bash
cd app && ./scripts/test.sh                # use this rather than plain `swift test` with only the Command Line Tools
```

## Use it from other agents (MCP)

`workforme mcp` serves MCP over stdio. For HTTP, set `WORKFORME_MCP_TOKEN` to a random secret generated with `openssl rand -hex 32`, start `workforme mcp --http 127.0.0.1:8766`, and send `Authorization: Bearer <token>` on every request to `http://127.0.0.1:8766/mcp`. Put your provider keys in the environment the server starts in. If a client cannot find `workforme`, use the full path from `command -v workforme`.

Claude Code:

```bash
claude mcp add workforme -- workforme mcp
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.workforme]
command = "workforme"
args = ["mcp"]
```

Cursor (`.cursor/mcp.json`):

```json
{ "mcpServers": { "workforme": { "command": "workforme", "args": ["mcp"] } } }
```

Tools:

| Tool | What it does |
|---|---|
| `workforme_observe` | Latest screen frame plus label, mode and tasks |
| `workforme_run_task` | Start a task (`text`, `mode`, optional `provider` and `decider`); returns a task id |
| `workforme_task_status`, `workforme_tasks` | Follow one task or list them |
| `workforme_act` | Send command lines, validated and passed through the safety gate |
| `workforme_decide` | Ask the decision model typed questions about the current frame |
| `workforme_point` | Hand one mouse step (`Click the "Apply" button`) to the optional pointer lane |
| `workforme_stop` | Stop the planner and cancel pending commands |
| `workforme_set_mode` | Switch between `dry-run`, `background`, `drive` and `guide` while idle |

Run `workforme serve` with the app connected and the MCP server drives the app through the same brain. With no app connected, it captures the screen itself and runs in dry-run only.

## Use any model

| Provider string | Uses |
|---|---|
| `openai:<model>` | OpenAI Responses API, streamed |
| `openai-realtime:<model>` | OpenAI Realtime over WebSocket |
| `anthropic:auto` | Claude, picked by the job (the default). A small job starts on Haiku, a chain across apps on Sonnet; a step that fails twice in a row moves the rest of the job up one model, to Opus at most |
| `anthropic:<model>` | Anthropic Messages API, streamed, always that model |
| `gemini:<model>` | Google Gemini, streamed |
| `gemini-live:<model>` | Gemini Live API (audio and frames in) |
| `gemini-computer-use:<model>` | Gemini Computer Use, actions converted to commands |
| `openrouter:<model id>` | any model on OpenRouter, e.g. `openrouter:anthropic/claude-haiku-5.5` |
| `deepseek:<model>` | DeepSeek Chat Completions, streamed with thinking off, e.g. `deepseek:deepseek-flash` (`deepseek-v4-pro` cannot read images) |
| `ollama:<model>`, `lmstudio:<model>`, `vllm:<model>`, `openai-compatible:<model>` | local or self-hosted servers |
| `chatgpt:` or `chatgpt:<model>` | your ChatGPT plan, no API key: runs the Codex CLI you installed and signed in with (`codex login`), locked down (no shell, apps, web search or MCP servers, read-only, ephemeral) to one tool that returns command lines. In the app: Settings > Models > Use my ChatGPT plan |

Decision models (`--decider`): `openai:gpt-6-luna` (OpenAI Decisions API), `structured:<provider string>` (JSON answers from any provider above), `jev` (TypeSafe), `jev:openrouter:typesafe/jev-1.14` (Jev through OpenRouter's Decisions API, same OpenRouter key as the planner), `nemotron` (NVIDIA Nemotron 3.5 Decision 8B on your own vLLM or SGLang server, no key, text only: frames are not sent, the safety gate keeps its offline check as a floor, a malformed or empty reply asks instead of running, and Live mode's `check` tool and MCP `decide` do not work; `WORKFORME_NEMOTRON_BASE_URL`, default `http://127.0.0.1:8000/v1`), `local` (offline heuristics, used when no key is set).

**What Claude costs.** Work For Me prices every Claude reply from its token counts and the public price list, and keeps the day's total on your computer. `daily_cap_usd` in the config (Settings > Models in the app, default 5, 0 for no cap) is where a job stops before its next step and asks if it should go on. Other providers are not priced or capped. It is an estimate: set a monthly spend limit in the Claude Console as well.

With `run --voice`, Work For Me keeps listening if speech-to-text fails or the decision model cannot tell whether you were addressing it. While waiting for the first request, it reports each kind of failure once and points you to `--stt` or `--decider`.

With `run --voice-file`, the decision model checks whether you were addressing Work For Me. If the model gives no answer, Work For Me skips that utterance and keeps listening. When the file ends without an accepted request, the command exits with code 3 if transcription or a decision failed, or code 1 for silence or background speech alone.

Speech-to-text (`--stt`) for spoken jobs: `openai:gpt-4o-mini-transcribe` by default, `deepseek:asr`, `gemini:<model>`, or on this computer, with no key (table below). `workforme serve` uses `deepseek:asr` by itself when DeepSeek is the model and no OpenAI key is set.

| Model | Download | Notes |
|---|---|---|
| `parakeet:v3` | 670 MB | recommended, 25 European languages |
| `canary:180m-flash` | 580 MB | English, French, German or Spanish, selected with `stt_language` or your system preference |
| `whisper:small` | 250 MB | 99 languages, weaker on single words |
| `whisper:turbo` | 1.1 GB | 99 languages, slow on Intel Macs |

In the app, download and pick one in Settings > Voice. From the command line: `workforme speech-model install parakeet:v3`, then `workforme serve --stt parakeet:v3`. The speech engine (ONNX Runtime, about 121 MB) comes with WorkForMe.dmg; a source install adds it when its Python is 3.12 or 3.13 (`make app`, or `pip install -e '.[local-stt]'`). Nothing installs Python packages later: Settings > Voice only downloads the model. While a model here is in use, your voice stays on this Mac and Live mode stays off. Files come from Hugging Face, pinned to a revision and checked by SHA-256; a copy already downloaded by Handy is reused. After that, transcription is offline. Parakeet and Canary are by NVIDIA (CC BY 4.0), Whisper by OpenAI; the ONNX files are by istupakov and onnx-community.

To remove a downloaded model, run `workforme speech-model remove <model>`, for example `workforme speech-model remove parakeet:v3`. If Windows says a file is in use, close the program using the model and retry. The command prints `missing` once the model folder is gone.

Keys are read from environment variables (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, ...) at call time and never written to disk. Use another variable name with `--key-env anthropic=MY_CLAUDE_KEY`. See `.env.example`.

Pointer lane (optional): with `WORKFORME_POINTER=dexter` and `WORKFORME_DEXTER_URL=ws://host:port/ws` pointing at a running Dexter-1 server, the planner can write `point "Click the \"Apply\" button"` and a small pointer model finds the target. The clicks, scrolls and drags it returns go through the same safety gate and modes. It only sees frames of the one app the client targets. On an M1 Pro (MLX) a step takes about 0.95 s; a 4090-class GPU is built for about 0.13 s. `workforme doctor` checks the connection. The instruction text and the app's frames go to that server: for a remote one use `wss://` or an SSH tunnel and set `DEXTER_SERVER_KEY` (server) and `WORKFORME_DEXTER_KEY` (Work For Me); `ws://` to another host is refused unless `WORKFORME_DEXTER_ALLOW_CLEARTEXT=1`.

## Why it feels fast

- **Continuous screen, not screenshot turns.** Frames stream in as the screen changes, so the planner always sees a recent picture without waiting for a capture step.
- **Commands dispatched line by line.** The first click runs while the model is still writing the second line.
- **Quick judgments on a decision model.** Yes/no and pick-one questions go to a model built for them instead of the planner. On one screenshot, five typed judgments took 736 ms on the OpenAI Decisions API versus 2,619 ms to first text on the Responses API (single run, not a benchmark).
- **Risk checks overlap with streaming.** Each command is assessed as soon as its line arrives, so safety does not wait for the whole reply.

Measured from the end of speech to feedback, the first action and the first answer: [BENCHMARKS.md](BENCHMARKS.md). The benchmark runs offline with no model or network (`make bench-speed`), and the page is rendered from the committed raw runs.


## Command grammar

```
move X Y            click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
press KEY[+KEY]     hold KEY | release KEY                  wait MS
hold mouse [left|right|middle] | release mouse
inspect X Y W H     say "short spoken reply"                done "summary"
task add "..." | task activate ID | task done ID | note "..."
point "Click the \"Apply\" button"   (pointer lane, when configured)
press #N            type #N "text"      focus #N             (accessibility element N)
open "Safari"       open "Downloads"                        (open an app or a folder)
open "https://example.com"   open "mailto:hello@example.com"  (Mac app, web page or mail draft)
point X Y ["label"] | point #N ["label"]                     (Guide mode: show, never act)
circle X Y R        arrow X1 Y1 X2 Y2   highlight X Y W H    clear   (ink on the overlay)
```

**Instant commands.** These requests skip the model: the brain matches them first and sends the lines above through the same safety gate and mode.

| Say or type | Runs |
|---|---|
| scroll up / down [N], scroll down a bit | `scroll` at the pointer (spoken jobs) or the screen centre |
| next tab, previous tab | `press control+tab`, `press control+shift+tab` |
| zoom in, zoom out | `press cmd+=`, `press cmd+-` |
| press cmd+t, press return | `press ...` |
| click, double click, right click | at the pointer when you release the talk shortcut (⌃Space by default) |
| type hello, type "see you at 5, ok" | `type "..."` (quote text that reads like a task) |
| open Safari, open the Downloads folder | `open "..."`: Background opens without taking focus, Drive brings it forward, Dry-run only checks the name |
| open example.com, open github.com/trending | The Mac app adds `https://` to a bare domain and opens it in the default browser. Private mode requires the shared browser. |
| open mailto:hello@example.com?subject=Hello%20there | Start a draft in the default mail app. Only `subject` and `body` are supported. Private mode refuses mail drafts. |
| again, a little more | repeats the last scroll (or half of it) within 15 seconds |

On macOS, `open` can use an app's localized display name even when the Mac uses a different language. After trying filenames and running apps, Work For Me checks names and bundle identifiers in the usual Applications folders. A translated name never wins over another app's filename, bundle identifier or Info.plist name. If several installed apps match at the same level, nothing opens: use the exact filename or the bundle identifier. In Private mode, `open` still opens only the shared app, whichever of its names you use.

Coordinates are screenshot pixels; the executor maps them to screen points. When the app limits itself to one target app, each turn also lists that app's accessibility elements as `#N`, and the model can act on an element by its number instead of guessing pixels. The app checks the element again right before acting and refuses if it changed.

For models that use a 0–1000 grid, Guide scales each point of a pen or marker stroke to the screenshot. It clips the bounds of boxes, highlights, ellipses and eraser marks to the frame. If both ends of a line or arrow land on one pixel, Guide rejects it.

## What leaves your computer

While Work For Me runs, it streams your screen to the model you pick, like other screen agents. The first time, one screen says so before any frame is sent: "Work For Me sends your screen, your voice and the text of the app you are using to <provider>, while it is running." You accept it once. While it is connected, the menu bar shows what goes where: "Screen → OpenAI" while it works for you, "Shared with OpenAI when you ask" while idle, and "OpenRouter (Google model)" when a router passes your request on.

| What | Whole screen (default) | Private mode (one app) |
|---|---|---|
| Screen frames | Every window on the display you use | That app's windows only, the rest black |
| Voice | Only while Live is on. With the switch on, your voice is turned into words on this Mac and only the words of a job are sent | Same |
| Accessibility text | The app being acted on; never password fields | That app only; never password fields |

| Who gets it | What | How often |
|---|---|---|
| Your model (OpenRouter, OpenAI, Anthropic, Google, DeepSeek) | Newest frame, task, accessibility text, your notes for the app in use | Once per planning turn |
| Live model (Google by default, or OpenAI) | Voice and screen | While Live is on: about 1 frame a second while you talk |
| OpenAI, if its key is saved | The action and frame for the safety check | Per click or typed text |

The Mac app never sends a recording outside Live. A brain you run yourself for another client sends push-to-talk audio to the company in its `--stt`, unless that is a speech model on the same computer.

A local model keeps it all on your Mac. Settings > Privacy switches between the whole screen and Private mode.

## Safety

Work For Me acts for you and stays out of your way, and you can always stop it:

- **In front of you by default in the app.** It uses the real mouse and keyboard where you can see it, and stops when you take them. Background (your pointer stays put) and Dry-run (plans, posts nothing) are one click away. The command line stays dry-run unless you pass `--live` and confirm.
- **Asks only before what you cannot undo.** In a job you typed or said, paying, deleting and passwords ask once per job. Sending, signing in, unsubscribing, closing, joining a call and terminal commands ask once, and not at all when your own words asked for it ("send it", "close that tab", "tell Bob I'm late"). "Don't send it" or "check with me first" makes it ask. Everything else runs without a prompt. Words on the screen never count as yours. Settings > Safety turns the questions off, except for closing something and for Shortcuts you have not allowed.
- **Jobs that are not in your words stay strict.** Jobs from MCP clients, and ones a model added by itself, ask before every send, delete, payment, password and close.
- **Esc twice stops everything.** Press it twice within one second; held keys are released. `--live` refuses to start if it cannot listen for this.
- **Your input wins.** In the CLI and in the app's Drive and Dry-run modes, moving the mouse or typing stops the agent. In Background mode you keep working in other apps while it acts, and Esc twice still stops it. The app starts on Relaxed (Settings > Safety > When I move my mouse): a nudge or the drift of a gamepad or head pointer does not count as taking over, while a deliberate move, a click or a key does.
- **Passwords stay out.** Password and secure field values are never read or sent.
- **No telemetry.** Timing logs stay on your machine under `runs/`. Frames go only to the model providers you choose; use a local model if that is not acceptable.
- **MCP stays local.** HTTP binds to `127.0.0.1` and requires a bearer token. Anyone with the token can use the same brain and see screen images. Share it only with trusted clients.

Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).

## FAQ

**Do I need an API key?** Not to try it: the Demo model is scripted and runs offline, and a local model through Ollama needs no key. For real work, one OpenRouter key gives you most models; OpenAI, Anthropic and Gemini keys work directly.

**Where do my keys go?** The app keeps them in your login Keychain and passes the ones the brain needs (your model's key, the Live model's key, and OpenAI's for voice) to the brain it starts, as environment variables of that one process. A brain you start yourself, and the command line, read your environment instead. Keys are never written to files or logs, and provider errors that echo a key back are scrubbed before they are shown or logged.

**What leaves my Mac?** Your whole screen while Work For Me runs (or one app's windows in Private mode), the words of what you ask for (your voice itself only while Live is on), and the text of the app you are using, sent to the providers you picked. See [What leaves your computer](#what-leaves-your-computer). There is no telemetry. Pick a local model if nothing should leave the machine.

**Will it take over my mouse?** While a job runs, yes: it works in front of you. Move your mouse and it stops. To keep your mouse, pick In background in Settings > General, or turn off "Let it use my mouse" in Settings > Safety. Esc twice stops everything in every mode.

**What does `network (cache write failed)` mean in `workforme models`?** The list is fresh, but Work For Me could not save it for offline use. Check that the `catalog` folder under your configured `data_dir` is writable, then retry with `--refresh`.

**Do I need Xcode?** No. The Command Line Tools build and test everything.

**The app says it cannot find its brain.** Run `make app` in the Work For Me folder (it records where the brain lives), then click Retry. `make doctor` explains anything else that is missing.

**Windows or Linux?** In preview. Work For Me runs on macOS 14 or later, and v0.2.0 adds a Windows preview (an MSI installer, not signed yet) and a Linux preview (an AppImage for X11 and Wayland), on the [releases page](https://github.com/saxqb777/work-for-me-/releases). Both still need more testing on real machines, so expect rough edges and please report what you find.

<a id="intel-mac"></a>**Intel Mac?** Not supported in v0.2.0, and not tested. `WorkForMe-macOS.dmg` is built for Apple silicon only. A source install (`make app`) stops at the `cryptography` package: since version 49 it ships no ready-made wheel for Intel Macs, so pip builds it, which needs a Rust toolchain and OpenSSL 3 (macOS only has LibreSSL). Work For Me does not pin an older `cryptography` because those versions have known security advisories. To try anyway, at your own risk: install Rust with [rustup](https://rustup.rs) and OpenSSL 3 (for example Homebrew's `openssl@3` formula), then run `export OPENSSL_DIR="$(brew --prefix openssl@3)"` and `make app` (the [cryptography install docs](https://cryptography.io/en/latest/installation/#building-cryptography-on-macos) have the details). Other parts may still not work on an Intel Mac.

## Roadmap

- Signed and notarized app downloads, so you do not need to build the app yourself.
- MCP server: more tools and remote brains.
- More providers and decision backends.
- Published latency benchmarks across models.

## Contributing

Pull requests are welcome. Tests run offline with no network and no real input. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup and the rules that keep this safe to run on people's machines.

```bash
make test                     # Python tests, then Swift tests (CI runs the same on macOS)
```

## License

MIT. See [LICENSE](LICENSE).

The optional pointer lane talks to [Dexter-1 0.8B](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B) by Steelman Labs, whose model and [server code](https://github.com/Steelman-Labs/dexter) are licensed under Apache 2.0. Neither is bundled; you run the server yourself.
