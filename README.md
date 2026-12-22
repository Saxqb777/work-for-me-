# Work For Me

Talk to your Mac and it does the work. Hold a key, say what you want, and Work For Me looks at your screen, circles the spot it is about to click, then clicks and types for you.

It asks before it sends, deletes, pays or types a password. Press Esc twice to stop it at any time.

## Get it

You need an Apple silicon Mac (M1 or later) on macOS 14 or later.

1. Open this repository's **Actions** tab, pick the latest **Mac app** run, and download **WorkForMe-macOS** under Artifacts. You need to be signed in to GitHub.
2. Unzip it, open `WorkForMe-macOS.dmg` and drag Work For Me to Applications.
3. Open it once. macOS says it cannot check the app, because it is not signed with an Apple Developer ID yet. Go to System Settings > Privacy & Security and click **Open Anyway**. Once is enough.
4. Setup asks for your model key, then for Screen Recording, Accessibility and Microphone. For Claude, make a key in the [Claude Console](https://console.anthropic.com/settings/keys). It is saved in your Mac's Keychain.
5. To talk to it, download **Parakeet** on the Talk page (670 MB, free). Claude can't listen to sound, so this turns your voice into text on your Mac. Without it you can still type.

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
- **Type:** press ⇧⌘Space and type the job.
- **Chain jobs:** "open Teams, download the report, open Claude, attach it and ask for a summary." It works through each step and stops for your OK before the send. No answer within a minute means no.
- **Stop:** Esc twice. While it uses your mouse, touching the mouse or keyboard pauses it.
- **Set it up:** the Jobs window has a tab for scheduled jobs, people it should know, routines you teach it, app skills, your browser and your phone. Schedules and the phone remote are off until you turn them on.

## Models

**Claude (Auto)** is the default. It picks the model by the job, before anything is sent:

| Job | Starts on |
|---|---|
| Small: one app, a step or two | Haiku |
| A chain: several apps, "then…", "and send it" | Sonnet |
| A step fails twice in a row | one model up, to Opus at most |

- Each receipt shows which model did the job and about what it cost.
- The Jobs window shows today's total. Past $5 in a day, a job stops before its next step and asks if it should go on. Change the amount, or lock one model, in Settings > Models.
- Costs are estimates from Claude's public prices. For a hard limit, also set a monthly spend limit in the Claude Console.

Any other model works too: OpenAI, Google Gemini, OpenRouter, or a model on your own machine (Ollama, LM Studio, any OpenAI-compatible server). Pick one in Settings > Models. Costs and the daily cap cover Claude only.

## What leaves your Mac

Screenshots and your request go to the model you pick, and nowhere else. Password fields are never read or sent. Timing logs stay on your Mac. Details: [MANUAL.md](MANUAL.md#what-leaves-your-computer).

## More

- [MANUAL.md](MANUAL.md): the full reference (command line, voice, Live mode, command grammar, safety).
- [PLAN.md](PLAN.md): what is built and what is next.
- [BENCHMARKS.md](BENCHMARKS.md): speed, measured offline.

## Credit

Work For Me started from [freefall](https://github.com/walidboulanouar/freefall) by the Freefall contributors, under the MIT license. Both copyrights are in [LICENSE](LICENSE).
