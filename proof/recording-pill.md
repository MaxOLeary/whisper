# Recording pill

Cites `proof/CHECKS.md` and `proof/right-option-space.md`.

## Goal

On Linux, Whisper draws its own recording pill while a take is running. The pill is on screen within 1 second of Right Option+Space. It is gone within 2 seconds after the paste. Nothing is on screen while Whisper is idle. Superwhisper stays stopped.

## Reference

- The pill the user had: Superwhisper's recording pill (`recordingIndicatorStyle` `pill` in `~/.config/superwhisper/preferences.json`). A small dark capsule above other windows, with light bars inside. Not the edge glow. Not the Mac notch pill in `Panel.swift`.
- Draw it in Whisper. Do not start Superwhisper. Do not run the `superwhisper` CLI. Do not copy Superwhisper's code, binary, or assets.
- Paste stays the path in `proof/CHECKS.md`: `wl-copy`, then `wtype` Ctrl+V, then the previous clipboard text. `~/.config/whisper/config.json` is never opened.
- The chord stays Right Option+Space, Hyprland `ALT + SPACE`, running `~/.local/bin/whisper toggle`.

## Out of scope

- Starting, enabling, or configuring Superwhisper. Its service stays disabled. Its history, preferences, and models stay untouched.
- The Mac app, the notch pill, settings buttons, expand, and the full waveform card.
- An always-on idle capsule. An edge glow around the screen.
- Changing the hold on Right Option, Left Option+D, or Super+Space.
- The whisper.cpp pin and the model file.

## Pass

1. Idle. With no take running, a full-screen screenshot has no Whisper pill. `hyprctl layers` and `hyprctl clients` show no `whisper-pill` and no `superwhisper-indicator`. `systemctl --user is-active superwhisper` prints `inactive`. `is-enabled` prints `disabled`. `pgrep` finds no `superwhisper`, `shortcut-bridge`, or `media-bridge.py`.
2. On screen. Press Right Option+Space (the bind is `ALT + SPACE` → `whisper toggle`; run that command). Within 1 second a screenshot shows the pill: a dark rounded capsule, bottom-center of the screen, width 80 to 280 px, height 16 to 48 px, corner radius at least one third of its height. Its center is within 15 percent of the screen's horizontal center. Its bottom edge is within 140 px of the screen bottom. The interior is dark (a pixel inside the capsule is under luminance 40). At least 3 separate light bars sit inside it. The layer or client namespace is `whisper-pill`, owned by the Whisper process.
3. Gone. Feed the microphone a speech wav of at least 2 seconds whose `whisper-cli` transcript is non-empty. Press Right Option+Space at the end. Within 45 seconds the scratch field equals that transcript, and within 2 seconds the clipboard is the text from before the take. Within 2 seconds after the paste, the pill is gone: no `whisper-pill` layer, and a screenshot of the same bottom-center region matches the idle shot.
4. Still Whisper. After the lines above, one Whisper tray is running. `ALT + SPACE` is still `whisper toggle`. `SUPER + SPACE` is still the Omarchy menu. `~/.config/whisper/config.json` is unchanged. Superwhisper is still inactive and disabled.

## Stress

1. Repeat. Paste one take, then start a second take of a different speech wav while the first transcription is still in flight if it has not finished. Within 1 second of the second start, the pill is on screen. Stop the second take. Within 30 seconds no take is running, the field is the second transcript, and within 2 seconds of that paste the pill is gone. Superwhisper stays inactive.
2. Empty. Set the field to `EMPTY-MARKER`. Press Right Option+Space, feed 0.5 seconds of digital silence, and press it again. The pill was on screen within 1 second of the first press. Within 2 seconds of the second press the pill is gone, the field is still `EMPTY-MARKER`, and the clipboard is unchanged.
3. Bounds. The pill is absent 0.2 seconds before the press. It is present 1.0 second after the press. It is still present 1.5 seconds into a take that has not been stopped. It is absent 2.0 seconds after the paste. Super+Space, with Whisper idle, does not create a pill within 1 second.
4. Interrupt. Start a take so the pill is up. Quit the tray. Within 1 second the pill is gone. Start the tray again. One tray is running, and while no take is running the pill stays gone. Superwhisper stays inactive.
5. Stale success. The field and the clipboard start as `stale transcript from yesterday`. After a new non-silent take, the field is the new transcript, the clipboard is `stale transcript from yesterday`, and the pill is gone within 2 seconds of the paste.
6. Known lie. `linux/app.py --check` may print `CHECK OK`. That line is not evidence for Pass 2 or Pass 3. `~/.config/whisper/config.json` is unchanged. During Pass 2 the layer is `whisper-pill`, never `superwhisper-indicator`, and no new file appears under `~/.local/share/superwhisper/recordings`. The Hyprland bind did not change.

## Evidence
