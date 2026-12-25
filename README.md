# Freefall

Say it or type it, and it happens on your PC. Freefall works the way OpenAI's Skydive does, but the model runs on your own graphics card, so nothing you do leaves the machine and the first action starts in about a tenth of a second.

Built for Gemma 4 E4B through `llama-server` on an RTX 4070 Ti (12 GB).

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

The task results predate the December 25 engine and interface changes and need a fresh run. The OSWorld-style set is our own and is not the official OSWorld benchmark.

## Commands

```powershell
uv run freefall                  # start the app
uv run pytest -q                 # tests
uv run freefall-osworld --quick  # six live tasks, uses your mouse and keyboard
python scripts/render_ui.py      # redraw docs/ui_previews without opening a window
```

See [HANDOFF_ASTRA.md](HANDOFF_ASTRA.md) for the technical map. Its interface section describes the older design.
