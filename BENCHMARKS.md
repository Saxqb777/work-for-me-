# Benchmarks

How long Work For Me takes from the moment you stop talking to what you see: feedback, the first action and the first written answer. Everything here runs offline with no model, no network and no real input, so anyone can rerun it.

```sh
make bench-speed                                   # the speed tables
.venv/bin/python scripts/bench_speed.py --planner codex-stub   # with the Codex planner
.venv/bin/python scripts/bench_speed.py --replay   # end of speech only
```

Each table below was recorded on the code of its step; rerunning a command measures the code you have. The raw runs (every run, every clock) are in [`benchmarks/`](benchmarks/), and this page is rendered from them by `scripts/bench_report.py`: every number here comes from those files.

Clocks, in ms from the end of speech (the last voiced audio of the recording):

- **endpoint**: the request was ended (the energy endpoint, hands-free).
- **feedback**: the first thing the overlay can show for this request: a status label, a target, ink, a confirmation or an answer.
- **pointer**: the first feedback that shows where an action will land.
- **action**: the first command that acts (click, type, press, scroll) was acknowledged by the client.
- **answer**: the first written answer.
- **done**: the task ended.
- **frames to model** per run: the screenshots handed to any model call (planner and decider); `-` for runs recorded before frames were counted.
- **planner calls** per run, and **success**: the simulated app ended in the expected state.

Scenarios: `search` (type into a field, press a button, by element), `answer` (read the screen and answer), `scroll` (an instant command), `find` (open the find bar), `click` (a pixel click that waits for the safety decision).

## Speed: end of speech to what you see

A spoken request goes through the brain's real wire, session, planner loop and safety gate, with stand-ins for speech to text, the model and the safety decider, and a simulated app as the client.

### Baseline

The code before the speed work.

`.venv/bin/python scripts/bench_speed.py`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-15. Raw: [`speed-baseline.json`](benchmarks/speed-baseline.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 521 / 526 | 829 / 876 | 2036 / 2274 | 2058 / 2295 | - | 3057 / 3288 | 1.0 | - | 30/30 |
| answer | 522 / 523 | 824 / 862 | - | - | 2112 / 2212 | 2558 / 2659 | 1.0 | - | 30/30 |
| scroll | 542 / 546 | 853 / 889 | 853 / 889 | 875 / 910 | - | 876 / 911 | 0.0 | - | 30/30 |
| find | 502 / 504 | 1222 / 1252 | - | - | - | 1248 / 1275 | 0.0 | - | 0/30 |
| click | 502 / 503 | 805 / 842 | 2435 / 2621 | 2460 / 2643 | - | 2988 / 3206 | 1.0 | - | 30/30 |

### Target shown while the safety check decides

A click's target is shown while the safety gate decides on it, instead of after.

`.venv/bin/python scripts/bench_speed.py`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-15. Raw: [`speed-step2-target-feedback.json`](benchmarks/speed-step2-target-feedback.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 522 / 524 | 828 / 868 | 2038 / 2233 | 2058 / 2255 | - | 3054 / 3243 | 1.0 | - | 30/30 |
| answer | 522 / 522 | 826 / 862 | - | - | 2114 / 2203 | 2560 / 2656 | 1.0 | - | 30/30 |
| scroll | 542 / 547 | 855 / 888 | 855 / 888 | 877 / 910 | - | 879 / 912 | 0.0 | - | 30/30 |
| find | 502 / 505 | 1224 / 1267 | - | - | - | 1250 / 1295 | 0.0 | - | 0/30 |
| click | 502 / 504 | 807 / 841 | 2030 / 2213 | 2467 / 2637 | - | 2985 / 3207 | 1.0 | - | 30/30 |

- `click` pointer p50: 2435 ms before, 2030 ms now.
- `click` action p50: 2460 ms before, 2467 ms now.

### Local shortcuts

Find bar, back, forward, reload, new tab and undo run as one key press, with no model call.

`.venv/bin/python scripts/bench_speed.py`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-15. Raw: [`speed-step5-local-shortcuts.json`](benchmarks/speed-step5-local-shortcuts.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 522 / 526 | 830 / 865 | 2042 / 2231 | 2064 / 2253 | - | 3057 / 3249 | 1.0 | - | 30/30 |
| answer | 522 / 523 | 823 / 860 | - | - | 2114 / 2201 | 2562 / 2893 | 1.0 | - | 30/30 |
| scroll | 542 / 545 | 853 / 891 | 853 / 891 | 875 / 912 | - | 876 / 913 | 0.0 | - | 30/30 |
| find | 502 / 504 | 817 / 849 | - | 838 / 871 | - | 841 / 872 | 0.0 | - | 30/30 |
| click | 502 / 502 | 804 / 841 | 2433 / 2614 | 2455 / 2636 | - | 2982 / 3205 | 1.0 | - | 30/30 |

- `find` success: 0/30 before, 30/30 now.
- `find` action p50: none before, 838 ms now.

### Browser shortcuts only in a browser

Find, back, forward, reload and new tab run locally only in a known browser. The simulated app is not a browser, so this request goes to the model again.

`.venv/bin/python scripts/bench_speed.py --scenario find`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-16. Raw: [`speed-browser-only-shortcuts.json`](benchmarks/speed-browser-only-shortcuts.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| find | 501 / 503 | 806 / 845 | - | 2075 / 2227 | - | 3979 / 4130 | 1.0 | - | 30/30 |

- `find` success: 30/30 before, 30/30 now.
- `find` action p50: 838 ms before, 2075 ms now.

## Speed with the Codex planner: first request after launch

The same requests with the Codex planner, on a stand-in for the Codex CLI (no model, no network). Every run starts a fresh app-server that waits the injected start time before it answers, like the first request after the app launches. The stand-in answers at once, so these runs carry no model time.

### Baseline

The app-server starts on the first request.

`.venv/bin/python scripts/bench_speed.py --planner codex-stub --codex-start-ms 1500`: 30 runs per scenario, seed 1; speech to text 300 ms, Codex stand-in, app-server start 1500 ms, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-15. Raw: [`speed-codex-baseline.json`](benchmarks/speed-codex-baseline.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 522 / 523 | 824 / 863 | 2432 / 2532 | 2453 / 2554 | - | 3290 / 3529 | 1.0 | - | 30/30 |
| answer | 522 / 523 | 824 / 860 | - | - | 2426 / 2461 | 2876 / 2907 | 1.0 | - | 30/30 |
| scroll | 542 / 543 | 852 / 889 | 852 / 889 | 874 / 912 | - | 876 / 915 | 0.0 | - | 30/30 |
| find | 502 / 503 | 1222 / 1252 | - | - | - | 1244 / 1274 | 0.0 | - | 0/30 |
| click | 502 / 504 | 804 / 841 | 2806 / 2854 | 2828 / 2877 | - | 3401 / 3443 | 1.0 | - | 30/30 |

### App-server started when the session opens

The app-server starts while you are still talking, so the first request does not wait for it.

`.venv/bin/python scripts/bench_speed.py --planner codex-stub --codex-start-ms 1500`: 30 runs per scenario, seed 1; speech to text 300 ms, Codex stand-in, app-server start 1500 ms, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-15. Raw: [`speed-codex-step3-warm-provider.json`](benchmarks/speed-codex-step3-warm-provider.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 522 / 522 | 826 / 865 | 896 / 1025 | 917 / 1047 | - | 1888 / 2018 | 1.0 | - | 30/30 |
| answer | 522 / 523 | 822 / 862 | - | - | 884 / 928 | 1330 / 1374 | 1.0 | - | 30/30 |
| scroll | 542 / 542 | 853 / 888 | 853 / 889 | 875 / 911 | - | 876 / 912 | 0.0 | - | 30/30 |
| find | 502 / 504 | 1220 / 1252 | - | - | - | 1244 / 1276 | 0.0 | - | 0/30 |
| click | 502 / 503 | 808 / 839 | 1275 / 1324 | 1296 / 1346 | - | 1874 / 1915 | 1.0 | - | 30/30 |

- `search` action p50: 2453 ms before, 917 ms now.
- `answer` answer p50: 2426 ms before, 884 ms now.
- `click` action p50: 2828 ms before, 1296 ms now.

## Frames to the model on a busy screen

While the planner writes, the brain checks whether a screen change made its plan stale, by asking the safety decider about the new frame. A video, a ticker or an animated ad changes the screen all the time. These runs add an animated banner to the simulated app; the quiet runs check that nothing else moved. Frames to model counts the screenshots handed to any model call per run.

### Busy screen, before

Every screen change during a turn sends its frame to the decider.

`.venv/bin/python scripts/bench_speed.py --busy-screen`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame; an animated banner changes every 250 ms. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-15. Raw: [`speed-step9-before-busy.json`](benchmarks/speed-step9-before-busy.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 522 / 532 | 832 / 865 | 2060 / 2232 | 2082 / 2254 | - | 3064 / 3265 | 1.0 | 6.8 | 30/30 |
| answer | 522 / 523 | 822 / 861 | - | - | 2113 / 2233 | 2560 / 2681 | 1.0 | 4.9 | 30/30 |
| scroll | 541 / 551 | 856 / 896 | 856 / 896 | 878 / 923 | - | 878 / 930 | 0.0 | 0.0 | 30/30 |
| find | 502 / 503 | 1220 / 1250 | - | - | - | 1244 / 1273 | 0.0 | 1.0 | 0/30 |
| click | 502 / 506 | 806 / 844 | 2438 / 2621 | 2460 / 2643 | - | 2983 / 3207 | 1.0 | 7.7 | 30/30 |

### Busy screen, after

A change inside an area that was already changing, with the element table unchanged, sends no frame. A change in a new area still sends its frame.

`.venv/bin/python scripts/bench_speed.py --busy-screen`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame; an animated banner changes every 250 ms. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-16. Raw: [`speed-step9-after-busy.json`](benchmarks/speed-step9-after-busy.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 522 / 525 | 832 / 866 | 2044 / 2257 | 2066 / 2282 | - | 3056 / 3270 | 1.0 | 5.4 | 30/30 |
| answer | 522 / 523 | 823 / 867 | - | - | 2114 / 2241 | 2563 / 2698 | 1.0 | 3.0 | 30/30 |
| scroll | 541 / 547 | 858 / 909 | 858 / 909 | 880 / 931 | - | 882 / 949 | 0.0 | 0.0 | 30/30 |
| find | 501 / 504 | 818 / 850 | - | 2086 / 2227 | - | 2564 / 2830 | 1.0 | 4.0 | 30/30 |
| click | 501 / 503 | 804 / 843 | 2029 / 2209 | 2452 / 2635 | - | 2981 / 3194 | 1.0 | 5.0 | 30/30 |

- `search` frames to model per run: 6.8 before, 5.4 now.
- `answer` frames to model per run: 4.9 before, 3.0 now.
- `click` frames to model per run: 7.7 before, 5.0 now.
- `search` done p50: 3064 ms before, 3056 ms now.

### Quiet screen, before

The busy-screen baseline without the banner.

`.venv/bin/python scripts/bench_speed.py`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-16. Raw: [`speed-step9-before.json`](benchmarks/speed-step9-before.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 521 / 525 | 832 / 868 | 2036 / 2230 | 2056 / 2274 | - | 3044 / 3258 | 1.0 | 4.0 | 30/30 |
| answer | 521 / 525 | 822 / 859 | - | - | 2107 / 2211 | 2556 / 2663 | 1.0 | 2.0 | 30/30 |
| scroll | 541 / 542 | 852 / 887 | 852 / 887 | 875 / 910 | - | 877 / 911 | 0.0 | 0.0 | 30/30 |
| find | 501 / 502 | 1220 / 1252 | - | - | - | 1244 / 1276 | 0.0 | 1.0 | 0/30 |
| click | 501 / 504 | 806 / 840 | 2429 / 2619 | 2450 / 2644 | - | 2984 / 3209 | 1.0 | 4.0 | 30/30 |

### Quiet screen, after

The busy-screen code after the change, without the banner.

`.venv/bin/python scripts/bench_speed.py`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-16. Raw: [`speed-step9-after.json`](benchmarks/speed-step9-after.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 522 / 523 | 827 / 865 | 2036 / 2232 | 2058 / 2254 | - | 3052 / 3234 | 1.0 | 4.0 | 30/30 |
| answer | 522 / 523 | 824 / 863 | - | - | 2120 / 2217 | 2567 / 2670 | 1.0 | 2.0 | 30/30 |
| scroll | 542 / 543 | 854 / 889 | 854 / 889 | 878 / 911 | - | 878 / 912 | 0.0 | 0.0 | 30/30 |
| find | 502 / 503 | 816 / 849 | - | 2088 / 2230 | - | 3998 / 4135 | 1.0 | 3.0 | 30/30 |
| click | 502 / 505 | 808 / 840 | 2031 / 2214 | 2454 / 2638 | - | 2978 / 3195 | 1.0 | 4.0 | 30/30 |

- `search` frames to model per run: 4.0 before, 4.0 now.
- `search` done p50: 3044 ms before, 3052 ms now.

## Work For Me speed pass

The same speed bench on the Work For Me code, one run per step of the speed pass. The planner, speech to text and decider are the same stand-ins as above, so a change that only makes real model calls faster (prompt caching, thinking off) shows no difference here.

### Baseline

Work For Me before the speed pass.

`.venv/bin/python scripts/bench_speed.py`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. x86_64, Linux 6.18.44-fc-v2641, Python 3.13.18, 2026-12-16. Raw: [`wfm-speed-baseline.json`](benchmarks/wfm-speed-baseline.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 521 / 522 | 824 / 865 | 2032 / 2229 | 2054 / 2250 | - | 3036 / 3232 | 1.0 | 4.0 | 30/30 |
| answer | 521 / 522 | 823 / 860 | - | - | 2104 / 2195 | 2550 / 2641 | 1.0 | 2.0 | 30/30 |
| scroll | 541 / 542 | 852 / 889 | 852 / 889 | 873 / 910 | - | 874 / 911 | 0.0 | 0.0 | 30/30 |
| find | 501 / 501 | 816 / 848 | - | 2084 / 2224 | - | 3988 / 4128 | 1.0 | 3.0 | 30/30 |
| click | 501 / 502 | 804 / 838 | 2024 / 2207 | 2447 / 2629 | - | 2979 / 3189 | 1.0 | 4.0 | 30/30 |

### Claude, cached prompt

Claude is the default planner; its system prompt is sent as a cached block and thinking is off where the model allows it. Real model calls only: the stand-ins here do not change.

`.venv/bin/python scripts/bench_speed.py`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. x86_64, Linux 6.18.44-fc-v2641, Python 3.13.18, 2026-12-16. Raw: [`wfm-speed-step1-claude-cache.json`](benchmarks/wfm-speed-step1-claude-cache.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 521 / 522 | 824 / 865 | 2033 / 2230 | 2054 / 2250 | - | 3038 / 3234 | 1.0 | 4.0 | 30/30 |
| answer | 521 / 522 | 824 / 861 | - | - | 2110 / 2195 | 2555 / 2640 | 1.0 | 2.0 | 30/30 |
| scroll | 541 / 542 | 853 / 888 | 853 / 888 | 873 / 909 | - | 875 / 910 | 0.0 | 0.0 | 30/30 |
| find | 501 / 502 | 818 / 847 | - | 2084 / 2224 | - | 3988 / 4128 | 1.0 | 3.0 | 30/30 |
| click | 501 / 502 | 804 / 839 | 2025 / 2207 | 2447 / 2631 | - | 2980 / 3189 | 1.0 | 4.0 | 30/30 |

- `search` action p50: 2054 ms before, 2054 ms now.
- `click` action p50: 2447 ms before, 2447 ms now.
- `answer` answer p50: 2104 ms before, 2110 ms now.

### Safe clicks skip the decider

A turn's first click on a plain button that only finds, shows or moves around (Search, Back, Settings), a tab or a disclosure triangle, in a known app that is not a browser, with a sure hit test, takes the gate's fast path. Send, delete, pay, credential and unknown names still ask.

`.venv/bin/python scripts/bench_speed.py`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. x86_64, Linux 6.18.44-fc-v2641, Python 3.13.18, 2026-12-16. Raw: [`wfm-speed-step4-safe-click.json`](benchmarks/wfm-speed-step4-safe-click.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 521 / 523 | 824 / 864 | 2032 / 2231 | 2052 / 2253 | - | 3034 / 3234 | 1.0 | 4.0 | 30/30 |
| answer | 521 / 522 | 822 / 860 | - | - | 2104 / 2194 | 2550 / 2640 | 1.0 | 2.0 | 30/30 |
| scroll | 541 / 542 | 852 / 889 | 852 / 889 | 872 / 909 | - | 874 / 910 | 0.0 | 0.0 | 30/30 |
| find | 501 / 502 | 817 / 849 | - | 2084 / 2228 | - | 3992 / 4134 | 1.0 | 3.0 | 30/30 |
| click | 501 / 502 | 803 / 841 | 2028 / 2212 | 2048 / 2233 | - | 2608 / 2793 | 1.0 | 3.0 | 30/30 |

- `click` action p50: 2447 ms before, 2048 ms now.
- `click` done p50: 2980 ms before, 2608 ms now.
- `click` frames to model per run: 4.0 before, 3.0 now.
- `search` action p50: 2054 ms before, 2052 ms now.

### Early transcription on

The same code with early transcription turned on for the stand-in speech-to-text (it is on by default only for speech-to-text on this computer) and planning early off: the baseline for the next step.

`.venv/bin/python scripts/bench_speed.py --stt-early on --plan-early off`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. x86_64, Linux 6.18.44-fc-v2641, Python 3.13.18, 2026-12-16. Raw: [`wfm-speed-step2-early-stt.json`](benchmarks/wfm-speed-step2-early-stt.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 521 / 522 | 584 / 622 | 1792 / 1989 | 1813 / 2009 | - | 2795 / 2990 | 1.0 | 4.0 | 30/30 |
| answer | 521 / 522 | 583 / 619 | - | - | 1866 / 1955 | 2310 / 2400 | 1.0 | 2.0 | 30/30 |
| scroll | 541 / 542 | 572 / 608 | 572 / 608 | 592 / 628 | - | 594 / 629 | 0.0 | 0.0 | 30/30 |
| find | 501 / 502 | 578 / 608 | - | 1851 / 2023 | - | 3756 / 3928 | 1.0 | 3.0 | 30/30 |
| click | 501 / 502 | 604 / 638 | 1881 / 2064 | 1902 / 2085 | - | 2460 / 2643 | 1.0 | 3.0 | 30/30 |

- `search` feedback p50: 824 ms before, 584 ms now.
- `click` action p50: 2048 ms before, 1902 ms now.

### Planning on the early transcript

When the early transcript is a whole request and the speaker is still quiet, planning starts before the recording ends; nothing reaches the client or the computer until it ends with the same words. The early run also starts after a shorter pause. Requests that put text somewhere (search) only get the shorter pause.

`.venv/bin/python scripts/bench_speed.py --stt-early on`: 30 runs per scenario, seed 1; speech to text 300 ms, model 1200 ms to first token, safety decision 400 ms, jitter ±15%; the simulated app acknowledges in 20 ms, sends a frame 150 ms after a change and its element table 100 ms after each frame. x86_64, Linux 6.18.44-fc-v2641, Python 3.13.18, 2026-12-16. Raw: [`wfm-speed-step2-plan-early.json`](benchmarks/wfm-speed-step2-plan-early.json).

| scenario | endpoint p50 / p95 | feedback p50 / p95 | pointer p50 / p95 | action p50 / p95 | answer p50 / p95 | done p50 / p95 | planner calls | frames to model | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| search | 521 / 522 | 524 / 526 | 1732 / 1916 | 1754 / 1938 | - | 2736 / 2921 | 1.0 | 4.0 | 30/30 |
| answer | 521 / 522 | 522 / 523 | - | - | 1748 / 1887 | 2192 / 2332 | 1.0 | 2.0 | 30/30 |
| scroll | 541 / 543 | 544 / 546 | 544 / 546 | 564 / 567 | - | 566 / 569 | 0.0 | 0.0 | 30/30 |
| find | 501 / 503 | 502 / 504 | - | 1724 / 1864 | - | 3628 / 3768 | 1.0 | 3.0 | 30/30 |
| click | 501 / 503 | 502 / 519 | 1706 / 1888 | 1726 / 1909 | - | 2284 / 2468 | 1.0 | 3.0 | 30/30 |

- `click` action p50: 1902 ms before, 1726 ms now.
- `find` action p50: 1851 ms before, 1724 ms now.
- `answer` answer p50: 1866 ms before, 1748 ms now.
- `search` action p50: 1813 ms before, 1754 ms now.
- `click` success: 30/30 before, 30/30 now.

## End of speech

Only the energy endpoint (the hands-free path), no brain: every fixture recording plus two harder cases, fed in the app's chunk size with seeded room noise and a tail of silence. `pause` has a pause inside the request, `trailing` has words after a pause at the end, `scroll+fan` is followed by steady fan noise and `scroll+cough` by a cough. Cut off early counts runs that ended before the speech did; no end counts runs still listening when the tail ran out.

### Baseline

The energy endpoint before the noise escape.

`.venv/bin/python scripts/bench_speed.py --replay`: 30 runs per audio, seed 1. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-15. Raw: [`endpoint-baseline.json`](benchmarks/endpoint-baseline.json).

| audio | endpoint p50 / p95 | cut off early | no end within 3 s |
|---|---:|---:|---:|
| answer | 520 / 520 | 0/30 | 0/30 |
| click | 540 / 540 | 0/30 | 0/30 |
| find | 540 / 540 | 0/30 | 0/30 |
| pause | 520 / 520 | 0/30 | 0/30 |
| scroll | 540 / 540 | 0/30 | 0/30 |
| search | 520 / 520 | 0/30 | 0/30 |
| trailing | 540 / 540 | 0/30 | 0/30 |
| scroll+cough | 1780 / 1780 | 0/30 | 0/30 |
| scroll+fan | - | 0/30 | 30/30 |

### Noise escape

A steady sound well below the speech, held for a while, now ends the request.

`.venv/bin/python scripts/bench_speed.py --replay`: 30 runs per audio, seed 1. Apple M1 Pro, Darwin 25.6.0, Python 3.11.11, 2026-12-15. Raw: [`endpoint-step4-endpointing.json`](benchmarks/endpoint-step4-endpointing.json).

| audio | endpoint p50 / p95 | cut off early | no end within 3 s |
|---|---:|---:|---:|
| answer | 520 / 520 | 0/30 | 0/30 |
| click | 540 / 540 | 0/30 | 0/30 |
| find | 540 / 540 | 0/30 | 0/30 |
| pause | 520 / 520 | 0/30 | 0/30 |
| scroll | 540 / 540 | 0/30 | 0/30 |
| search | 520 / 520 | 0/30 | 0/30 |
| trailing | 540 / 540 | 0/30 | 0/30 |
| scroll+cough | 1780 / 1780 | 0/30 | 0/30 |
| scroll+fan | 820 / 820 | 0/30 | 0/30 |

- `scroll+fan` endpoint p50: none before, 820 ms now.
- `scroll+fan` no end: 30/30 before, 0/30 now.
- `trailing` cut off early: 0/30 before, 0/30 now.

### Work For Me baseline

The energy endpoint on the Work For Me code, now also showing when the transcript is ready (the end plus the speech-to-text time, with early transcription off).

`.venv/bin/python scripts/bench_speed.py --replay`: 30 runs per audio, seed 1. x86_64, Linux 6.18.44-fc-v2641, Python 3.13.18, 2026-12-16. Raw: [`wfm-endpoint-baseline.json`](benchmarks/wfm-endpoint-baseline.json).

| audio | endpoint p50 / p95 | transcript ready p50 | cut off early | no end within 3 s |
|---|---:|---:|---:|---:|
| answer | 520 / 520 | 820 | 0/30 | 0/30 |
| click | 540 / 540 | 840 | 0/30 | 0/30 |
| find | 540 / 540 | 840 | 0/30 | 0/30 |
| pause | 520 / 520 | 820 | 0/30 | 0/30 |
| scroll | 540 / 540 | 840 | 0/30 | 0/30 |
| search | 520 / 520 | 820 | 0/30 | 0/30 |
| trailing | 540 / 540 | 840 | 0/30 | 0/30 |
| scroll+cough | 1780 / 1780 | 2080 | 0/30 | 0/30 |
| scroll+fan | 820 / 820 | 1120 | 0/30 | 0/30 |

### Smart end of speech

The early transcription starts after a short pause and, once its transcript is a whole request and the speaker is still quiet, ends the utterance and is the answer. Open-ended requests (a trailing comma or conjunction, adjusting, putting text somewhere) wait out the hangover. The recordings' prefix transcripts stand in for speech-to-text, answering the bench's speech-to-text time after each early run starts.

`.venv/bin/python scripts/bench_speed.py --replay --endpoint smart`: 30 runs per audio, seed 1. x86_64, Linux 6.18.44-fc-v2641, Python 3.13.18, 2026-12-16. Raw: [`wfm-endpoint-smart.json`](benchmarks/wfm-endpoint-smart.json).

| audio | endpoint p50 / p95 | transcript ready p50 | cut off early | no end within 3 s |
|---|---:|---:|---:|---:|
| answer | 480 / 480 | 480 | 0/30 | 0/30 |
| click | 500 / 500 | 500 | 0/30 | 0/30 |
| find | 500 / 500 | 500 | 0/30 | 0/30 |
| pause | 520 / 520 | 520 | 0/30 | 0/30 |
| scroll | 540 / 540 | 540 | 0/30 | 0/30 |
| search | 520 / 520 | 520 | 0/30 | 0/30 |
| trailing | 540 / 540 | 540 | 0/30 | 0/30 |
| scroll+cough | 1780 / 1780 | 1780 | 0/30 | 0/30 |
| scroll+fan | 820 / 820 | 1120 | 0/30 | 0/30 |

- `click` endpoint p50: 540 ms before, 500 ms now.
- `click` transcript ready p50: 840 ms before, 500 ms now.
- `answer` transcript ready p50: 820 ms before, 480 ms now.
- `pause` cut off early: 0/30 before, 0/30 now.
- `trailing` cut off early: 0/30 before, 0/30 now.

### Smart end, instant transcript

The same with speech-to-text that answers at once (a streaming recognizer): the hardest case for cutting a request off.

`.venv/bin/python scripts/bench_speed.py --replay --endpoint smart --stt-ms 0`: 30 runs per audio, seed 1. x86_64, Linux 6.18.44-fc-v2641, Python 3.13.18, 2026-12-16. Raw: [`wfm-endpoint-smart-instant-stt.json`](benchmarks/wfm-endpoint-smart-instant-stt.json).

| audio | endpoint p50 / p95 | transcript ready p50 | cut off early | no end within 3 s |
|---|---:|---:|---:|---:|
| answer | 280 / 280 | 280 | 0/30 | 0/30 |
| click | 300 / 300 | 300 | 0/30 | 0/30 |
| find | 300 / 300 | 300 | 0/30 | 0/30 |
| pause | 520 / 520 | 520 | 0/30 | 0/30 |
| scroll | 540 / 540 | 540 | 0/30 | 0/30 |
| search | 520 / 520 | 520 | 0/30 | 0/30 |
| trailing | 540 / 540 | 540 | 0/30 | 0/30 |
| scroll+cough | 1780 / 1780 | 1780 | 0/30 | 0/30 |
| scroll+fan | 820 / 820 | 820 | 0/30 | 0/30 |

- `click` endpoint p50: 540 ms before, 300 ms now.
- `find` endpoint p50: 540 ms before, 300 ms now.
- `pause` cut off early: 0/30 before, 0/30 now.
- `trailing` cut off early: 0/30 before, 0/30 now.
