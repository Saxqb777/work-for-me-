# Work For Me

Talk to your Mac and it does the work. Hold a key, say what you want, and Work For Me looks at your screen, circles the spot it is about to click, then clicks and types for you.

It asks before it sends, deletes, pays or types a password. Press Esc twice to stop it at any time.

## Get it

You need an Apple silicon Mac (M1 or later) on macOS 14 or later.

1. Open this repository's **Actions** tab, pick the latest **Mac app** run, and download **WorkForMe-macOS** under Artifacts. You need to be signed in to GitHub.
2. Unzip it, open `WorkForMe-macOS.dmg` and drag Work For Me to Applications.
3. Open it once. macOS says it cannot check the app, because it is not signed with an Apple Developer ID yet. Go to System Settings > Privacy & Security and click **Open Anyway**. Once is enough.
4. Setup asks for Screen Recording, Accessibility and Microphone, then for your model key. The key is saved in your Mac's Keychain.

From source, with the Command Line Tools (`xcode-select --install`) and Python 3.11 or later:

```bash
git clone https://github.com/saxqb777/work-for-me- && cd work-for-me-
```

```bash
make app
```

```bash
open app/build/WorkForMe.app
```

## Use it

- **Talk:** hold ⌃Space, say the job, let go.
- **Type:** open the command box from the menu bar and type the job.
- **Chain jobs:** "open Teams, download the report, open Claude, attach it and ask for a summary." It works through each step and stops for your OK before the send.
- **Stop:** Esc twice. Touching the mouse or keyboard in Drive mode pauses it.

## Models

Claude is the default. Any model works: Anthropic, OpenAI, Google Gemini, OpenRouter, or a model on your own machine (Ollama, LM Studio, any OpenAI-compatible server). Pick one in Settings > Models.

## What leaves your Mac

Screenshots and your request go to the model you pick, and nowhere else. Password fields are never read or sent. Timing logs stay on your Mac. Details: [MANUAL.md](MANUAL.md#what-leaves-your-computer).

## More

- [MANUAL.md](MANUAL.md): the full reference (command line, voice, Live mode, command grammar, safety).
- [PLAN.md](PLAN.md): what is built and what is next.
- [BENCHMARKS.md](BENCHMARKS.md): speed, measured offline.

## Credit

Work For Me started from [freefall](https://github.com/walidboulanouar/freefall) by the Freefall contributors, under the MIT license. Both copyrights are in [LICENSE](LICENSE).
