# Freefall

Say it or type it, and it happens on your PC. Freefall works the way OpenAI's Skydive does, but the model runs on your own graphics card, so your screen stays on the machine and the first action starts in about a tenth of a second.

## Installing it

You need Windows 10 or 11, a graphics card with 8 GB or more, and about 9 GB of free space. It is tuned on NVIDIA. AMD and Intel cards use a different engine, which is still being tested on real hardware. A smaller card, or graphics built into the processor, is slower and needs 16 GB of memory in the PC. Nothing else has to be installed first.

1. Unzip `Freefall-0.1.0.zip` and open **Install Freefall**. It needs no administrator rights. Windows may warn that the file is from an unknown publisher, because Freefall isn't signed yet: choose More info, then Run anyway.
2. Freefall opens and shows what it needs to download, usually 6.1 GB. Press Download. You can pause it, or close it and carry on later.
3. When it says it is ready, hold `Ctrl+Space` and say what you want. That's all.

If LM Studio already has Gemma 4 E4B, Freefall uses that copy and downloads only what is missing. Its own files live in `%USERPROFILE%\.freefall`. To remove it, use Installed apps in Windows Settings.

To make the zip: `uv run python scripts/package.py`. It leaves out research and test files, and stops if a file holds a personal email address or folder path. To run from this folder instead, open `Freefall.lnk`.

Built for Gemma 4 E4B through `llama-server`, and tuned on an RTX 4070 Ti (12 GB).

## Using it

| You want to | Do this |
| :--- | :--- |
| Open or hide the bar | `Alt+Space` |
| Talk | Hold `Ctrl+Space`, or click the mic to keep listening |
| Change a task while it runs | Type or say it. You don't need to stop first |
| Take over for a second | Move the mouse. Freefall waits, then carries on when it is still |
| Take over for longer | Click or type. Freefall waits until you press Continue or say "continue" |
| Stop | `Esc` twice, or the stop button |
| Be shown, not helped | Ask "where do I…" or "how do I…". It marks the control and clicks nothing |
| Clear its drawings | Say "clear the drawings", or use the X on each one |

Settings open from the taskbar icon or the mark at the left of the bar: action speed, voice, your standing instructions and the model.

Freefall asks before paying, sending, deleting, typing a password or running a command. When a task ends it looks at the screen again, and says so if nothing there confirms the result.

## Talking to it

Ask a question and the answer appears in the bar. Freefall does not click, type or open anything to answer one. It remembers the last few messages, so "why?", "shorter" and "add that one" work.

While it is working you can ask "are you there?" for a status, say "wait" or "stop", or correct it. When it asks for approval, only a plain yes approves. "What will you send?" gets an answer, and "no, make it 5pm" changes the task.

For live facts such as weather, news and opening hours it looks them up on the web and names the source. Only the search words are sent. Turn this off in Settings, under Web.

An online helper is optional and off. If you fill in `planner.cloud_base_url`, `cloud_api_key` and `cloud_model` in `config.yaml` with any OpenAI-compatible service, long tasks are planned there, and up to 1,400 characters of screen text are sent to it when Freefall gets stuck.

## How it stays fast

- It reads the app's own controls instead of a screenshot whenever the app exposes them.
- Each action runs the moment the model finishes writing it, not when the whole reply is done.
- Short, exact requests skip the model. So does "where is…" when the control is already on screen.
- The overlay repaints only what changed, and nothing repaints while it is idle.

## Measured

On the RTX 4070 Ti, one machine, small samples. Latest run listed, not the best one.

| Check | Result |
| :--- | :--- |
| First action from the model, text-only screen (21 replies, Dec 25) | 106 to 109 ms median |
| Local OSWorld-style tasks | 20 of 20 |
| Real app tasks | 8 of 8 |
| Held-out tasks | 4 of 5 |
| Vague requests | 6 of 10 (earlier runs 7, 7 and 8) |
| YouTube chain | 2 of 3 |
| Browser arena, one run each | Freefall 23.3 s, Skydive 25.7 s |

On December 25, after the engine and interface changes, the first six OSWorld-style tasks passed 6 of 6 twice in a row on the real desktop. The other results predate those changes and need a fresh run. The OSWorld-style set is our own and is not the official OSWorld benchmark.

## Commands

```powershell
uv run freefall                  # start the app
uv run pytest -q                 # tests
uv run freefall-osworld --quick  # six live tasks, uses your mouse and keyboard
python scripts/conversation_check.py  # 183 real-life messages, real model, pretend desktop
python scripts/render_ui.py      # redraw docs/ui_previews without opening a window
```

See [HANDOFF_ASTRA.md](HANDOFF_ASTRA.md) for the technical map. Its interface section describes the older design.
