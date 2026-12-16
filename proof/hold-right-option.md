# Hold Right Option

Cites `proof/CHECKS.md`.

## Goal

On Linux, Whisper shows its five-bar icon, rebuilds whisper.cpp from the pin, and dictates while Right Option is held. A hold of Right Option alone that reaches 300 ms starts a take. Releasing pastes that take into the focused field and puts the old clipboard back. The tray icon changes while the take is running and returns when the paste is done.

## Reference

- `icon/icon-1024.png` and `icon/icon.svg`: five white bars on a charcoal rounded square.
- Superwhisper hold-to-talk, as the user described it: hold to talk, release to paste into the focused app.
- `proof/CHECKS.md`: paste is `wl-copy`, then `wtype` Ctrl+V, then the previous clipboard text. `~/.config/whisper/config.json` is never opened. `--check` printing `CHECK OK` is not this feature. The chord this card binds is Right Option held alone, not Alt+Space.

## Out of scope

- Superwhisper settings, models, and the `dofile` patch in `~/.config/hypr/hyprland.lua` that strips Right Alt from Superwhisper's own push-to-talk list.
- Removing Left Option+D (`SUPER + D` toggles Whisper).
- The Mac app, and any write to `~/.config/whisper/config.json`.
- Changing the whisper.cpp pin or the model file.
- Copy-only mode.

## Pass

1. Launcher icon. `~/.local/share/applications/whisper.desktop` has `Icon=whisper`. `~/.local/share/icons/hicolor/256x256/apps/whisper.png` exists, is at least 128 pixels wide, and is the five-bar mark: a pixel on a bar is near white, and a pixel in the dark tile is near `#232326`. It is not a flat `#f0f0f0` square.
2. Tray icon, idle. One Whisper tray process is running the new code. Its tray icon is the five-bar mark. The menu row does not say `Alt+Space`. It says `Hold Right Option`.
3. Tray icon, recording. Within 1 second of a take starting, the tray icon is different from idle: the recording artwork adds a red disc (`#d32f2f`) at least 20 percent of the icon width. Within 2 seconds after the paste finishes, the tray icon matches idle again.
4. Rebuild. `~/.config/whisper/linux/whisper-cli` is a newly compiled aarch64 ELF, `binary-tag` is `v1.9.5`, and `accept_binary` is true. A 1-second silent wav transcribes to an empty string and does not raise.
5. Hold and paste. In a focused scratch text field, hold Right Option alone while the microphone receives the whole of `samples/jfk.wav` (about 11 seconds, or a generated copy of that file). A live take exists before 450 ms from the press. Release at the end of the wav. Within 45 seconds the field's text equals `whisper-cli`'s transcript of that same wav, and that transcript is non-empty. Two seconds after the paste, the clipboard is the text it held before the take.
6. Running. After the lines above, one tray process is still up, `hyprctl configerrors` prints nothing, and Alt+Space is still bound to `superwhisper record`.

## Stress

1. Repeat. Paste a take, then paste a second take of a different wav while the first transcription is still in flight if it has not finished. Within 30 seconds of the second release, no take is running. The field's text is the second wav's `whisper-cli` transcript, not the first.
2. Empty. Hold Right Option alone for 450 ms over 0.5 seconds of digital silence. Release. The field stays `EMPTY-MARKER`. The clipboard is unchanged. No earlier transcript appears.
3. Bounds. A lone Right Option hold of 200 ms does not create a live take and does not change the field. A lone Right Option hold of 450 ms has a live take before the release. The start threshold is 300 ms.
4. Interrupt. Press Right Option, tap Space at 50 ms, release Space by 120 ms, and keep Right Option down until 450 ms. No Whisper take starts. If Superwhisper starts, `superwhisper cancel` stops it. After that, a later 450 ms hold of Right Option alone still records. Quitting the tray and starting it again leaves one tray, and the icon is the idle mark while no take is running.
5. Stale success. Put `stale transcript from yesterday` in the field and on the clipboard. After a new non-silent take, the field is the new transcript and the clipboard is `stale transcript from yesterday` again.
6. Known lie. `linux/app.py --check` may print `CHECK OK`. That line is not evidence for Pass 5. `~/.config/whisper/config.json` mtime and sha256 are unchanged. Right Option+Space is not a Whisper take: during Interrupt, `take.pid` never belongs to a Whisper recorder. The Hyprland bind that changed is Right Option hold, and the card said to change it.

## Evidence
