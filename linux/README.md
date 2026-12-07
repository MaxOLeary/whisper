Linux / Omarchy tray dictation. Python 3.12. It sits beside `windows/`.

Speech is whisper.cpp from ggml-org. The release tag is read from `windows/PIN.txt`, not hardcoded. The binary is built only on aarch64 Linux. On macOS, `--check` does not compile.

`whisper-cli` and `ggml-tiny.en.bin` go in `~/.config/whisper/linux/`. Settings are `~/.config/whisper/linux.json`. The Mac file `~/.config/whisper/config.json` is never opened.

On Omarchy, install the build tools, the mic library, and the paste tools. Do not install sherpa-onnx. Do not install ydotool (ReimuNotMoe, China). wtype is Josef Gajdusek in Prague.

```
sudo pacman -S --needed base-devel cmake portaudio wl-clipboard wtype python-pip
cd whisper
python3 -m venv linux/.venv
linux/.venv/bin/pip install -r linux/requirements.txt
linux/.venv/bin/python linux/app.py --check
linux/.venv/bin/python linux/app.py
```

`--check` has to print `CHECK OK`. The first one on Omarchy compiles whisper.cpp and downloads `ggml-tiny.en.bin`, so give it several minutes. On macOS the output says it did not compile, then `CLIPBOARD OK`, then `CHECK OK`. The check pastes into a text field inside the process. It does not send keys to the focused app.

Hyprland owns the key. The app does not grab the keyboard. Tap starts a take, tap again transcribes and pastes. Paste is `wl-copy`, then `wtype` sends Ctrl+V, then the old clipboard text comes back. Add this bind yourself after you boot Omarchy. This repo does not write your Hyprland config.

```
bind = ALT, space, exec, /path/to/whisper/linux/.venv/bin/python /path/to/whisper/linux/app.py toggle
```

The documented chord is tap Alt+Space, not hold. On this Air, Option is Super in Omarchy, and Super+Space already opens the launcher. Point the bind at another chord if that one is taken. The app does not change.

The tray menu shows Alt+Space and Quit. Meeting mode is not in this build: `--meeting` exits 2.
