# Whisper standing proof

Feature cards live in `proof/<slug>.md` and cite this file. Mac behavior that a Linux change must match is `SPEC.md`. Linux install and paste behavior is `linux/README.md`.

## What a pass looks like

- `linux/.venv/bin/python linux/app.py --check` prints `CHECK OK`. That check pastes into a text field inside the process. It does not send keys to the focused app. A paste feature still has to hit a real focused field, with `wl-copy`, then `wtype` Ctrl+V, then the previous clipboard text restored.
- A short take and a take of several sentences both finish. The wait after the stop tap does not grow with the length of the take. The bound for a stage is the matching "Verification" block in `SPEC.md`.
- Settings used on Linux are `~/.config/whisper/linux.json`. The Mac file `~/.config/whisper/config.json` is never opened and never rewritten.
- The engine is whisper.cpp at the tag in `windows/PIN.txt`, model `ggml-tiny.en.bin`. Do not install sherpa-onnx. Do not copy Superwhisper's code, models, or binary.

## Known lies

- **`--check` is not the feature.** `CHECK OK` does not mean the focused app received the text.
- **The documented chord is not free on this machine.** `linux/README.md` binds Alt+Space. Option is Super here, and Super+Space opens the Omarchy launcher. Superwhisper, if it is installed, also must not share that chord. A card names the chord it actually binds.
- **A transcript that looks clean can be the wrong take.** The text on screen is the take just recorded, not the previous one.

## Witness side effects

Do not edit `~/.config/whisper/config.json`. Do not change the Hyprland bind unless the card says so. Do not point a test paste at a window the user is typing in. Use a scratch text field.

Accuracy work uses `eval/`. A green `eval/` score is not a UI pass. A UI pass is not an accuracy pass. The card says which one it is.
