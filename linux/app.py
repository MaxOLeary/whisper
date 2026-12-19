#!/usr/bin/env python3
"""Linux tray dictation. whisper.cpp on aarch64 Linux.

Paste uses wl-copy and wtype. macOS does not compile, download, record, or send keys.
The Mac app's config.json is never opened.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import ctypes
import errno
import json
import mmap
import os
import platform
import re
import select
import shutil
import socket
import tarfile
import tempfile
import time
from pathlib import Path

from overlay import Model, drag_global, paint

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
PIN_FILE = REPO / "windows" / "PIN.txt"

CONFIG_DIR = Path.home() / ".config" / "whisper"
SETTINGS_PATH = CONFIG_DIR / "linux.json"
_runtime_env = os.environ.get("WHISPER_RUNTIME")
if _runtime_env:
    RUNTIME_DIR = Path(_runtime_env)
else:
    RUNTIME_DIR = CONFIG_DIR / "linux"
MAC_CONFIG_PATH = CONFIG_DIR / "config.json"
BINARY_PATH = RUNTIME_DIR / "whisper-cli"
BINARY_TAG = RUNTIME_DIR / "binary-tag"
TAKE_PID = RUNTIME_DIR / "take.pid"
TAKE_SEQ = RUNTIME_DIR / "take.seq"
TAKE_STOP = RUNTIME_DIR / "take.stop"
TAKE_WAV = RUNTIME_DIR / "take.wav"
TAKE_DIR = RUNTIME_DIR / "takes"
LEVEL_PATH = RUNTIME_DIR / "level"
RECORDING_PID = RUNTIME_DIR / "recording.pid"
RECORDER_LOCK = RUNTIME_DIR / "recorder.lock"
CANCEL_PATH = RUNTIME_DIR / "cancel"
PAUSED_PLAYBACK = RUNTIME_DIR / "paused-playback"
IDLE_ICON = Path.home() / ".local/share/icons/hicolor/256x256/apps/whisper.png"
RECORDING_ICON = Path.home() / ".local/share/icons/hicolor/256x256/apps/whisper-recording.png"
ICON_SOURCE = REPO / "icon" / "icon-1024.png"
CHECK_WORDS = "alpha bravo"
MAX_TAKE_SECONDS = 120
# tiny.en invents a word on digital silence. A peak under this is not speech.
SILENCE_PEAK = 500
PILL_NAMESPACE = b"whisper-pill"
ANCHOR_TOP = 1
ANCHOR_LEFT = 4
BTN_LEFT = 0x110
POOL_LOGICAL_W = 428
POOL_LOGICAL_H = 160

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


def deliver_transcript(text: str, field: Field | None = None, clipboard: MemoryClipboard | None = None) -> bool:
    """Paste unless this runtime was cancelled. A cancel marker blocks the paste."""
    if CANCEL_PATH.exists():
        return False
    paste_text(text, field, clipboard)
    return True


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


def read_panel_prefs() -> tuple[bool, bool, tuple[float, float] | None, bool, bool, bool]:
    """panelCompact defaults true. pillMini defaults false. Other keys stay put."""
    refuse_mac_config(SETTINGS_PATH)
    data: dict = {}
    if SETTINGS_PATH.exists():
        try:
            loaded = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            loaded = {}
        if isinstance(loaded, dict):
            data = loaded
    had_compact = "panelCompact" in data
    had_mini = "pillMini" in data
    compact = bool(data["panelCompact"]) if had_compact else True
    mini = bool(data["pillMini"]) if had_mini else False
    origin = None
    had_origin = False
    raw = data.get("panelOrigin")
    if isinstance(raw, dict) and "x" in raw and "y" in raw:
        try:
            origin = (float(raw["x"]), float(raw["y"]))
            had_origin = True
        except (TypeError, ValueError):
            origin = None
            had_origin = False
    return compact, mini, origin, had_compact, had_mini, had_origin


def update_linux_json(updates: dict) -> None:
    """Read-modify-write linux.json. Never opens config.json."""
    refuse_mac_config(SETTINGS_PATH)
    if not updates:
        return
    data = {"language": "en", "threads": 4}
    if SETTINGS_PATH.exists():
        try:
            loaded = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(loaded, dict):
            return
        data.update(loaded)
    data.update(updates)
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_name(".linux.json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS_PATH)


def publish_level(value: float) -> None:
    try:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        tmp = LEVEL_PATH.with_suffix(".tmp")
        tmp.write_text(f"{max(0.0, min(1.0, float(value))):.4f}\n", encoding="utf-8")
        os.replace(tmp, LEVEL_PATH)
    except OSError:
        return


def read_level() -> float:
    try:
        return max(0.0, min(1.0, float(LEVEL_PATH.read_text(encoding="utf-8").strip())))
    except (OSError, ValueError):
        return 0.0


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


def _sample_peak(samples) -> int:
    import numpy as np

    arr = np.asarray(samples)
    if arr.size == 0:
        return 0
    return int(np.max(np.abs(arr.astype(np.int32))))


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


def record_until_stop(stop_path: Path | None = None):
    """Record until stop_path appears, or until MAX_TAKE_SECONDS."""
    if stop_path is None:
        stop_path = TAKE_STOP
    if not linux_aarch64():
        raise SystemExit("refusing to open the mic on this platform")
    import time

    import numpy as np
    import sounddevice as sd

    chunks: list = []
    latest = {"peak": 0.0}

    def callback(indata, frames, time_info, status) -> None:
        copied = np.array(indata, dtype=np.float32, copy=True)
        chunks.append(copied)
        if copied.size:
            latest["peak"] = float(np.max(np.abs(copied)))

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
        publish_level(0.0)
        while not stop_path.exists():
            publish_level(latest["peak"])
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


def _read_pid(path: Path) -> int | None:
    if not path.is_file():
        return None
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    if pid <= 0:
        return None
    return pid


def _with_recorder_lock(action):
    import fcntl

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with RECORDER_LOCK.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        return action()


def _clear_pidfile(path: Path, pid: int) -> None:
    def action() -> None:
        if _read_pid(path) == pid:
            path.unlink(missing_ok=True)

    _with_recorder_lock(action)


def recorder_running() -> int | None:
    pid = _read_pid(RECORDING_PID)
    if pid is None or not _pid_alive(pid):
        return None
    return pid


def frame_flags() -> tuple[bool, bool]:
    if CANCEL_PATH.exists():
        return (False, False)
    return (recorder_running() is not None, take_running() is not None)


def _take_dir(token: str) -> Path:
    if not token.isdigit() or len(token) > 32:
        raise SystemExit("bad take id")
    root = TAKE_DIR.resolve()
    path = (root / token).resolve()
    if path.parent != root:
        raise SystemExit("bad take id")
    return path


def _stop_file_for(pid: int) -> Path | None:
    if not TAKE_DIR.is_dir():
        return None
    for child in TAKE_DIR.iterdir():
        if not child.is_dir():
            continue
        if _read_pid(child / "pid") == pid:
            return child / "stop"
    return None


def _write_stop_locked() -> None:
    """Caller holds the recorder lock. Same stop file _signal_stop writes."""
    pid = _read_pid(RECORDING_PID)
    if pid is None or not _pid_alive(pid):
        return
    stop = _stop_file_for(pid)
    if stop is None:
        TAKE_STOP.write_text("stop\n", encoding="utf-8")
        return
    stop.parent.mkdir(parents=True, exist_ok=True)
    stop.write_text("stop\n", encoding="utf-8")


def _signal_stop() -> int:
    def action() -> int:
        _write_stop_locked()
        return 0

    return _with_recorder_lock(action)


def _live_take_dirs() -> list[Path]:
    """Take directories whose pid file names a live recording or take process."""
    found: list[Path] = []
    seen: set[Path] = set()
    if not TAKE_DIR.is_dir():
        return found
    for pidfile in (RECORDING_PID, TAKE_PID):
        pid = _read_pid(pidfile)
        if pid is None or not _pid_alive(pid):
            continue
        for child in TAKE_DIR.iterdir():
            if not child.is_dir() or _read_pid(child / "pid") != pid:
                continue
            if child in seen:
                continue
            seen.add(child)
            found.append(child)
    return found


def _take_is_live() -> bool:
    return recorder_running() is not None or take_running() is not None


def _next_seq() -> int:
    """Caller holds the recorder lock. A later take gets a higher number."""
    latest = 0
    if TAKE_SEQ.is_file():
        try:
            latest = int(TAKE_SEQ.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            latest = 0
    seq = latest + 1
    TAKE_SEQ.write_text(f"{seq}\n", encoding="utf-8")
    return seq


def _paste_allowed(take_dir: Path | None) -> bool:
    """Skip the paste once a newer take exists, so the field keeps that take."""
    if take_dir is None:
        return True
    try:
        seq = int((take_dir / "seq").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return True

    def action() -> bool:
        if not TAKE_SEQ.is_file():
            return True
        try:
            latest = int(TAKE_SEQ.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return True
        return latest == seq

    return _with_recorder_lock(action)


def _mpc(command: str) -> str | None:
    """Run mpc from PATH. None means it is missing, timed out, or failed."""
    import subprocess

    try:
        proc = subprocess.run(
            ["mpc", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return f"{proc.stdout or ''}{proc.stderr or ''}"


def pause_for_dictation() -> None:
    """Pause a playing song. A failure does not raise or write the marker."""
    try:
        status = _mpc("status")
        if status is None:
            return
        if "[playing]" in status:
            if _mpc("pause") is None:
                return
            PAUSED_PLAYBACK.write_text("paused\n", encoding="utf-8")
            return
        if _take_is_live():
            return
        PAUSED_PLAYBACK.unlink(missing_ok=True)
    except Exception:
        return


def resume_after_dictation() -> None:
    """Resume only a song this take paused. A failure leaves the marker."""
    try:
        if not PAUSED_PLAYBACK.exists():
            return
        if _take_is_live():
            return
        status = _mpc("status")
        if status is None:
            return
        if "[paused]" not in status:
            PAUSED_PLAYBACK.unlink(missing_ok=True)
            return
        if _mpc("play") is None:
            return
        PAUSED_PLAYBACK.unlink(missing_ok=True)
    except Exception:
        return


def _start_recorder() -> int:
    """Start one recorder. A second call while the mic is open does not spawn."""
    import subprocess
    import time

    def action() -> int:
        if recorder_running() is not None:
            return 0
        # A new take may paste. Leave any older take directory's cancel file.
        CANCEL_PATH.unlink(missing_ok=True)
        TAKE_DIR.mkdir(parents=True, exist_ok=True)
        token = str(time.time_ns())
        take_dir = _take_dir(token)
        take_dir.mkdir(parents=True, exist_ok=False)
        seq = _next_seq()
        (take_dir / "seq").write_text(f"{seq}\n", encoding="utf-8")
        log = (RUNTIME_DIR / "take.log").open("ab")
        proc = None
        try:
            proc = subprocess.Popen(
                [sys.executable, str(ROOT / "app.py"), "--record", "--take", token],
                start_new_session=True,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            (take_dir / "pid").write_text(f"{proc.pid}\n", encoding="utf-8")
            RECORDING_PID.write_text(f"{proc.pid}\n", encoding="utf-8")
            TAKE_PID.write_text(f"{proc.pid}\n", encoding="utf-8")
        except Exception:
            if proc is not None and proc.poll() is None:
                proc.kill()
            shutil.rmtree(take_dir, ignore_errors=True)
            raise
        finally:
            log.close()
        pause_for_dictation()
        return 0

    return _with_recorder_lock(action)


def _guard_take_command(label: str) -> int | None:
    if os.environ.get("WHISPER_CHECK") == "1":
        print("check tried to start a take", file=sys.stderr)
        return 1
    if not linux_aarch64():
        print(f"{label} runs on Omarchy", file=sys.stderr)
        return 1
    return None


def cmd_toggle() -> int:
    """Start a take, or stop the open mic. A press during transcription starts the next take."""
    blocked = _guard_take_command("toggle")
    if blocked is not None:
        return blocked
    if recorder_running() is not None:
        return _signal_stop()
    return _start_recorder()


def cmd_hold_start() -> int:
    """Start a take the way toggle does. No second recorder while one is recording."""
    blocked = _guard_take_command("hold-start")
    if blocked is not None:
        return blocked
    if recorder_running() is not None:
        return 0
    return _start_recorder()


def cmd_hold_stop() -> int:
    """Stop the recorder if one is running. A release with no take is a no-op."""
    blocked = _guard_take_command("hold-stop")
    if blocked is not None:
        return blocked
    if recorder_running() is None:
        return 0
    return _signal_stop()


def cmd_cancel() -> int:
    """Cancel a live take so nothing is pasted. Idle does not start a recorder."""
    if not _take_is_live():
        CANCEL_PATH.unlink(missing_ok=True)
        print("idle")
        return 3

    def action() -> int:
        if not _take_is_live():
            CANCEL_PATH.unlink(missing_ok=True)
            print("idle")
            return 3
        CANCEL_PATH.write_text("cancel\n", encoding="utf-8")
        for take_dir in _live_take_dirs():
            (take_dir / "cancel").write_text("cancel\n", encoding="utf-8")
        _write_stop_locked()
        print("cancelled")
        return 0

    return _with_recorder_lock(action)


def run_record(token: str = "") -> int:
    if os.environ.get("WHISPER_CHECK") == "1":
        print("check tried to record", file=sys.stderr)
        return 1
    if not linux_aarch64():
        print("recording runs on Omarchy", file=sys.stderr)
        return 1
    take_dir = None
    stop_path = TAKE_STOP
    wav = TAKE_WAV
    if token:
        take_dir = _take_dir(token)
        stop_path = take_dir / "stop"
        wav = take_dir / "take.wav"
    try:
        samples = record_until_stop(stop_path)
        _clear_pidfile(RECORDING_PID, os.getpid())
        if _sample_peak(samples) < SILENCE_PEAK:
            print("empty transcript", flush=True)
            return 0
        write_wav(wav, samples, SAMPLE_RATE)
        settings = load_settings()
        text = transcribe(
            ensure_binary(read_pin(), _progress),
            ensure_model(_progress),
            wav,
            int(settings["threads"]),
            str(settings["language"]),
        )
        if text and take_dir is not None and (take_dir / "cancel").is_file():
            print("cancelled not pasted", flush=True)
        elif text and _paste_allowed(take_dir):
            if deliver_transcript(text):
                print(text, flush=True)
            else:
                print("cancelled not pasted", flush=True)
        elif text:
            print("stale take not pasted", flush=True)
        else:
            print("empty transcript", flush=True)
        return 0
    except Exception as exc:
        print(f"take failed: {exc}", file=sys.stderr)
        return 1
    finally:
        wav.unlink(missing_ok=True)
        Path(str(wav.with_suffix("")) + ".txt").unlink(missing_ok=True)
        _clear_pidfile(TAKE_PID, os.getpid())
        _clear_pidfile(RECORDING_PID, os.getpid())
        # Do not unlink RUNTIME_DIR/cancel. A newer take may own that marker.
        if take_dir is not None:
            shutil.rmtree(take_dir, ignore_errors=True)
        else:
            TAKE_STOP.unlink(missing_ok=True)
        publish_level(0.0)
        resume_after_dictation()


def _recording_pixmap(idle):
    """Five-bar artwork plus a bottom-right red disc at least 20 percent wide."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainter, QPixmap

    out = QPixmap(idle.size())
    out.fill(Qt.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.drawPixmap(0, 0, idle)
    side = idle.width()
    diameter = int(side * 0.28)
    if diameter * 5 < side:
        diameter = (side // 5) + 1
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#d32f2f"))
    painter.drawEllipse(side - diameter, idle.height() - diameter, diameter, diameter)
    painter.end()
    return out


def install_launcher_icons():
    """Publish the 256px idle mark and the recording mark."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap

    IDLE_ICON.parent.mkdir(parents=True, exist_ok=True)
    source = QPixmap(str(ICON_SOURCE))
    if source.isNull():
        raise RuntimeError(f"could not read {ICON_SOURCE}")
    idle = source.scaled(256, 256, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    if not idle.save(str(IDLE_ICON), "PNG"):
        raise RuntimeError(f"could not write {IDLE_ICON}")
    recording = _recording_pixmap(idle)
    if not recording.save(str(RECORDING_ICON), "PNG"):
        raise RuntimeError(f"could not write {RECORDING_ICON}")
    return IDLE_ICON, RECORDING_ICON


class _WlMessage(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("signature", ctypes.c_char_p),
        ("types", ctypes.c_void_p),
    ]


class _WlInterface(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("version", ctypes.c_int),
        ("method_count", ctypes.c_int),
        ("methods", ctypes.POINTER(_WlMessage)),
        ("event_count", ctypes.c_int),
        ("events", ctypes.POINTER(_WlMessage)),
    ]


class _WlArgument(ctypes.Union):
    _fields_ = [
        ("i", ctypes.c_int32),
        ("u", ctypes.c_uint32),
        ("p", ctypes.c_void_p),
    ]


class _RecordingPill:
    """Wayland layer namespace whisper-pill. It does not take the keyboard."""

    def __init__(self) -> None:
        self._up = False
        self._last_error = ""
        self._keep: list = []
        self._callbacks: list = []
        self.display = None
        self.registry = None
        self.compositor = None
        self.shm = None
        self.layer_shell = None
        self.layer_shell_version = 1
        self.outputs: list[dict] = []
        self.scale = 1
        self.output = None
        self.serial = None
        self._closed = False
        self._layer_keep: list = []
        self.wl_surface = None
        self.layer = None
        self.region = None
        self.pool = None
        self.buffer = None
        self._mapped = None
        self._fd = None
        self._lib = None
        self._ns_buf = ctypes.create_string_buffer(PILL_NAMESPACE)
        self.model = Model()
        self.model.load_prefs(*read_panel_prefs())
        self.seat = None
        self.seat_version = 1
        self.pointer = None
        self._seat_caps = 0
        self._events: list = []
        self._ptr_local = None
        self._buffers: list = []
        self._free = [True, True]
        self._buffer_keep: list = []
        self._buffer_size = [(0, 0), (0, 0)]
        self._logical = (0, 0)
        self._place = None
        self._input_sent = None
        self._live = False
        self._acked_serial = None
        self._screen = (0, 0)
        self._screen_at = 0.0
        self._mode_w = 0
        self._mode_h = 0
        self._last = None
        self._cursor_frame = None
        self._cursor_cache = None
        self._layer_xy = None
        self._motion_global = None
        self._retry_at = 0.0
        self._max_slot = 0
        self._stride = 0
        self._scale_sent = 0

    @property
    def up(self) -> bool:
        return self._up

    def fail(self, exc: Exception) -> None:
        text = f"{type(exc).__name__}: {exc}"
        if text != self._last_error:
            print(f"pill failed: {text}", file=sys.stderr)
            self._last_error = text

    def hide(self) -> None:
        self._up = False
        self._logical = (0, 0)
        self._place = None
        self._layer_xy = None
        self._motion_global = None
        self._input_sent = None
        self._live = False
        self._acked_serial = None
        self.serial = None
        if self.display is None:
            self._release_memory()
            return
        try:
            self._destroy_buffers()
            self._destroy_proxy("layer", 7)
            self._destroy_proxy("pool", 1)
            self._destroy_proxy("region", 0)
            self._destroy_proxy("wl_surface", 0)
            self._layer_keep = []
            if self.display is not None:
                self._flush()
                self._check(self._lib.wl_display_roundtrip(self.display), "hide roundtrip")
        except Exception as exc:
            self.fail(exc)
            self.disconnect()
        finally:
            self._release_memory()

    def pump(self) -> None:
        if self.display is None or self._lib is None:
            return
        lib = self._lib
        try:
            if lib.wl_display_get_error(self.display):
                self.disconnect()
                return
            lib.wl_display_dispatch_pending(self.display)
            while lib.wl_display_prepare_read(self.display) != 0:
                if lib.wl_display_dispatch_pending(self.display) < 0:
                    self.disconnect()
                    return
            try:
                fd = lib.wl_display_get_fd(self.display)
                readable, _, _ = select.select([fd], [], [], 0)
                if readable:
                    if lib.wl_display_read_events(self.display) < 0:
                        self.disconnect()
                        return
                else:
                    lib.wl_display_cancel_read(self.display)
            except Exception:
                lib.wl_display_cancel_read(self.display)
                raise
            lib.wl_display_dispatch_pending(self.display)
            self._flush()
        except Exception as exc:
            self.fail(exc)
            self.disconnect()
            return
        if self._closed:
            self._closed = False
            self.hide()

    def disconnect(self) -> None:
        display = self.display
        lib = self._lib
        self.display = None
        self._up = False
        self.registry = None
        self.compositor = None
        self.shm = None
        self.layer_shell = None
        self.outputs = []
        self.output = None
        self.wl_surface = None
        self.layer = None
        self.region = None
        self.pool = None
        self.buffer = None
        self.seat = None
        self.pointer = None
        self._buffers = []
        self._free = [True, True]
        self._buffer_size = [(0, 0), (0, 0)]
        self._logical = (0, 0)
        self._place = None
        self._input_sent = None
        self._live = False
        self._acked_serial = None
        self.serial = None
        self._max_slot = 0
        self._stride = 0
        self._scale_sent = 0
        self._buffer_keep = []
        self._events = []
        self._ptr_local = None
        self._layer_xy = None
        self._motion_global = None
        self._release_memory()
        if display and lib is not None:
            lib.wl_display_disconnect(display)

    def _lib_open(self):
        if self._lib is not None:
            return self._lib
        lib = ctypes.CDLL("libwayland-client.so.0", use_errno=True)
        lib.wl_display_connect.argtypes = [ctypes.c_char_p]
        lib.wl_display_connect.restype = ctypes.c_void_p
        lib.wl_display_disconnect.argtypes = [ctypes.c_void_p]
        lib.wl_display_disconnect.restype = None
        lib.wl_display_roundtrip.argtypes = [ctypes.c_void_p]
        lib.wl_display_roundtrip.restype = ctypes.c_int
        lib.wl_display_dispatch_pending.argtypes = [ctypes.c_void_p]
        lib.wl_display_dispatch_pending.restype = ctypes.c_int
        lib.wl_display_prepare_read.argtypes = [ctypes.c_void_p]
        lib.wl_display_prepare_read.restype = ctypes.c_int
        lib.wl_display_read_events.argtypes = [ctypes.c_void_p]
        lib.wl_display_read_events.restype = ctypes.c_int
        lib.wl_display_cancel_read.argtypes = [ctypes.c_void_p]
        lib.wl_display_cancel_read.restype = None
        lib.wl_display_flush.argtypes = [ctypes.c_void_p]
        lib.wl_display_flush.restype = ctypes.c_int
        lib.wl_display_get_fd.argtypes = [ctypes.c_void_p]
        lib.wl_display_get_fd.restype = ctypes.c_int
        lib.wl_display_get_error.argtypes = [ctypes.c_void_p]
        lib.wl_display_get_error.restype = ctypes.c_int
        lib.wl_proxy_get_version.argtypes = [ctypes.c_void_p]
        lib.wl_proxy_get_version.restype = ctypes.c_uint32
        lib.wl_proxy_marshal_array_flags.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(_WlArgument),
        ]
        lib.wl_proxy_marshal_array_flags.restype = ctypes.c_void_p
        lib.wl_proxy_add_listener.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        lib.wl_proxy_add_listener.restype = ctypes.c_int
        self._lib = lib
        return lib

    def _iface(self, symbol: str) -> _WlInterface:
        return _WlInterface.in_dll(self._lib, symbol)

    def _msg(self, name: str, signature: str, types) -> _WlMessage:
        raw_name = name.encode()
        raw_sig = signature.encode()
        self._keep.append(raw_name)
        self._keep.append(raw_sig)
        self._keep.append(types)
        types_ptr = ctypes.addressof(types) if types is not None else None
        return _WlMessage(raw_name, raw_sig, types_ptr)

    def _types(self, *ptrs):
        arr = (ctypes.c_void_p * len(ptrs))()
        for index, ptr in enumerate(ptrs):
            arr[index] = ptr
        self._keep.append(arr)
        return arr

    def _build_interfaces(self) -> None:
        self.surface_iface = self._iface("wl_surface_interface")
        self.output_iface = self._iface("wl_output_interface")
        self.registry_iface = self._iface("wl_registry_interface")
        self.compositor_iface = self._iface("wl_compositor_interface")
        self.shm_iface = self._iface("wl_shm_interface")
        self.shm_pool_iface = self._iface("wl_shm_pool_interface")
        self.buffer_iface = self._iface("wl_buffer_interface")
        self.region_iface = self._iface("wl_region_interface")
        self.seat_iface = self._iface("wl_seat_interface")
        self.pointer_iface = self._iface("wl_pointer_interface")
        none = None
        self.lsurf_iface = _WlInterface()
        lsurf_methods = (_WlMessage * 8)(
            self._msg("set_size", "uu", self._types(none, none)),
            self._msg("set_anchor", "u", self._types(none)),
            self._msg("set_exclusive_zone", "i", self._types(none)),
            self._msg("set_margin", "iiii", self._types(none, none, none, none)),
            self._msg("set_keyboard_interactivity", "u", self._types(none)),
            self._msg("get_popup", "o", self._types(none)),
            self._msg("ack_configure", "u", self._types(none)),
            self._msg("destroy", "", None),
        )
        lsurf_events = (_WlMessage * 2)(
            self._msg("configure", "uuu", self._types(none, none, none)),
            self._msg("closed", "", None),
        )
        self._keep.append(lsurf_methods)
        self._keep.append(lsurf_events)
        shell_name = b"zwlr_layer_surface_v1"
        self._keep.append(shell_name)
        self.lsurf_iface.name = shell_name
        self.lsurf_iface.version = 4
        self.lsurf_iface.method_count = 8
        self.lsurf_iface.methods = lsurf_methods
        self.lsurf_iface.event_count = 2
        self.lsurf_iface.events = lsurf_events
        shell_methods = (_WlMessage * 1)(
            self._msg(
                "get_layer_surface",
                "no?ous",
                self._types(
                    ctypes.addressof(self.lsurf_iface),
                    ctypes.addressof(self.surface_iface),
                    ctypes.addressof(self.output_iface),
                    none,
                    none,
                ),
            ),
        )
        self._keep.append(shell_methods)
        self.shell_iface = _WlInterface()
        layer_name = b"zwlr_layer_shell_v1"
        self._keep.append(layer_name)
        self.shell_iface.name = layer_name
        self.shell_iface.version = 4
        self.shell_iface.method_count = 1
        self.shell_iface.methods = shell_methods
        self.shell_iface.event_count = 0
        self.shell_iface.events = None

    def _flush(self) -> None:
        rc = self._lib.wl_display_flush(self.display)
        if rc < 0 and ctypes.get_errno() != errno.EAGAIN:
            self._check(rc, "flush")

    def _check(self, rc: int, what: str) -> None:
        if rc >= 0 and self.display and self._lib.wl_display_get_error(self.display) == 0:
            return
        err = self._lib.wl_display_get_error(self.display) if self.display else -1
        errno = ctypes.get_errno()
        detail = os.strerror(errno) if errno else ""
        raise RuntimeError(f"{what} failed rc={rc} display_error={err} errno={errno} {detail}")

    def _marshal(self, proxy, opcode, interface, version, args, flags=0):
        buf = (_WlArgument * max(len(args), 1))()
        for index, src in enumerate(args):
            buf[index] = src
        iface = ctypes.addressof(interface) if interface is not None else None
        return self._lib.wl_proxy_marshal_array_flags(proxy, opcode, iface, version, flags, buf)

    def _u(self, value: int) -> _WlArgument:
        arg = _WlArgument()
        arg.u = value
        return arg

    def _i(self, value: int) -> _WlArgument:
        arg = _WlArgument()
        arg.i = value
        return arg

    def _p(self, value) -> _WlArgument:
        arg = _WlArgument()
        arg.p = value
        return arg

    def _connect(self) -> None:
        lib = self._lib_open()
        self._build_interfaces()
        self.display = lib.wl_display_connect(None)
        if not self.display:
            raise RuntimeError(f"wl_display_connect failed errno={ctypes.get_errno()}")
        version = lib.wl_proxy_get_version(self.display)
        self.registry = self._marshal(self.display, 1, self.registry_iface, version, [self._p(None)])
        if not self.registry:
            raise RuntimeError("get_registry failed")
        self._listen_registry()
        self._check(lib.wl_display_roundtrip(self.display), "registry roundtrip")
        if self.compositor is None or self.shm is None or self.layer_shell is None:
            raise RuntimeError("layer shell is not available")
        for item in self.outputs:
            self._listen_output(item["proxy"])
        self._check(lib.wl_display_roundtrip(self.display), "output roundtrip")
        if self.outputs:
            chosen = max(self.outputs, key=lambda item: item["scale"])
            self.output = chosen["proxy"]
            self.scale = max(1, int(chosen["scale"]))

    def _listen_registry(self) -> None:
        global_cb = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32
        )
        remove_cb = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32)

        def on_global(_data, _registry, name, interface, version):
            try:
                self._bind_global(int(name), interface.decode(), int(version))
            except Exception as exc:
                self.fail(exc)

        def on_remove(_data, _registry, _name):
            return None

        cb_global = global_cb(on_global)
        cb_remove = remove_cb(on_remove)
        self._callbacks.extend((cb_global, cb_remove))

        class Listener(ctypes.Structure):
            _fields_ = [("global_", ctypes.c_void_p), ("remove", ctypes.c_void_p)]

        listener = Listener(
            ctypes.cast(cb_global, ctypes.c_void_p).value,
            ctypes.cast(cb_remove, ctypes.c_void_p).value,
        )
        self._keep.append(listener)
        self._check(
            self._lib.wl_proxy_add_listener(self.registry, ctypes.addressof(listener), None),
            "registry listener",
        )

    def _bind_global(self, name: int, interface: str, version: int) -> None:
        if interface == "wl_compositor" and self.compositor is None:
            self.compositor = self._bind(name, self.compositor_iface, min(version, 4))
        elif interface == "wl_shm" and self.shm is None:
            self.shm = self._bind(name, self.shm_iface, min(version, 1))
        elif interface == "zwlr_layer_shell_v1" and self.layer_shell is None:
            use = min(version, 4)
            self.layer_shell_version = use
            self.layer_shell = self._bind(name, self.shell_iface, use)
        elif interface == "wl_seat" and self.seat is None:
            use = min(version, 7)
            self.seat_version = use
            self.seat = self._bind(name, self.seat_iface, use)
            self._listen_seat()
        elif interface == "wl_output":
            proxy = self._bind(name, self.output_iface, min(version, 2))
            self.outputs.append({"proxy": proxy, "scale": 1, "width": 0, "height": 0})

    def _bind(self, name: int, iface: _WlInterface, version: int):
        name_ptr = ctypes.cast(ctypes.addressof(iface), ctypes.POINTER(ctypes.c_void_p))[0]
        proxy = self._marshal(
            self.registry,
            0,
            iface,
            version,
            [self._u(name), self._p(name_ptr), self._u(version), self._p(None)],
        )
        if not proxy:
            raise RuntimeError(f"bind failed errno={ctypes.get_errno()}")
        return proxy

    def _listen_output(self, proxy) -> None:
        geom_t = ctypes.CFUNCTYPE(
            None,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int32,
            ctypes.c_int32,
            ctypes.c_int32,
            ctypes.c_int32,
            ctypes.c_int32,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_int32,
        )
        mode_t = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32
        )
        done_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)
        scale_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32)

        def on_ignore(*_args):
            return None

        def on_mode(_data, output, flags, width, height, _refresh):
            if int(flags) & 1 == 0:
                return
            for item in self.outputs:
                if item["proxy"] == output:
                    item["width"] = int(width)
                    item["height"] = int(height)
                    self._mode_w = int(width)
                    self._mode_h = int(height)

        def on_scale(_data, output, factor):
            for item in self.outputs:
                if item["proxy"] == output:
                    item["scale"] = int(factor)

        callbacks = (geom_t(on_ignore), mode_t(on_mode), done_t(on_ignore), scale_t(on_scale))
        self._callbacks.extend(callbacks)

        class Listener(ctypes.Structure):
            _fields_ = [
                ("a", ctypes.c_void_p),
                ("b", ctypes.c_void_p),
                ("c", ctypes.c_void_p),
                ("d", ctypes.c_void_p),
            ]

        listener = Listener(*(ctypes.cast(cb, ctypes.c_void_p).value for cb in callbacks))
        self._keep.append(listener)
        self._check(
            self._lib.wl_proxy_add_listener(proxy, ctypes.addressof(listener), None),
            "output listener",
        )

    def frame(self, recording: bool, take: bool) -> None:
        now = time.monotonic()
        if now < self._retry_at:
            self.pump()
            return
        try:
            self._frame(recording, take, now)
        except Exception as exc:
            self.fail(exc)
            self.hide()
            self.disconnect()
            self._retry_at = time.monotonic() + 1.0
            return
        self.pump()

    def _frame(self, recording: bool, take: bool, now: float) -> None:
        dt = 1.0 / 60.0 if self._last is None else now - self._last
        self._last = now
        self.model.screen = self._screen_size()
        self.model.level = read_level() if recording else 0.0
        self.model.advance(now, dt, recording, take)
        events = self._events
        self._events = []
        if any(pressed for pressed, _local, _global in events):
            self._motion_global = None
        self.model.buttons(events, now)
        self.model.layout()
        if self.model._press_kind == "card":
            # Motion already moved the card. A socket poll here would lag it back.
            global_pos = self._motion_global
            local = self._ptr_local
        else:
            global_pos = self._cursor_global() if self.model.visible else None
            local = self._surface_local(self.model.geom, global_pos)
        self.model.pointer(local, global_pos, now)
        pres = self.model.layout()
        if pres.get("visible"):
            local = self._surface_local(pres, global_pos)
            self._present(pres, self.model._box(local))
            self._up = True
        elif self.layer is not None:
            self.hide()
        try:
            if self.model.pop_toggle():
                cmd_toggle()
            dirty = self.model.pop_prefs()
            if dirty:
                update_linux_json(dirty)
        except Exception as exc:
            self.fail(exc)

    def _surface_local(self, pres: dict, global_pos):
        if global_pos is not None and pres.get("visible"):
            return (global_pos[0] - pres["x"], global_pos[1] - pres["y"])
        return self._ptr_local

    def _hypr(self, command: str) -> str | None:
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not sig or not runtime:
            return None
        path = os.path.join(runtime, "hypr", sig, ".socket.sock")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(0.05)
            sock.connect(path)
            sock.sendall(command.encode())
            chunks: list[bytes] = []
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
            return b"".join(chunks).decode()
        except OSError:
            return None
        finally:
            sock.close()

    def _read_cursor(self):
        text = self._hypr("cursorpos")
        if not text:
            return None
        parts = text.replace(",", " ").split()
        if len(parts) < 2:
            return None
        try:
            return (float(parts[0]), float(parts[1]))
        except ValueError:
            return None

    def _cursor_global(self):
        if self._cursor_frame is not None and self._cursor_frame == self._last:
            return self._cursor_cache
        self._cursor_frame = self._last
        self._cursor_cache = self._read_cursor()
        return self._cursor_cache

    def _hypr_screen(self):
        text = self._hypr("j/monitors")
        if not text:
            return None
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        if isinstance(data, dict):
            data = data.get("monitors") or []
        if not isinstance(data, list) or not data:
            return None
        chosen = next((item for item in data if item.get("focused")), data[0])
        try:
            scale = float(chosen.get("scale") or 1) or 1.0
            width = int(round(float(chosen["width"]) / scale))
            height = int(round(float(chosen["height"]) / scale))
        except (KeyError, TypeError, ValueError):
            return None
        if width < 1 or height < 1:
            return None
        return (width, height)

    def _screen_size(self):
        now = time.monotonic()
        if self._screen[0] > 0 and now - self._screen_at < 2.0:
            return self._screen
        size = self._hypr_screen()
        if size is None and self._mode_w > 0 and self.scale:
            scale = max(1, int(self.scale))
            size = (max(1, self._mode_w // scale), max(1, self._mode_h // scale))
        if size is None:
            size = self._screen if self._screen[0] > 0 else (1280, 800)
        self._screen = size
        self._screen_at = now
        return size

    def _present(self, pres: dict, pointer_box) -> None:
        if self.display is None:
            self._connect()
        self._grab_pointer()
        self._ensure_pool()
        self._apply_place(pres)
        scale = max(1, int(self.scale))
        buf_w = int(pres["w"]) * scale
        buf_h = int(pres["h"]) * scale
        stride = buf_w * 4
        if stride * buf_h > self._max_slot:
            raise RuntimeError(f"frame {buf_w}x{buf_h} exceeds the shm pool")
        index = self._acquire(buf_w, buf_h)
        if index is None:
            return
        paint(
            self.model,
            self._mapped,
            buf_w,
            buf_h,
            stride,
            scale,
            pointer_box,
            index * self._max_slot,
        )
        self._set_input(pres["input"])
        self._marshal(self.wl_surface, 1, None, 0, [self._p(self._buffers[index]), self._i(0), self._i(0)])
        self._marshal(self.wl_surface, 9, None, 0, [self._i(0), self._i(0), self._i(buf_w), self._i(buf_h)])
        self._marshal(self.wl_surface, 6, None, 0, [])
        self._flush()

    def _apply_place(self, pres: dict) -> None:
        width = int(pres["w"])
        height = int(pres["h"])
        if pres.get("anchor") == "top":
            anchor = ANCHOR_TOP
            margins = (0, 0, 0, 0)
        else:
            anchor = ANCHOR_TOP | ANCHOR_LEFT
            margins = (int(pres["y"]), 0, 0, int(pres["x"]))
        self._layer_xy = (int(pres["x"]), int(pres["y"]))
        place = (width, height, anchor, margins)
        if self.layer is None:
            self._create_layer(width, height, anchor, margins)
            self._place = place
            self._logical = (width, height)
            return
        if place == self._place:
            return
        self._marshal(self.layer, 0, None, 0, [self._u(width), self._u(height)])
        self._marshal(self.layer, 1, None, 0, [self._u(anchor)])
        top, right, bottom, left = margins
        self._marshal(
            self.layer,
            3,
            None,
            0,
            [self._i(top), self._i(right), self._i(bottom), self._i(left)],
        )
        size_changed = (width, height) != self._logical
        self._place = place
        self._logical = (width, height)
        if size_changed:
            self._marshal(self.wl_surface, 6, None, 0, [])
            self._check(self._lib.wl_display_roundtrip(self.display), "resize roundtrip")
            self._ack()

    def _create_layer(self, width: int, height: int, anchor: int, margins) -> None:
        version = int(self._lib.wl_proxy_get_version(self.compositor))
        self.wl_surface = self._marshal(self.compositor, 0, self.surface_iface, version, [self._p(None)])
        if not self.wl_surface:
            raise RuntimeError("create_surface failed")
        self.layer = self._marshal(
            self.layer_shell,
            0,
            self.lsurf_iface,
            self.layer_shell_version,
            [
                self._p(None),
                self._p(self.wl_surface),
                self._p(self.output),
                self._u(3),
                self._p(ctypes.addressof(self._ns_buf)),
            ],
        )
        if not self.layer:
            raise RuntimeError("get_layer_surface failed")
        self._listen_layer()
        self._marshal(self.layer, 0, None, 0, [self._u(width), self._u(height)])
        self._marshal(self.layer, 1, None, 0, [self._u(anchor)])
        self._marshal(self.layer, 2, None, 0, [self._i(-1)])
        top, right, bottom, left = margins
        self._marshal(
            self.layer,
            3,
            None,
            0,
            [self._i(top), self._i(right), self._i(bottom), self._i(left)],
        )
        self._marshal(self.layer, 4, None, 0, [self._u(0)])
        scale = max(1, int(self.scale))
        self._marshal(self.wl_surface, 8, None, 0, [self._i(scale)])
        self._scale_sent = scale
        self._marshal(self.wl_surface, 6, None, 0, [])
        self._check(self._lib.wl_display_roundtrip(self.display), "configure roundtrip")
        if self.serial is None:
            raise RuntimeError("pill configure missing")
        self._ack()
        self._live = True

    def _ack(self) -> None:
        if self.layer is None or self.serial is None:
            return
        if self._acked_serial == self.serial:
            return
        self._marshal(self.layer, 6, None, 0, [self._u(int(self.serial))])
        self._acked_serial = self.serial

    def _set_input(self, rect) -> None:
        if not rect or len(rect) != 4:
            return
        box = tuple(int(v) for v in rect)
        if box[2] < 1 or box[3] < 1 or box == self._input_sent:
            return
        version = int(self._lib.wl_proxy_get_version(self.compositor))
        region = self._marshal(self.compositor, 1, self.region_iface, version, [self._p(None)])
        if not region:
            raise RuntimeError("create_region failed")
        x, y, w, h = box
        self._marshal(region, 1, None, 0, [self._i(x), self._i(y), self._i(w), self._i(h)])
        self._marshal(self.wl_surface, 5, None, 0, [self._p(region)])
        old = self.region
        self.region = region
        self._input_sent = box
        if old:
            self._marshal(old, 0, None, 0, [], flags=1)

    def _ensure_pool(self) -> None:
        scale = max(1, int(self.scale))
        stride = POOL_LOGICAL_W * scale * 4
        slot = stride * (POOL_LOGICAL_H * scale)
        if self.pool is not None and self._max_slot == slot:
            return
        if self.pool is not None:
            self._destroy_buffers()
            self._destroy_proxy("pool", 1)
            self._release_memory()
        total = slot * 2
        fd = os.memfd_create("whisper-pill")
        try:
            os.ftruncate(fd, total)
            mapped = mmap.mmap(fd, total, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        except Exception:
            os.close(fd)
            raise
        self._fd = fd
        self._mapped = mapped
        self.pool = self._marshal(
            self.shm,
            0,
            self.shm_pool_iface,
            1,
            [self._p(None), self._i(fd), self._i(total)],
        )
        if not self.pool:
            raise RuntimeError("create_pool failed")
        self._max_slot = slot
        self._stride = stride

    def _acquire(self, buf_w: int, buf_h: int):
        for index in (0, 1):
            if not self._free[index]:
                continue
            stale = (
                index >= len(self._buffers)
                or self._buffers[index] is None
                or self._buffer_size[index] != (buf_w, buf_h)
            )
            if stale:
                self._make_buffer(index, buf_w, buf_h)
            self._free[index] = False
            return index
        return None

    def _make_buffer(self, index: int, buf_w: int, buf_h: int) -> None:
        while len(self._buffers) <= index:
            self._buffers.append(None)
        while len(self._buffer_keep) <= index:
            self._buffer_keep.append(None)
        while len(self._buffer_size) <= index:
            self._buffer_size.append((0, 0))
        old = self._buffers[index]
        if old:
            self._marshal(old, 0, None, 0, [], flags=1)
            self._buffers[index] = None
        stride = buf_w * 4
        proxy = self._marshal(
            self.pool,
            0,
            self.buffer_iface,
            1,
            [
                self._p(None),
                self._i(index * self._max_slot),
                self._i(buf_w),
                self._i(buf_h),
                self._i(stride),
                self._u(0),
            ],
        )
        if not proxy:
            raise RuntimeError("create_buffer failed")
        self._buffers[index] = proxy
        self._buffer_size[index] = (buf_w, buf_h)
        self._listen_buffer(proxy, index)

    def _listen_buffer(self, proxy, index: int) -> None:
        release_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)

        def on_release(_data, _buffer, slot=index):
            if 0 <= slot < len(self._free):
                self._free[slot] = True

        callback = release_t(on_release)

        class Listener(ctypes.Structure):
            _fields_ = [("release", ctypes.c_void_p)]

        listener = Listener(ctypes.cast(callback, ctypes.c_void_p).value)
        self._buffer_keep[index] = (callback, listener)
        self._check(
            self._lib.wl_proxy_add_listener(proxy, ctypes.addressof(listener), None),
            "buffer listener",
        )

    def _destroy_buffers(self) -> None:
        if self.display is not None and self._lib is not None:
            for proxy in self._buffers:
                if proxy:
                    self._marshal(proxy, 0, None, 0, [], flags=1)
        self._buffers = []
        self._buffer_keep = []
        self._buffer_size = [(0, 0), (0, 0)]
        self._free = [True, True]

    def _listen_seat(self) -> None:
        cap_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32)
        name_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p)

        def on_caps(_data, _seat, caps):
            self._seat_caps = int(caps)
            if self._seat_caps & 1:
                self._grab_pointer()

        def on_name(_data, _seat, _name):
            return None

        callbacks = (cap_t(on_caps), name_t(on_name))
        self._callbacks.extend(callbacks)

        class Listener(ctypes.Structure):
            _fields_ = [("caps", ctypes.c_void_p), ("name", ctypes.c_void_p)]

        listener = Listener(*(ctypes.cast(cb, ctypes.c_void_p).value for cb in callbacks))
        self._keep.append(listener)
        self._check(
            self._lib.wl_proxy_add_listener(self.seat, ctypes.addressof(listener), None),
            "seat listener",
        )

    def _grab_pointer(self) -> None:
        if self.pointer is not None or self.seat is None:
            return
        if not (self._seat_caps & 1):
            return
        self.pointer = self._marshal(
            self.seat,
            0,
            self.pointer_iface,
            self.seat_version,
            [self._p(None)],
        )
        if not self.pointer:
            raise RuntimeError("get_pointer failed")
        self._listen_pointer()

    def _drag_origin(self):
        if self._layer_xy is not None:
            return self._layer_xy
        if self.model._press_origin is not None:
            return self.model._press_origin
        return self.model._card_top_left()

    def _pointer_motion(self, local) -> None:
        """Surface-local move. A held card updates before this returns. No Hyprland socket."""
        self._ptr_local = (float(local[0]), float(local[1]))
        if self._events:
            pending = self._events
            self._events = []
            self.model.buttons(pending, time.monotonic())
        if self.model._press_kind != "card":
            return
        global_pos = drag_global(self._drag_origin(), self._ptr_local)
        self._motion_global = global_pos
        self.model.pointer(self._ptr_local, global_pos, time.monotonic())

    def _listen_pointer(self) -> None:
        enter_t = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32
        )
        leave_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p)
        motion_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32)
        button_t = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32
        )
        axis_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32)
        frame_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)
        source_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32)
        stop_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32)
        discrete_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32)

        def on_enter(_data, _pointer, _serial, _surface, x, y):
            self._ptr_local = (x / 256.0, y / 256.0)

        def on_leave(_data, _pointer, _serial, _surface):
            self._ptr_local = None

        def on_motion(_data, _pointer, _time, x, y):
            self._pointer_motion((x / 256.0, y / 256.0))

        def on_button(_data, _pointer, _serial, _time, button, state):
            if int(button) != BTN_LEFT:
                return
            local = self._ptr_local
            pressed = int(state) == 1
            if pressed:
                self._motion_global = None
            global_pos = None
            if local is not None and self._layer_xy is not None:
                global_pos = drag_global(self._layer_xy, local)
            if global_pos is None:
                global_pos = self._read_cursor()
            self._events.append((pressed, local, global_pos))

        def on_ignore(*_args):
            return None

        callbacks = (
            enter_t(on_enter),
            leave_t(on_leave),
            motion_t(on_motion),
            button_t(on_button),
            axis_t(on_ignore),
            frame_t(on_ignore),
            source_t(on_ignore),
            stop_t(on_ignore),
            discrete_t(on_ignore),
        )
        self._callbacks.extend(callbacks)

        class Listener(ctypes.Structure):
            _fields_ = [(f"f{i}", ctypes.c_void_p) for i in range(9)]

        listener = Listener(*(ctypes.cast(cb, ctypes.c_void_p).value for cb in callbacks))
        self._keep.append(listener)
        self._check(
            self._lib.wl_proxy_add_listener(self.pointer, ctypes.addressof(listener), None),
            "pointer listener",
        )

    def _listen_layer(self) -> None:
        conf_t = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32
        )
        closed_t = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)

        def on_configure(_data, _surface, serial, _width, _height):
            self.serial = int(serial)
            if self._live:
                self._ack()

        def on_closed(_data, _surface):
            self._closed = True

        callbacks = (conf_t(on_configure), closed_t(on_closed))

        class Listener(ctypes.Structure):
            _fields_ = [("a", ctypes.c_void_p), ("b", ctypes.c_void_p)]

        listener = Listener(*(ctypes.cast(cb, ctypes.c_void_p).value for cb in callbacks))
        self._layer_keep = [callbacks, listener]
        self._check(
            self._lib.wl_proxy_add_listener(self.layer, ctypes.addressof(listener), None),
            "layer listener",
        )

    def _destroy_proxy(self, attr: str, opcode: int) -> None:
        proxy = getattr(self, attr)
        if not proxy or self.display is None or self._lib is None:
            setattr(self, attr, None)
            return
        setattr(self, attr, None)
        self._marshal(proxy, opcode, None, 0, [], flags=1)

    def _release_memory(self) -> None:
        mapped = self._mapped
        self._mapped = None
        if mapped is not None:
            mapped.close()
        fd = self._fd
        self._fd = None
        if fd is not None:
            os.close(fd)

    def shutdown(self) -> None:
        self.hide()
        self.disconnect()


def run_tray() -> int:
    if os.environ.get("WHISPER_CHECK") == "1":
        print("check tried to open the tray", file=sys.stderr)
        return 1
    if not linux_aarch64():
        print("the tray runs on Omarchy", file=sys.stderr)
        return 1
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QAction, QIcon
        from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
    except ImportError:
        print("PySide6 is not installed", file=sys.stderr)
        return 1
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    try:
        idle_path, recording_path = install_launcher_icons()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    idle_icon = QIcon(str(idle_path))
    recording_icon = QIcon(str(recording_path))
    if idle_icon.isNull() or recording_icon.isNull():
        print("tray icon png failed to load", file=sys.stderr)
        return 1
    tray = QSystemTrayIcon(idle_icon)
    tray.setToolTip("Whisper")
    menu = QMenu()
    chord = QAction("Hold Right Option", menu)
    chord.setEnabled(False)
    quit_action = QAction("Quit", menu)
    quit_action.triggered.connect(app.quit)
    menu.addAction(chord)
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    pill = _RecordingPill()
    app.aboutToQuit.connect(pill.shutdown)
    shown = {"recording": None}

    def poll() -> None:
        recording, take = frame_flags()
        if shown["recording"] != take:
            shown["recording"] = take
            tray.setIcon(recording_icon if take else idle_icon)
        pill.frame(recording, take)

    timer = QTimer()
    timer.timeout.connect(poll)
    timer.start(16)
    poll()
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
    parser.add_argument("--take", default="")
    parser.add_argument("command", nargs="?", choices=("toggle", "hold-start", "hold-stop", "cancel"))
    args = parser.parse_args(argv)
    if args.meeting:
        print("meeting mode is not in this build", file=sys.stderr)
        return 2
    if args.check:
        return run_check()
    if args.record:
        return run_record(args.take or "")
    if args.command == "toggle":
        return cmd_toggle()
    if args.command == "hold-start":
        return cmd_hold_start()
    if args.command == "hold-stop":
        return cmd_hold_stop()
    if args.command == "cancel":
        return cmd_cancel()
    return run_tray()


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(130)
