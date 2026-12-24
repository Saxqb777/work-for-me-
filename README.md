# Work For Me

Talk to your Mac and it does the work. Switch it on, say what you want, and Work For Me looks at your screen, circles the spot it is about to click, then clicks and types for you.

What you ask for, it does without asking again. It checks with you only before it pays, deletes, uses a password or sends something you did not ask for. Press Esc twice to stop it at any time.

## Get it

You need an Apple silicon Mac (M1 or later) on macOS 14 or later.

1. Open this repository's **Actions** tab, pick the latest **Mac app** run, and download **WorkForMe-macOS** under Artifacts. You need to be signed in to GitHub.
2. Unzip it, open `WorkForMe-macOS.dmg` and drag Work For Me to Applications.
3. Open it once. macOS says it cannot check the app, because it is not signed with an Apple Developer ID yet. Go to System Settings > Privacy & Security and click **Open Anyway**. Once is enough.
4. Setup asks for your model key, then for Screen Recording, Accessibility and Microphone. For Claude, make a key in the [Claude Console](https://console.anthropic.com/settings/keys). It is saved in your Mac's Keychain.
5. Download **Parakeet** on the Talk page (670 MB, free). It turns your voice into text on your Mac, so the open microphone is never sent anywhere. Without it you can only type.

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

- **On:** click the loop in the menu bar, or press ⌃Space once. The loop fills in, and it listens until you switch it off. Just talk, one thing after the other; there is nothing to hold and nothing to press again.
- **Off:** the same click or key, or say "go to sleep". The microphone closes and a running job stops. It is always off when you open the app, and it goes off when your Mac locks or sleeps.
- **See it:** it works in front of you, with your mouse and keyboard. While it is on, a small bar under the icon shows your words, then the step it is on. Click the bar for the whole receipt.
- **Take over:** move your mouse and it stops. Say "continue" to go on.
- **Simple jobs run at once,** without a model: "open Chrome", "search for flights to Rome", "100 plus 100", then "plus 50".
- **A tick means it happened.** If something did not open, or it needs an answer from you, it says so.
- **Not for me?** When it takes your words for talk that was not meant for it, the bar shows them. Say "do it" and it does them.
- **While a job runs:** say more and it goes to that job. Say "stop" to end the job and keep listening.
- **When it asks:** just say "yes" or "no".
- **Type instead:** press ⇧⌘Space and type the job.
- **Chain jobs:** "open Teams, download the report, open Claude, attach it and ask for a summary." It works through each step and sends it, because you said so.
- **Stop everything:** Esc twice, which also switches it off.
- **Keep your mouse to yourself:** pick In background in Settings > General. Then it works behind your windows, which fewer apps allow.
- **Is it quick on my Mac?** Right-click the loop > Check My Mac. It runs a few small real jobs and shows what works and how long each takes.
- **Set it up:** the Jobs window has a tab for scheduled jobs, people it should know, routines you teach it, app skills, your browser and your phone. Schedules and the phone remote are off until you turn them on.

While it is on, it cannot tell your voice from someone else's. Switch it off in meetings and calls.

### When it asks

| Step | Asks? |
|---|---|
| Open, click, type, search, save, make a list | Never |
| Send, reply, sign in, unsubscribe, close, join, run a command | Not if you asked for it. Otherwise once per job |
| Pay, delete, use a password | Once per job |

No answer within a minute means no.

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

Screenshots and your request go to the model you pick, and nowhere else. Your voice stays on your Mac: only the words of a job go out. (Live mode is the exception: it streams your voice to its model.) Password fields are never read or sent. Timing logs stay on your Mac. Details: [MANUAL.md](MANUAL.md#what-leaves-your-computer).

## More

- [MANUAL.md](MANUAL.md): the full reference (command line, voice, Live mode, command grammar, safety).
- [PLAN.md](PLAN.md): what is built and what is next.
- [BENCHMARKS.md](BENCHMARKS.md): speed, measured offline.

## Credit

Work For Me started from [freefall](https://github.com/walidboulanouar/freefall) by the Freefall contributors, under the MIT license. Both copyrights are in [LICENSE](LICENSE).
