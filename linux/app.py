#!/usr/bin/env python3
"""Linux tray dictation. whisper.cpp on aarch64 Linux.

Paste uses wl-copy and wtype. macOS does not compile, download, record, or send keys.
The Mac app's config.json is never opened.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import os
import platform
import re
import shutil
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
PIN_FILE = REPO / "windows" / "PIN.txt"

CONFIG_DIR = Path.home() / ".config" / "whisper"
SETTINGS_PATH = CONFIG_DIR / "linux.json"
RUNTIME_DIR = CONFIG_DIR / "linux"
MAC_CONFIG_PATH = CONFIG_DIR / "config.json"
BINARY_PATH = RUNTIME_DIR / "whisper-cli"
BINARY_TAG = RUNTIME_DIR / "binary-tag"
TAKE_PID = RUNTIME_DIR / "take.pid"
TAKE_STOP = RUNTIME_DIR / "take.stop"
TAKE_WAV = RUNTIME_DIR / "take.wav"
CHECK_WORDS = "alpha bravo"
MAX_TAKE_SECONDS = 120

ORG = "ggml-org"
REPO_NAME = "whisper.cpp"
HF_ID = "ggerganov/whisper.cpp"
MODEL_FILE = "ggml-tiny.en.bin"
SAMPLE_RATE = 16000

ELF_MAGIC = b"\x7fELF"
# On-disk 4-byte magics. CFFAEDFE is Mach-O 64-bit little-endian.
MACHO_MAGICS = (
    bytes.fromhex("FEEDFACF"),
    bytes.fromhex("CFFAEDFE"),
    bytes.fromhex("FEEDFACE"),
    bytes.fromhex("CEFAEDFE"),
    bytes.fromhex("CAFEBABE"),
)
EM_AARCH64 = 183
EM_X86_64 = 62
PIN_RE = re.compile(r"v\d+\.\d+\.\d+")
SHA_RE = re.compile(r"[0-9a-f]{40}")

_checked_commit: str | None = None


def linux_aarch64() -> bool:
    return sys.platform == "linux" and platform.machine().lower() in ("aarch64", "arm64")


def read_pin() -> str:
    text = PIN_FILE.read_text(encoding="utf-8").strip()
    tag = text.splitlines()[0].strip() if text else ""
    if not PIN_RE.fullmatch(tag):
        raise SystemExit(f"bad pin in {PIN_FILE}: {tag!r}")
    return tag


def refuse_mac_config(path: Path) -> None:
    if path.name == "config.json" and path.parent == CONFIG_DIR:
        raise SystemExit("refusing to touch ~/.config/whisper/config.json")


def host_ok(host: str | None) -> bool:
    """Same hosts as the Windows app. The model file 302s to us.aws.cdn.hf.co."""
    host = (host or "").lower().rstrip(".")
    if host in ("github.com", "huggingface.co"):
        return True
    return (
        host.endswith(".github.com")
        or host.endswith(".githubusercontent.com")
        or host.endswith(".huggingface.co")
        or host.endswith(".hf.co")
    )


def assert_outside_repo(path: Path) -> None:
    resolved = path.resolve()
    repo = REPO.resolve()
    config = CONFIG_DIR.resolve()
    if repo == resolved or repo in resolved.parents:
        raise SystemExit(f"{resolved} is inside the git repo")
    if config != resolved and config not in resolved.parents:
        raise SystemExit(f"{resolved} is not under {config}")


def _assert_scratch(path: Path) -> None:
    resolved = path.resolve()
    repo = REPO.resolve()
    config = CONFIG_DIR.resolve()
    if resolved == repo or repo in resolved.parents:
        raise SystemExit(f"{resolved} is inside the git repo")
    if resolved == config or config in resolved.parents:
        raise SystemExit(f"{resolved} is under {config}")


def _require_url(url: str) -> None:
    import urllib.parse

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not host_ok(parsed.hostname):
        raise SystemExit(f"refusing url {url}")


def _urlopen(req, timeout: int):
    import urllib.parse
    import urllib.request

    class _GuardRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            parsed = urllib.parse.urlparse(newurl)
            if parsed.scheme != "https" or not host_ok(parsed.hostname):
                raise SystemExit(f"refusing redirect to {newurl}")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(_GuardRedirect)
    return opener.open(req, timeout=timeout)


def fetch_json(url: str):
    if not linux_aarch64():
        raise SystemExit("refusing to fetch on this platform")
    _require_url(url)
    import urllib.request

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "whisper-linux", "Accept": "application/vnd.github+json"},
    )
    with _urlopen(req, 60) as resp:
        return json.load(resp)


def confirm_release(tag: str) -> str:
    """Confirm ggml-org/whisper.cpp owns this tag. Returns the commit sha. No tarball yet."""
    global _checked_commit
    if not linux_aarch64():
        raise SystemExit("refusing to query GitHub on this platform")
    if not PIN_RE.fullmatch(tag):
        raise SystemExit(f"refusing tag {tag!r}")
    if _checked_commit:
        return _checked_commit
    repo = fetch_json(f"https://api.github.com/repos/{ORG}/{REPO_NAME}")
    full = repo.get("full_name")
    owner = (repo.get("owner") or {}).get("login")
    if full != f"{ORG}/{REPO_NAME}" or owner != ORG:
        raise SystemExit(f"refusing download: GitHub repo is {full!r} owner {owner!r}")
    rel = fetch_json(f"https://api.github.com/repos/{ORG}/{REPO_NAME}/releases/tags/{tag}")
    if rel.get("tag_name") != tag:
        raise SystemExit(f"refusing download: release tag is {rel.get('tag_name')!r}")
    sha = rel.get("target_commitish") or ""
    if not SHA_RE.fullmatch(sha):
        raise SystemExit(f"refusing download: {tag} did not resolve to a commit ({sha!r})")
    _checked_commit = sha
    return sha


def confirm_model_repo() -> None:
    if not linux_aarch64():
        raise SystemExit("refusing to query Hugging Face on this platform")
    meta = fetch_json(f"https://huggingface.co/api/models/{HF_ID}")
    if meta.get("id") != HF_ID:
        raise SystemExit(f"refusing model download: Hugging Face id is {meta.get('id')!r}")


def download(url: str, dest: Path, label: str, progress) -> None:
    if not linux_aarch64():
        raise SystemExit("refusing to download on this platform")
    _require_url(url)
    assert_outside_repo(dest)
    import urllib.request

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "whisper-linux"})
    last = -1
    with _urlopen(req, 120) as resp, tmp.open("wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
            got += len(chunk)
            mark = (got * 10 // total) if total else got // (1 << 20)
            if mark != last:
                last = mark
                progress(label, got, total)
    tmp.replace(dest)


def _safe_extract_tar(tar_path: Path, dest: Path) -> Path:
    if not linux_aarch64():
        raise SystemExit("refusing to extract on this platform")
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path) as tf:
        root = None
        for member in tf.getmembers():
            target = (dest / member.name).resolve()
            if dest.resolve() not in target.parents and target != dest.resolve():
                raise SystemExit(f"unsafe path in tarball: {member.name}")
            if root is None and member.isdir():
                root = dest / member.name.split("/")[0]
        tf.extractall(dest, filter="data")
    if root is None or not root.is_dir():
        raise SystemExit("tarball had no root directory")
    return root


def _header(path: Path) -> bytes:
    try:
        with path.open("rb") as handle:
            return handle.read(20)
    except OSError:
        return b""


def elf_aarch64(path: Path) -> bool:
    """True only for an ELF whose e_machine is EM_AARCH64. Never executes the file."""
    header = _header(path)
    if len(header) < 20:
        return False
    magic = header[:4]
    if magic in MACHO_MAGICS or magic != ELF_MAGIC:
        return False
    machine = int.from_bytes(header[18:20], "little")
    if machine == EM_X86_64:
        return False
    return machine == EM_AARCH64


def reject_binary(path: Path) -> bool:
    """True when the bytes must never be executed.

    Mach-O is rejected. ELF is rejected unless e_machine at offset 18 is 183.
    """
    return not elf_aarch64(path)


def accept_binary(path: Path) -> bool:
    """True only for the runtime whisper-cli, and only when it is aarch64 ELF.

    A Darwin binary, a symlink, and an x86_64 ELF all fail. Nothing is executed.
    """
    if path.is_symlink():
        return False
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return False
    expected = CONFIG_DIR.resolve() / "linux" / "whisper-cli"
    if resolved != expected:
        return False
    return elf_aarch64(path)


def _find_cli(root: Path) -> Path | None:
    """Find whisper-cli under the build tree. Does not search PATH."""
    pool = []
    for path in root.rglob("whisper-cli"):
        if path.is_symlink() or not path.is_file() or path.name != "whisper-cli":
            continue
        pool.append(path)
    if not pool:
        return None
    good = [path for path in pool if elf_aarch64(path)]
    pool = good or pool

    def rank(path: Path) -> tuple:
        parts = [part.lower() for part in path.parts]
        if "release" in parts:
            config = 0
        elif "debug" in parts:
            config = 2
        else:
            config = 1
        return (config, len(path.parts))

    pool.sort(key=rank)
    return pool[0]


def _publish_cli(found: Path, tag: str) -> Path:
    if not linux_aarch64():
        raise SystemExit("refusing to publish on this platform")
    if not elf_aarch64(found):
        raise SystemExit("refusing to copy a binary that is not an aarch64 ELF")
    assert_outside_repo(BINARY_PATH)
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    if BINARY_PATH.is_symlink() or BINARY_PATH.exists():
        BINARY_PATH.unlink()
    shutil.copy2(found, BINARY_PATH)
    BINARY_PATH.chmod(0o755)
    if not accept_binary(BINARY_PATH):
        BINARY_PATH.unlink(missing_ok=True)
        raise SystemExit("published whisper-cli failed accept_binary")
    BINARY_TAG.write_text(tag + "\n", encoding="utf-8")
    assert_outside_repo(BINARY_PATH)
    return BINARY_PATH


def _build_from_tag(tag: str, progress) -> Path:
    if not linux_aarch64():
        raise SystemExit("refusing to compile whisper.cpp on this platform")
    if not PIN_RE.fullmatch(tag):
        raise SystemExit(f"refusing tag {tag!r}")
    confirm_release(tag)
    url = f"https://github.com/{ORG}/{REPO_NAME}/archive/refs/tags/{tag}.tar.gz"
    tarball = RUNTIME_DIR / f"whisper.cpp-{tag}.tar.gz"
    src_root = RUNTIME_DIR / "src"
    download(url, tarball, f"{tag}.tar.gz", progress)
    if src_root.exists():
        shutil.rmtree(src_root)
    src = _safe_extract_tar(tarball, src_root)
    build = src / "build"
    import subprocess

    configure = [
        "cmake", "-S", str(src), "-B", str(build),
        "-DCMAKE_BUILD_TYPE=Release",
        "-DWHISPER_BUILD_TESTS=OFF",
        "-DWHISPER_BUILD_SERVER=OFF",
        "-DWHISPER_SDL2=OFF",
        "-DGGML_METAL=OFF",
        "-DGGML_BLAS=OFF",
        "-DBUILD_SHARED_LIBS=OFF",
    ]
    log = RUNTIME_DIR / "build.log"
    jobs = str(os.cpu_count() or 4)
    build_cmd = ["cmake", "--build", str(build), "--target", "whisper-cli", "-j", jobs]
    with log.open("w", encoding="utf-8") as fh:
        subprocess.run(configure, check=True, stdout=fh, stderr=subprocess.STDOUT)
        subprocess.run(build_cmd, check=True, stdout=fh, stderr=subprocess.STDOUT)
    found = _find_cli(build)
    if found is None:
        raise SystemExit(f"whisper-cli was not produced; see {log}")
    if not elf_aarch64(found):
        raise SystemExit(f"built whisper-cli failed the ELF aarch64 gate; see {log}")
    dest = _publish_cli(found, tag)
    shutil.rmtree(src_root, ignore_errors=True)
    tarball.unlink(missing_ok=True)
    log.unlink(missing_ok=True)
    return dest


def ensure_binary(tag: str, progress) -> Path:
    if not linux_aarch64():
        raise SystemExit("refusing to build whisper.cpp on this platform")
    if not PIN_RE.fullmatch(tag):
        raise SystemExit(f"refusing tag {tag!r}")
    if (
        not BINARY_PATH.is_symlink()
        and BINARY_PATH.is_file()
        and BINARY_TAG.is_file()
        and BINARY_TAG.read_text(encoding="utf-8").strip() == tag
        and accept_binary(BINARY_PATH)
    ):
        assert_outside_repo(BINARY_PATH)
        return BINARY_PATH
    dest = _build_from_tag(tag, progress)
    if not accept_binary(dest):
        raise SystemExit("whisper-cli failed accept_binary after publish")
    assert_outside_repo(dest)
    return dest


def model_path() -> Path:
    return RUNTIME_DIR / MODEL_FILE


def ensure_model(progress) -> Path:
    if not linux_aarch64():
        raise SystemExit("refusing to download the model on this platform")
    path = model_path()
    if path.is_symlink():
        path.unlink()
    elif path.is_file() and path.stat().st_size > 1_000_000:
        assert_outside_repo(path)
        return path
    confirm_model_repo()
    url = f"https://huggingface.co/{HF_ID}/resolve/main/{MODEL_FILE}"
    if not url.startswith(f"https://huggingface.co/{HF_ID}/"):
        raise SystemExit(f"refusing model url {url}")
    print(f"downloading {path.name}", flush=True)
    download(url, path, path.name, progress)
    assert_outside_repo(path)
    return path


def write_silence_wav(path: Path, seconds: float = 1.0) -> None:
    if not linux_aarch64():
        raise SystemExit("refusing to write a check wav on this platform")
    import wave

    frames = int(SAMPLE_RATE * seconds)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(b"\x00\x00" * frames)


def transcribe(binary: Path, model: Path, wav: Path, threads: int, language: str) -> str:
    if not linux_aarch64():
        raise SystemExit("refusing to transcribe on this platform")
    if not accept_binary(binary):
        raise RuntimeError("refusing to execute a binary that failed accept_binary")
    assert_outside_repo(binary)
    assert_outside_repo(model)
    import subprocess

    out_base = wav.with_suffix("")
    txt = Path(str(out_base) + ".txt")
    txt.unlink(missing_ok=True)
    cmd = [
        str(binary),
        "-m", str(model),
        "-f", str(wav),
        "-l", language,
        "-t", str(int(threads)),
        "-nt",
        "-np",
        "-ng",
        "-otxt",
        "-of", str(out_base),
    ]
    if not accept_binary(binary):
        raise RuntimeError("refusing to execute a binary that failed accept_binary")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(detail or f"whisper-cli exit {proc.returncode}")
    if txt.is_file():
        text = txt.read_text(encoding="utf-8", errors="replace")
        txt.unlink(missing_ok=True)
    else:
        text = proc.stdout
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return " ".join(lines).strip()


def _progress(label: str, got: int, total: int) -> None:
    if total:
        print(f"{label} {got * 100 // total}%", flush=True)
    else:
        print(f"{label} {got}", flush=True)


class Take:
    """Idle or recording. toggle() flips between them and does nothing else."""

    def __init__(self) -> None:
        self.state = "idle"

    def toggle(self) -> str:
        self.state = "recording" if self.state == "idle" else "idle"
        return self.state


class MemoryClipboard:
    """In-process clipboard. The check never touches the Mac pasteboard."""

    def __init__(self, items: list[tuple[str, bytes]] | None = None) -> None:
        self.items = list(items or [])

    def snapshot(self) -> list[tuple[str, bytes]]:
        return list(self.items)

    def set_text(self, text: str) -> None:
        self.items = [("text/plain", text.encode("utf-8"))]

    def text(self) -> str:
        for fmt, data in self.items:
            if fmt == "text/plain":
                return data.decode("utf-8", errors="replace")
        return ""

    def restore(self, items: list[tuple[str, bytes]]) -> None:
        self.items = list(items)


class Field:
    """In-process text field. Ctrl+V is insert(), not a key sent to the focused app."""

    def __init__(self) -> None:
        self.text = ""

    def insert(self, text: str) -> None:
        self.text += text


def send_ctrl_v() -> None:
    if os.environ.get("WHISPER_CHECK") == "1":
        raise RuntimeError("check tried to paste into the focused app")
    if not linux_aarch64():
        raise RuntimeError("wtype is the Omarchy paste path")
    import subprocess

    subprocess.run(["wtype", "-M", "ctrl", "-k", "v", "-m", "ctrl"], check=True)


def paste_text(text: str, field: Field | None, clipboard: MemoryClipboard | None) -> None:
    """Paste into the check's field, or into the focused Omarchy window."""
    if field is not None:
        if clipboard is None:
            raise RuntimeError("in-process paste needs a clipboard")
        saved = clipboard.snapshot()
        clipboard.set_text(text)
        field.insert(clipboard.text())
        clipboard.restore(saved)
        return
    if os.environ.get("WHISPER_CHECK") == "1":
        raise RuntimeError("check tried to paste into the focused app")
    paste_wayland(text)


def snapshot_wayland() -> bytes | None:
    import subprocess

    proc = subprocess.run(["wl-paste", "--no-newline"], capture_output=True)
    if proc.returncode != 0:
        return None
    return proc.stdout


def restore_wayland(data: bytes | None) -> None:
    import subprocess

    if data is None:
        subprocess.run(["wl-copy", "--clear"], check=False)
        return
    subprocess.run(["wl-copy", "-t", "text/plain"], input=data, check=True)


def paste_wayland(text: str) -> None:
    """wl-copy, wtype Ctrl+V, then put the old clipboard text back after 350ms."""
    if os.environ.get("WHISPER_CHECK") == "1":
        raise RuntimeError("check tried to paste into the focused app")
    if not linux_aarch64():
        raise RuntimeError("wl-copy is the Omarchy paste path")
    import subprocess
    import time

    saved = snapshot_wayland()
    subprocess.run(["wl-copy", "-t", "text/plain"], input=text.encode("utf-8"), check=True)
    try:
        send_ctrl_v()
        time.sleep(0.35)
    finally:
        restore_wayland(saved)


def load_settings() -> dict:
    refuse_mac_config(SETTINGS_PATH)
    out = {"language": "en", "threads": 4}
    if not SETTINGS_PATH.exists():
        return out
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return out
    if isinstance(data, dict):
        if data.get("language"):
            out["language"] = str(data["language"])
        if data.get("threads"):
            out["threads"] = int(data["threads"])
    return out


def _to_16k_int16(audio, sample_rate: int):
    import numpy as np

    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    if sample_rate != SAMPLE_RATE and x.size:
        n = int(round(x.size * SAMPLE_RATE / sample_rate))
        src_x = np.linspace(0, 1, num=x.size, endpoint=False)
        dst_x = np.linspace(0, 1, num=max(n, 1), endpoint=False)
        x = np.interp(dst_x, src_x, x).astype(np.float32)
    y = np.clip(x, -1, 1)
    return (y * 32767.0).astype(np.int16)


def write_wav(path: Path, samples, sample_rate: int) -> None:
    if not linux_aarch64():
        raise SystemExit("refusing to write a wav on this platform")
    import wave

    data = samples.tobytes() if hasattr(samples, "tobytes") else bytes(samples)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(data)


def record_until_stop():
    """Record until take.stop appears, or until MAX_TAKE_SECONDS."""
    if not linux_aarch64():
        raise SystemExit("refusing to open the mic on this platform")
    import time

    import numpy as np
    import sounddevice as sd

    chunks: list = []

    def callback(indata, frames, time_info, status) -> None:
        chunks.append(np.array(indata, dtype=np.float32, copy=True))

    stream = None
    started = False
    rate = SAMPLE_RATE
    try:
        try:
            stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback)
            stream.start()
            started = True
        except sd.PortAudioError:
            if stream is not None:
                stream.close()
                stream = None
            info = sd.query_devices(sd.default.device[0], "input")
            rate = int(info["default_samplerate"])
            stream = sd.InputStream(samplerate=rate, channels=1, dtype="float32", callback=callback)
            stream.start()
            started = True
        deadline = time.monotonic() + MAX_TAKE_SECONDS
        while not TAKE_STOP.exists():
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
    finally:
        if stream is not None:
            if started:
                stream.stop()
            stream.close()
    if not chunks:
        return _to_16k_int16(np.zeros(0, dtype=np.float32), rate)
    return _to_16k_int16(np.concatenate(chunks, axis=0), rate)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def take_running() -> int | None:
    if not TAKE_PID.is_file():
        return None
    try:
        pid = int(TAKE_PID.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    if pid <= 0 or not _pid_alive(pid):
        return None
    return pid


def cmd_toggle() -> int:
    """Start a take, or stop the running take. Hyprland calls this. No key grab."""
    if os.environ.get("WHISPER_CHECK") == "1":
        print("check tried to start a take", file=sys.stderr)
        return 1
    if not linux_aarch64():
        print("toggle runs on Omarchy", file=sys.stderr)
        return 1
    import subprocess

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    if take_running() is not None:
        TAKE_STOP.write_text("stop\n", encoding="utf-8")
        return 0
    TAKE_STOP.unlink(missing_ok=True)
    log = (RUNTIME_DIR / "take.log").open("ab")
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "app.py"), "--record"],
        start_new_session=True,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    TAKE_PID.write_text(f"{proc.pid}\n", encoding="utf-8")
    return 0


def run_record() -> int:
    if os.environ.get("WHISPER_CHECK") == "1":
        print("check tried to record", file=sys.stderr)
        return 1
    if not linux_aarch64():
        print("recording runs on Omarchy", file=sys.stderr)
        return 1
    refuse_mac_config(MAC_CONFIG_PATH)
    wav = TAKE_WAV
    try:
        samples = record_until_stop()
        write_wav(wav, samples, SAMPLE_RATE)
        settings = load_settings()
        text = transcribe(
            ensure_binary(read_pin(), _progress),
            ensure_model(_progress),
            wav,
            int(settings["threads"]),
            str(settings["language"]),
        )
        if text:
            paste_wayland(text)
            print(text, flush=True)
        else:
            print("empty transcript", flush=True)
        return 0
    except Exception as exc:
        print(f"take failed: {exc}", file=sys.stderr)
        return 1
    finally:
        wav.unlink(missing_ok=True)
        Path(str(wav.with_suffix("")) + ".txt").unlink(missing_ok=True)
        TAKE_PID.unlink(missing_ok=True)
        TAKE_STOP.unlink(missing_ok=True)


def run_tray() -> int:
    if os.environ.get("WHISPER_CHECK") == "1":
        print("check tried to open the tray", file=sys.stderr)
        return 1
    if not linux_aarch64():
        print("the tray runs on Omarchy", file=sys.stderr)
        return 1
    try:
        from PySide6.QtGui import QAction, QColor, QIcon, QPixmap
        from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
    except ImportError:
        print("PySide6 is not installed", file=sys.stderr)
        return 1
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    pix = QPixmap(22, 22)
    pix.fill(QColor(240, 240, 240))
    tray = QSystemTrayIcon(QIcon(pix))
    tray.setToolTip("Whisper")
    menu = QMenu()
    chord = QAction("Alt+Space", menu)
    chord.setEnabled(False)
    quit_action = QAction("Quit", menu)
    quit_action.triggered.connect(app.quit)
    menu.addAction(chord)
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    tray.show()
    return app.exec()


def _stage1() -> bool:
    try:
        refuse_mac_config(MAC_CONFIG_PATH)
    except SystemExit:
        refused = True
    else:
        refused = False
    if not refused:
        print("config.json was not refused", file=sys.stderr)
        return False

    take = Take()
    if take.state != "idle":
        print("take did not start idle", file=sys.stderr)
        return False
    take.toggle()
    take.toggle()
    if take.state != "idle":
        print("toggle did not return to idle", file=sys.stderr)
        return False
    return True


def _scratch(payload: bytes) -> Path:
    fd, name = tempfile.mkstemp(prefix="whisper-gate-", suffix=".bin")
    path = Path(name)
    try:
        os.write(fd, payload)
        os.close(fd)
        fd = -1
        _assert_scratch(path)
        return path
    except BaseException:
        if fd >= 0:
            os.close(fd)
        path.unlink(missing_ok=True)
        raise


def _expect_reject(payload: bytes, label: str) -> bool:
    path = _scratch(payload)
    try:
        if not reject_binary(path):
            print(f"gate did not reject {label}", file=sys.stderr)
            return False
        if accept_binary(path):
            print(f"accept_binary allowed {label}", file=sys.stderr)
            return False
        return True
    finally:
        path.unlink(missing_ok=True)


def _elf_header(machine: int) -> bytes:
    header = bytearray(64)
    header[0:4] = ELF_MAGIC
    header[4] = 2
    header[5] = 1
    header[18:20] = machine.to_bytes(2, "little")
    return bytes(header)


def _prove_hosts() -> bool:
    allowed = (
        "github.com",
        "api.github.com",
        "codeload.github.com",
        "objects.githubusercontent.com",
        "huggingface.co",
        "cdn-lfs.huggingface.co",
        "us.aws.cdn.hf.co",
    )
    refused = (
        "hf.co",
        "evil.com",
        "github.com.evil.com",
        "notgithub.com",
        "huggingface.co.evil.com",
        "us.aws.cdn.hf.co.evil.com",
        "",
    )
    for host in allowed:
        if not host_ok(host):
            print(f"host refused {host}", file=sys.stderr)
            return False
    for host in refused:
        if host_ok(host):
            print(f"host allowed {host}", file=sys.stderr)
            return False
    if host_ok(None):
        print("empty host allowed", file=sys.stderr)
        return False
    return True


def _prove_gate() -> bool:
    """Reject Mach-O and EM_X86_64 on temp files. Do not execute them."""
    macho_le = bytes.fromhex("CFFAEDFE")
    for magic in MACHO_MAGICS:
        blob = bytearray(64)
        blob[0:4] = magic
        if magic == macho_le:
            blob[18:20] = EM_AARCH64.to_bytes(2, "little")
        if not _expect_reject(bytes(blob), magic.hex()):
            return False
    if not _expect_reject(_elf_header(EM_X86_64), "elf-x86_64"):
        return False
    path = _scratch(_elf_header(EM_AARCH64))
    try:
        if reject_binary(path):
            print("aarch64 ELF header was rejected", file=sys.stderr)
            return False
        if accept_binary(path):
            print("accept_binary allowed a temp file", file=sys.stderr)
            return False
        return True
    finally:
        path.unlink(missing_ok=True)


def _dry_modules_clean() -> bool:
    banned = (
        "urllib",
        "urllib.request",
        "urllib.parse",
        "urllib.error",
        "subprocess",
        "wave",
        "numpy",
        "sounddevice",
        "PySide6",
        "PySide6.QtWidgets",
    )
    for name in banned:
        if name in sys.modules:
            print(f"dry check imported {name}", file=sys.stderr)
            return False
    return True


def _dry_engine_check(tag: str, runtime_existed: bool, settings_existed: bool) -> int:
    if linux_aarch64():
        print("refusing dry engine check on aarch64", file=sys.stderr)
        return 1
    if not PIN_RE.fullmatch(tag):
        print(f"bad pin {tag!r}", file=sys.stderr)
        return 1
    print(f"COMPILE SKIP: did not compile on {sys.platform}")
    if not _prove_hosts() or not _prove_gate() or not _dry_modules_clean():
        return 1
    if not runtime_existed and RUNTIME_DIR.exists():
        print("runtime dir was created", file=sys.stderr)
        return 1
    if not settings_existed and SETTINGS_PATH.exists():
        print("linux.json was created", file=sys.stderr)
        return 1
    print("CHECK OK")
    return 0


def _aarch64_check(tag: str) -> int:
    wav: Path | None = None
    txt: Path | None = None
    text = None
    try:
        binary = ensure_binary(tag, _progress)
        model = ensure_model(_progress)
        assert_outside_repo(binary)
        assert_outside_repo(model)
        if not accept_binary(binary):
            print("binary failed accept_binary", file=sys.stderr)
            return 1
        fd, name = tempfile.mkstemp(prefix="whisper-check-", suffix=".wav")
        os.close(fd)
        wav = Path(name)
        txt = Path(str(wav.with_suffix("")) + ".txt")
        _assert_scratch(wav)
        write_silence_wav(wav)
        text = transcribe(binary, model, wav, 4, "en")
    except Exception as exc:
        print(f"check failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if wav is not None:
            wav.unlink(missing_ok=True)
        if txt is not None:
            txt.unlink(missing_ok=True)
    if not isinstance(text, str):
        print("transcript was not text", file=sys.stderr)
        return 1
    print("CHECK OK")
    return 0


def _prove_paste() -> bool:
    """Paste into this process. Refuse the focused-app path. Do not call wtype."""
    os.environ["WHISPER_CHECK"] = "1"
    try:
        send_ctrl_v()
    except RuntimeError as exc:
        if "focused app" not in str(exc):
            print(f"paste guard failed: {exc}", file=sys.stderr)
            return False
    else:
        print("paste guard did not trip", file=sys.stderr)
        return False
    try:
        paste_text(CHECK_WORDS, None, None)
    except RuntimeError as exc:
        if "focused app" not in str(exc):
            print(f"wayland paste guard failed: {exc}", file=sys.stderr)
            return False
    else:
        print("wayland paste ran during check", file=sys.stderr)
        return False
    original = [("text/plain", b"keep me"), ("image/png", b"\x89PNG")]
    clipboard = MemoryClipboard(original)
    field = Field()
    paste_text(CHECK_WORDS, field, clipboard)
    if field.text != CHECK_WORDS:
        print(f"field has {field.text!r}", file=sys.stderr)
        return False
    if clipboard.snapshot() != original:
        print("clipboard snapshot did not match", file=sys.stderr)
        return False
    print(f"CLIPBOARD OK: {field.text}")
    return True


def run_check() -> int:
    os.environ["WHISPER_CHECK"] = "1"
    runtime_existed = RUNTIME_DIR.exists()
    settings_existed = SETTINGS_PATH.exists()
    if not _stage1():
        return 1
    if not _prove_paste():
        return 1
    tag = read_pin()
    if linux_aarch64():
        return _aarch64_check(tag)
    return _dry_engine_check(tag, runtime_existed, settings_existed)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Linux Whisper tray")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--meeting", action="store_true")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("command", nargs="?", choices=("toggle",))
    args = parser.parse_args(argv)
    if args.meeting:
        print("meeting mode is not in this build", file=sys.stderr)
        return 2
    if args.check:
        return run_check()
    if args.record:
        return run_record()
    if args.command == "toggle":
        return cmd_toggle()
    return run_tray()


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(130)
