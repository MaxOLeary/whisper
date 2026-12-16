# Linux visualizer

Cites `proof/CHECKS.md` and `proof/right-option-space.md`.

## Goal

The Linux tray draws the Mac visualizer from `Panel.swift`. A 132×48 box sits top-center. Idle is a faint glass capsule and it stays up. Hover opens the black action bar. A take shows the recording pill, the mini pill, or the busy pill. Expand during a take shows the 428×120 glass card. The old bottom capsule is gone.

## Reference

- `Panel.swift` in this repo. Sizes, colors, morph, and clicks come from that file. The earlier sizes in `SPEC.md` are not the reference.
- `screenshot.png` is the glass card: rounded glass, white vertical bars, footer "Whisper", "Stop", "Close", "esc".
- `mockups/notch-pill.html` is the state diagram. Where it disagrees with `Panel.swift`, `Panel.swift` wins.
- The running app is `~/.local/bin/whisper`, which executes this repo's `linux/app.py`. Paste stays `proof/CHECKS.md`: `wl-copy`, then `wtype` Ctrl+V, then the previous clipboard text. `~/.config/whisper/config.json` is never opened.
- The chord stays Right Option+Space, Hyprland `ALT + SPACE`, `whisper toggle`. Holding Right Option alone still records.

## Out of scope

- A settings window. The gear is drawn. Hovering it shows the hint "Settings". Clicking it does not open a window and does not start a take.
- Meeting mode. The Linux app has no meeting mode.
- A global Escape bind. The overlay does not take the keyboard. An Escape bind would eat Escape in every app. The word "esc" on the card is a drawn label.
- Hyprland binds, the hold on Right Option, Left Option+D, and Super+Space.
- The whisper.cpp pin, the model file, and the tray icon artwork.
- Superwhisper. Its service stays disabled. Do not run its CLI.
- Rewriting `linux/app.py` from git HEAD. Hold-to-talk and the tray exist only in the working tree. Keep them.

## Pass

Sizes are logical pixels. 1 Mac point is 1 logical pixel. Settled sizes are within 2 px. The layer namespace is `whisper-pill`.

1. Idle. Start this app's tray. Within 2 seconds `hyprctl layers` shows one `whisper-pill` surface, 132×48, top edge within 2 px of the output top, center within 8 px of the output center. A screenshot shows a capsule 44×6 with its top 3 px below the screen top. The capsule center is not opaque black: it differs from rgb(10,10,10) by more than 15 on one channel, and it is within 50 per channel of a wallpaper pixel 40 px to its left. Nothing 112×20 sits at the bottom. `~/.config/whisper/linux.json` still has the `language` and `threads` keys it had before. `config.json` sha256 is unchanged.

2. Hover and gear. Move the pointer onto the idle capsule. At 0.6 seconds the drawn capsule is 116×38, top inset 5 px, fill within 8 per channel of rgb(10,10,10), with three icons. Leave the pointer 80 px below it. At 0.7 seconds the drawn capsule is 44×6 again. A click 30 px below that capsule does not open the black bar. Hover the gear for 0.9 seconds: a hint contains "Settings". Click the gear. Within 0.5 seconds no new Hyprland client exists, the action bar is still up, and no take is running.

3. Record. Click the center icon. Within 1 second the capsule is 116×38 and the disc center is coral over black: R > 70, R > G + 30, and R > B + 30. Feed the mic a speech wav of at least 2 seconds. Two screenshots of the bar region 200 ms apart are not the same image. At least 8 separate light vertical bars are visible. The focused app does not change.

4. Mini. During that take, click the ticker, outside the disc. Within 0.5 seconds the capsule is 54×22. Click it again. Within 0.5 seconds it is 116×38. Click the ticker once more, then stop the take with Right Option+Space. Quit the tray and start it again. Start a take. Within 1 second the capsule is 54×22. `linux.json` has `pillMini` true and still has `language` and `threads`.

5. Card. During a 116×38 take, click Expand. Within 0.6 seconds the surface is 428×120. The screenshot shows the words Whisper, Stop, Close, and esc, and at least 20 light vertical bars. Drag the card 100 px and release. The surface origin moves by 80 to 140 px. Click the chevron. Within 0.6 seconds the surface is 132×48 and the capsule is 116×38.

6. Still Whisper. From the idle capsule, click Expand. Within 0.6 seconds the black bar and the glass card are both gone. Press Right Option+Space. Within 1 second the surface is 428×120. Click the chevron. Within 0.6 seconds the idle capsule is back. One tray is running. `ALT + SPACE` is `whisper toggle`. `SUPER + SPACE` is the Omarchy menu. `config.json` sha256 is unchanged. Superwhisper is inactive and disabled.

## Stress

1. Repeat. Paste one take, then start a second take of a different speech wav while the first transcription is still in flight if it has not finished. Within 1 second of the second start the capsule is 116×38 or 54×22. Stop the second take. Within 30 seconds no take is running, the scratch field is the second transcript, and within 2 seconds of that paste the idle capsule is back. Superwhisper stays inactive.

2. Empty. Set the scratch field to `EMPTY-MARKER`. Press Right Option+Space, feed 0.5 seconds of digital silence, and press it again. The capsule was 116×38 or 54×22 within 1 second of the first press. Within 2 seconds of the second press the idle capsule is back, the field is still `EMPTY-MARKER`, and the clipboard is unchanged.

3. Bounds. While idle, the bottom 140 px of the screen has no Whisper capsule. A click inside the idle pad (the 44×6 capsule plus 12 px on x and 10 px on y) opens the 116×38 bar. A click 20 px outside that pad does not. A surface of 112×20 does not appear at any point in this card.

4. Interrupt. Start a take so the pill is up. Quit the tray. Within 1 second `hyprctl layers` has no `whisper-pill`. Start the tray again. One tray is running, and the idle capsule is back. Superwhisper stays inactive.

5. Stale success. The field and the clipboard start as `stale transcript from yesterday`. After a new non-silent take, the field is the new transcript, the clipboard is `stale transcript from yesterday`, and the idle capsule is back within 2 seconds of the paste. Two bar screenshots 200 ms apart during that take are not the same image.

6. Known lie. `linux/app.py --check` may print `CHECK OK`. That line is not evidence for any screenshot above. `config.json` is unchanged. During Pass 3 the layer is `whisper-pill`, never `superwhisper-indicator`, and no new file appears under `~/.local/share/superwhisper/recordings`. The Hyprland bind did not change. The gear click in Pass 2 did not open a window.

Meeting mode: N/A. The Linux app has no meeting mode.

Global Escape: N/A. The overlay does not take the keyboard, and this card does not add an Escape bind, because that bind would eat Escape in every app.

## Evidence

Pass 1. FAIL. One `whisper-pill` 132×48 at x=574 y=0 appeared 0.248 s after tray 194558 (`/tmp/whisper-proof/visualizer/pass1-layers.json`). Drawn capsule in `/tmp/whisper-proof/visualizer/pass1-idle-region.png` is x=618..661 (44 px) on y=5..7, top rim at y=3, bottom rim at y=8. Center (640,6) is (23,18,13). A wallpaper pixel 40 px left, (600,6), is (22,13,6); per-channel gaps are 1, 5, and 7. The largest gap from rgb(10,10,10) is 13, on red. No 112×20 surface in `/tmp/whisper-proof/visualizer/pass1-all-layers.json` (`bad112 []`); bottom shot `/tmp/whisper-proof/visualizer/pass1-bottom.png`. `linux.json` after the restart still had language `en` and threads `4`, with `panelCompact` true. `~/.config/whisper/config.json` was absent.

Pass 2. PASS. After a 0.6 s hover at (640,6), `/tmp/whisper-proof/visualizer/pass2-hover-open.png` shows the black bar: y=24 runs x=583..697 (115 px), column x=670 runs y=5..42 (38 px, top inset 5), fill at (620,20) is (10,10,10), and the gear, waveform, and expand icons are visible. Pointer at (640,86); the capture finished at 0.799 s and `/tmp/whisper-proof/visualizer/pass2-hover-closed.png` is the 44×6 glass capsule again (x=618..661, top y=3). Click (640,39): `/tmp/whisper-proof/visualizer/pass2-click-below.png` has no black bar and center (23,18,13). Gear hover 0.9 s: OCR in `/tmp/whisper-proof/visualizer/pass2-gear-hint.txt` contains `Settings`; the layer grew to 160×77 at x=546. Gear click: new Hyprland clients `set()`, recorder pids `[]`, action bar still up (`/tmp/whisper-proof/visualizer/pass2-gear-click.png`, `/tmp/whisper-proof/visualizer/pass2-clients-after.json`).

Pass 3. PASS. Center click, then `/tmp/whisper-proof/visualizer/pass3-disc.png`: bar y=24 is x=582..697 (116 px), height at x=640 is y=5..42, disc center (601,24) is (205,79,64). Sampling finished at 1.133 s (`/tmp/whisper-proof/visualizer/pass3-summary.json`). `paplay --device=whisper_proof_sink /tmp/whisper-proof/speech-a-play.wav` (pid 195491). `/tmp/whisper-proof/visualizer/pass3-bars-a.png` and `pass3-bars-b.png` differ by 119 pixels; 19 light vertical bars. Focus stayed `whisper-proof-field` address `0xaaab49abea90`. Layer namespace `whisper-pill` only (`/tmp/whisper-proof/visualizer/pass3-layers.json`). Recorder 195449.

Pass 4. PASS. Ticker click (680,24): `/tmp/whisper-proof/visualizer/pass4-mini.png` is y=16 x=613..666 (54 px) and x=640 y=5..26 (22 px); logged 0.728 s after the click (0.5 s wait, then grim). Center click: `/tmp/whisper-proof/visualizer/pass4-grow.png` is y=24 x=582..697 (116 px), height 38, logged 0.718 s. Ticker again: `/tmp/whisper-proof/visualizer/pass4-mini-again.png` is 54×22. `whisper toggle` stopped the take and `linux.json` became `pillMini` true with language `en` and threads `4`. Killed tray 194558 only, started tray 195738. `whisper toggle`: `/tmp/whisper-proof/visualizer/pass4-restart-take.png` is 54×22, logged 1.263 s (0.9 s wait, then grim). `config.json` absent. One tray.

Pass 5. FAIL. The take was 116 px wide with coral disc (205,79,64) in `/tmp/whisper-proof/visualizer/pass5-grown.png`. Click (680,24). At 0.631 s the only whisper layer was still `whisper-pill` 132×48 at x=574 y=0. Log line: `no 428 card in 0.6s`. `/tmp/whisper-proof/visualizer/pass5-after-expand.png` is the mini pill. No 428×120 shot, no Whisper/Stop/Close/esc card, no 20-bar count, no 100 px drag, no chevron. Recorder 197081 was still running.

Pass 6. FAIL. Idle glass returned 0.31 s after stopping the take, center (23,18,13). Expand from that bar: whisper layers were gone at 0.068 s (`/tmp/whisper-proof/visualizer/pass6-top-after-expand.png` has no black bar and no card). `whisper toggle`: `whisper-pill` 428×120 at x=426 y=590 in 0.176 s, recorder 198042. `/tmp/whisper-proof/visualizer/pass6-card.png` shows Whisper, Stop, Close, and esc. Chevron click (833,609): surface was 132×48 at 0.051 s, and `/tmp/whisper-proof/visualizer/pass6-after-chevron.png` center (640,6) is wallpaper (20,13,7), with no drawn capsule. One tray at that moment, pid 195738. ALT+SPACE remained Whisper `HL.Dispatcher(exec_cmd)`. SUPER+SPACE remained Omarchy menu `HL.Dispatcher(global)`. `bindings.lua` sha256 `3db105e5e5f3a50e2d4148ee0cd2b20e1d1f30dcc287ff96a339231c3fc641cb` matched the before snapshot. `config.json` absent. Superwhisper `is-active` exit 3 (inactive) at 23:04:47 and 23:06:52; `is-enabled` exit 1 (disabled).

Stress 1. FAIL. Focus stayed `whisper-proof-field`. Speech-a was toggled off and transcription had already finished (`in_flight=False`, takes `[]`) before the second take. Field at that point: `STRESS1-BEFOREThe railway station opens itself.` Second take: black capsule at 0.242 s on `whisper-pill` 132×48 (`/tmp/whisper-proof/visualizer/stress1-second.png`). After speech-b and toggle off, 30 s later takes were `[]` and the field was `STRESS1-BEFOREThe railway station opens itself.Purple elephant seldom juggle poor`. `paste_dt` was None and `idle_after_paste` was None. Superwhisper inactive, exit 3.

Stress 2. PASS. Field set to `EMPTY-MARKER`. `wl-paste` saved 1385697 bytes (`/tmp/whisper-proof/visualizer/stress2-clip-before.bin`). Toggle on: black capsule at 0.226 s (`/tmp/whisper-proof/visualizer/stress2-on.png`, y=6 (10,10,9)). Played `/tmp/whisper-proof/silence.wav` for 0.5 s. Toggle off: idle glass at 0.49 s, y=6 (23,18,13). Field stayed `EMPTY-MARKER`. `stress2-clip-after.bin` is the same 1385697 bytes (`clip_same=True`).

Stress 3. PASS. While idle, the only whisper layer was `whisper-pill` 132×48 at x=574 y=0, above the bottom 140 px (`/tmp/whisper-proof/visualizer/stress3-bottom.png`, `/tmp/whisper-proof/visualizer/s3c-idle.png`). `bad_112` was `[]` on every layer dump in this card. Click (610,10), inside the pad: `/tmp/whisper-proof/visualizer/s3c-inside.png` black bbox is 232×76 PNG pixels, which is a 116×38 bar from y=5, y=6 (10,10,10), span x=583..697, recorder pids `[]`. Move to (200,400): closed at 0.50 s, `/tmp/whisper-proof/visualizer/s3c-away.png` has no black capsule. Click (694,10), 21 px outside the pad's right edge at x=673: `/tmp/whisper-proof/visualizer/s3c-out.png` stayed idle glass (23,18,13), span empty, recorder pids `[]`. A separate click on the capsule center (640,4) from idle started recorder 203386 and drew the mini pill (span width 46, `/tmp/whisper-proof/visualizer/clean-click.png`). Click (620,4) left the idle capsule closed.

Stress 4. FAIL. `whisper toggle` started recorder 205196 (`app.py --record --take 1797307793724297372`) at 0.120 s. At that instant `/tmp/whisper-proof/visualizer/s4c-on.png` was still idle glass on `whisper-pill` 132×48. Killed tray 202503: no `whisper-pill` at 0.007 s, trays `[]`, recorder 205196 still alive. Restarted tray 205252. One tray. The drawn capsule was the black mini, y=6 (10,10,10), span x=617..662 (46 px); `/tmp/whisper-proof/visualizer/s4c-back.png` black bbox is 108×44 PNG pixels (54×22) from y=5. A cleanup `whisper toggle` left recorder 205196 running; `/tmp/whisper-proof/visualizer/s4c-cleaned.png` is the same mini. Superwhisper stayed inactive.

Stress 5. FAIL. Field and clipboard started as `stale transcript from yesterday`. During the take, `/tmp/whisper-proof/visualizer/stress5-bars-a.png` and `stress5-bars-b.png` differ by 26 pixels; layer `whisper-pill` 132×48. Focus stayed the scratch field. After toggle off the field was `stale transcript from yesterdayThe railway station opens at 7 in the morning.` Clipboard was the railway sentence at +0.06 s and +0.22 s, then `stale transcript from yesterday` at +0.36 s. Idle glass was back at +0.53 s.

Stress 6. PASS. `linux/app.py --check` exited 0 and printed `CLIPBOARD OK: alpha bravo` then `CHECK OK` (`/tmp/whisper-proof/visualizer/stress6-check.txt`). That text is the check output. `config.json` was absent. Pass 3's layer was `whisper-pill` and no `superwhisper-indicator` (`/tmp/whisper-proof/visualizer/pass3-layers.json`). Recordings dir stayed 121 names; new files `[]` against `/tmp/whisper-proof/visualizer/recordings-before.txt`. Bind sha256 of `~/.config/hypr/bindings.lua` was still `3db105e5e5f3a50e2d4148ee0cd2b20e1d1f30dcc287ff96a339231c3fc641cb`. The Pass 2 gear click opened no window.

Meeting mode: N/A. The Linux app has no meeting mode.

Global Escape: N/A. The overlay does not take the keyboard, and this card does not add an Escape bind, because that bind would eat Escape in every app.
