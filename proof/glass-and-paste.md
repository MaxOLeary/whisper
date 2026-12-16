# Glass card and terminal paste

Cites `/home/josepholeary/Projects/whisper/proof/CHECKS.md` and `proof/linux-visualizer.md` in this worktree.

The live tray is `~/.local/bin/whisper`, which runs `/home/josepholeary/Projects/whisper-hold-right-option/linux/app.py` with the venv `/home/josepholeary/Projects/whisper/linux/.venv`. `linux/overlay.py` is untracked. Commit `764884a` does not contain it. A fresh worktree must copy `linux/app.py` and `linux/overlay.py` from that directory before editing. Do not commit.

## Goal

The recording card matches the Mac card in `screenshot.png`, with the four changes below. Control+V pastes in a terminal.

1. The footer icon is the filled Mac microphone from `screenshot.png`, not the thin stroked mic.
2. The card is 10% smaller: 385×108 logical pixels.
3. The card glass is about 80% opaque, with light static grain. The idle notch pill stays faint.
4. Words on this UI are Libron. Body is Libron Regular. Keycaps are Libron Bold.
5. A normal voice fills about 70% of the wave. The meter is the Mac one in `Capture.swift`: RMS, then `(dB + 50) / 40` from −50 dB to −10 dB, then the existing curve `(level * 1.35) ^ 0.9`.
6. When a terminal is focused, Control+V pastes the clipboard the same way two-finger click does. Other apps still receive Control+V. On this keyboard Command sends Control, so one bind covers both.

## Reference

- `Panel.swift` for layout, and `screenshot.png` for the filled mic. The mic crop at 2× is about 21×28 device pixels (10.5×14 pt): a filled capsule, a thick cradle under it, a short stem, and a thick base.
- `Capture.swift` lines that map RMS to a level: `20 * log10(rms)`, then `clamp((dB + 50) / 40, 0, 1)`. −30 dBFS RMS is level 0.5. After the curve that is about 70% of the wave height.
- Font files: `fonts/Libron-Regular.ttf` and `fonts/Libron-Bold.ttf`. The family name on this machine is `Libron`.
- Paste: `paste_clipboard_in_terminal` in `~/.config/hypr/bindings.lua` already calls `o.universal_paste()` for a window tagged `terminal`. Two-finger click is `mouse:273` on that function. `o.universal_paste` sends Control+Shift+V to a terminal and Control+V to anything else (`/usr/share/omarchy/default/hypr/bindings/clipboard.lua`). Read that file. Do not edit `/usr/share/omarchy/`.
- `omarchy menu keybindings --print` has no Control+V bind. Super+V stays Universal paste. Super+Control+V stays the clipboard manager.

## Out of scope

- The notch pill sizes. Idle stays 44×6 inside the 132×48 box. Recording, mini, and action pills stay the sizes in `linux-visualizer.md`.
- Idle glass. It stays faint. Grain and the 80% fill are the recording card only.
- A settings window. The gear still does not open one.
- The dictation chord, the Right Option hold, Left Option+D, and Super+Space.
- Transcription, the model, and whisper.cpp.
- `~/.config/whisper/config.json`. Never open it.
- Superwhisper. Do not start it. Do not install sherpa-onnx.
- Vim, nvim, and other programs inside a terminal. Control+V pastes there too, because the user asked for any terminal.

## Pass

Sizes are logical pixels. Settled sizes are within 2 px. The layer namespace stays `whisper-pill`.

1. Card size. Start this worktree's tray. Press the dictation chord so the card is showing. Within 1 second `hyprctl layers` shows one `whisper-pill` surface of 385×108. A screenshot of that surface shows the word Whisper, the words Stop and Close, the keycap esc, and a filled microphone to the left of Whisper. The surface is not 428×120.

2. Filled mic. Paint one card frame at scale 1 with the footer showing. The microphone's bounding box is 9 to 12 px wide and 12 to 16 px tall. A pixel 4 px below the top of that box, on its horizontal center, is filled: its alpha is at least 80% of the strongest pixel in the box. The bottom 3 px of the box contain a run of filled pixels at least 6 px wide. The box has at least 80 filled pixels.

3. Glass. Paint the card over pure green `(0, 255, 0)`. In a 40×16 patch of the plate that does not touch the rim, the bars, the text, or the icon, the mean red is 10 to 38 and the mean green is 55 to 85. The standard deviation of red in that patch is 1.5 to 8. Paint the same model again. The two buffers are byte-identical. Paint the idle capsule over the same green. The mean green of the capsule center is above 180.

4. Font. The painted words Whisper, Stop, and Close use Libron Regular at 13 px. The painted keycap esc uses Libron Bold at 12 px. The width of Whisper at 13 px is within 1 px of a layout that loads `fonts/Libron-Regular.ttf`, and it differs by more than 2 px from the same string in the font Sans at 13 px and weight 400.

5. Wave. Drive the meter with an RMS of 0.03162 (−30 dBFS) until the eased level has settled. The tallest card bar is 65% to 75% of the wave-area height. That bar stays inside the wave area and does not enter the footer. The same settled level on the recording-pill ticker makes the tallest bar 11 to 15 px tall. An RMS of 0 paints every card bar at the silence dot, within 0.5 px of 1.6 px. An RMS of 1 paints the tallest card bar at the full wave-area height, within 2 px, and no bar pixel is outside the card.

6. Terminal paste. Save the clipboard. Open a scratch terminal tagged `terminal`, not a window the user is typing in. Put `GLASS-PASTE-ONE` on the clipboard. Focus that terminal and send Control+V. Within 1 second the terminal shows `GLASS-PASTE-ONE`. Put `GLASS-PASTE-TWO` on the clipboard and send Control+V again. Within 1 second the terminal shows `GLASS-PASTE-TWO`. Restore the clipboard.

7. Other apps still paste. Focus a scratch text field that is not a terminal. Put `GLASS-FIELD-ONE` on the clipboard and send Control+V. Within 1 second the field contains `GLASS-FIELD-ONE`. The terminal from Pass 6 does not gain `GLASS-FIELD-ONE`.

8. Live tray. After the lines above, one Whisper tray is running, it is this worktree's `linux/app.py`, and `~/.local/bin/whisper` execs that file with the same venv. `~/.config/whisper/linux.json` still has the `language` and `threads` keys it had before. `config.json` is unchanged. Superwhisper is inactive and disabled. `hyprctl configerrors` reports no new error. `ALT + SPACE` is still `whisper toggle`. `SUPER + SPACE` is still the Omarchy menu.

## Stress

1. Repeat. Paste `GLASS-PASTE-ONE`, then paste `GLASS-PASTE-TWO` while the first is still on screen. Both strings are in the terminal. Paint the card twice at the same settled level. The buffers match. Change the RMS to 0.01 and paint again. The tallest bar is shorter than the −30 dBFS bar.

2. Empty. Clear the clipboard and send Control+V to the scratch terminal. The terminal does not gain `GLASS-PASTE-ONE` or `GLASS-PASTE-TWO`. Set the meter RMS to 0 and paint. Every card bar is the silence dot.

3. Bounds. An RMS of 0.03162 is inside the 65% to 75% band. An RMS of 0.003162 (−50 dBFS) paints the silence dot, within 0.5 px of 1.6 px. A published level of 1.5 is clamped to 1 and the tallest bar is the wave-area height, within 2 px, not taller. A click 20 px outside the idle pad does not open the card.

4. Interrupt. Quit the tray while a take is up. Within 1 second `hyprctl layers` has no `whisper-pill`. Start the tray again. One tray is running and the idle capsule is back. The scratch terminal does not receive a paste from that restart.

5. Stale success. After the −30 dBFS frame, drive RMS 0 for 30 frames. The tallest bar is the silence dot. The field from Pass 7 still reads `GLASS-FIELD-ONE` and does not change to a terminal marker.

6. Known lie. `linux/app.py --check` may print `CHECK OK`. That line is not evidence for any pixel or paste above. `config.json` is unchanged. No new file appears under `~/.local/share/superwhisper/recordings`. The two-finger click bind `mouse:273` is still present. Super+V is still Universal paste.

Meeting mode: N/A. This Linux app has no meeting mode.

Global Escape: N/A. The overlay does not take the keyboard, and this card does not add an Escape bind.

## Evidence
