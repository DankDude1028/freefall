"""Everything Freefall needs on a new PC: what is missing, fetching it, and checking it arrived whole.

No interface code here. ui/setup_window.py shows this to the person.
Every file is pinned to one version and checked against its published SHA-256 before it is used.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import time
from typing import Callable
import zipfile

import httpx

GB = 1024**3
MODEL_FOLDER = "gemma-4-E4B-it-GGUF"
VOICE_FOLDER = "whisper-base.en"

_MODEL_URL = "https://huggingface.co/ggml-org/gemma-4-E4B-it-GGUF/resolve/8903cb408c7df39cde2ed15fac397e6d7be92951/"
_VOICE_URL = "https://huggingface.co/Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/"
_ENGINE_TAG = "b13714"
_ENGINE_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{_ENGINE_TAG}/"
_CUDA_MIN_DRIVER = 551.61  # oldest NVIDIA driver that runs CUDA 12.4


def data_dir() -> Path:
    return Path.home() / ".freefall"


def models_dir() -> Path:
    return data_dir() / "models"


def engine_dir() -> Path:
    return data_dir() / "engine"


@dataclass(frozen=True, slots=True)
class Item:
    what: str  # shown to the person: "the model"
    name: str
    url: str
    size: int
    sha256: str  # empty when the publisher lists no SHA-256 (three small text files)
    folder: Path
    unpack: bool = False  # a zip whose contents go into folder

    @property
    def path(self) -> Path:
        return self.folder / self.name

    @property
    def part(self) -> Path:
        return self.folder / (self.name + ".part")

    @property
    def receipt(self) -> Path:
        return self.folder / (self.name + ".done")

    @property
    def present(self) -> bool:
        if self.unpack:
            return self.receipt.exists()
        return self.path.exists() and self.path.stat().st_size == self.size


def model_items() -> list[Item]:
    folder = models_dir() / MODEL_FOLDER
    return [
        Item("the model", name, _MODEL_URL + name, size, sha, folder)
        for name, size, sha in (
            ("mtp-gemma-4-E4B-it-Q4_0.gguf", 59678240, "d19a11e4fd5019967d9296f77f4d3e139c8903909f70c3a9cf009c9af4b9b88d"),
            ("mmproj-gemma-4-E4B-it-Q8_0.gguf", 559874848, "9257f21a0f5358204b4a612cff83fad2e56412f4f607f0049331ce60c0cf9d34"),
            # Last, so the model only counts as present once its helpers are too.
            ("gemma-4-E4B-it-Q4_0.gguf", 4590807392, "a555b900214b477d8880e7832e0b8925e139b0159640036b09fe472b6f2097f2"),
        )
    ]


def voice_items() -> list[Item]:
    folder = models_dir() / VOICE_FOLDER
    return [
        Item("voice", name, _VOICE_URL + name, size, sha, folder)
        for name, size, sha in (
            ("config.json", 2227, ""),
            ("tokenizer.json", 2128466, ""),
            ("vocabulary.txt", 422309, ""),
            ("model.bin", 145216508, "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef"),
        )
    ]


def engine_items(cuda: bool) -> list[Item]:
    if cuda:
        folder = engine_dir() / f"{_ENGINE_TAG}-cuda"
        files = (
            ("cudart-llama-bin-win-cuda-12.4-x64.zip", 391443627, "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6"),
            (f"llama-{_ENGINE_TAG}-bin-win-cuda-12.4-x64.zip", 392403282, "e1415682879604436db9d98d55c31cebdee583984ac8df78627121e0bf87848a"),
        )
    else:
        folder = engine_dir() / f"{_ENGINE_TAG}-vulkan"
        files = (
            (f"llama-{_ENGINE_TAG}-bin-win-vulkan-x64.zip", 31191817, "30a96b8e4fdcbe33ad5b5b9fb23be2562c5d8f5371afb90e4247ec4ebe0d58e1"),
        )
    return [Item("the engine", n, _ENGINE_URL + n, size, sha, folder, unpack=True) for n, size, sha in files]


def voice_folder() -> Path | None:
    """Freefall's own copy of the speech model, when it is complete."""
    items = voice_items()
    return items[0].folder if all(i.present for i in items) else None


# ---------------------------------------------------------------- this PC


@dataclass(frozen=True, slots=True)
class Gpu:
    name: str
    memory: int  # bytes
    nvidia: bool
    driver: float = 0.0
    shared: bool = False  # built into the processor: memory is what it may borrow from the PC

    @property
    def cuda(self) -> bool:
        return self.nvidia and self.driver >= _CUDA_MIN_DRIVER


def _nvidia_driver(version: str) -> float:
    """Windows writes NVIDIA driver 621.47 as 32.0.16.2147."""
    digits = "".join(version.split("."))[-5:]
    return int(digits) / 100 if len(digits) == 5 and digits.isdigit() else 0.0


def _built_in(name: str) -> bool:
    """Radeon 680M, Radeon Graphics, Iris Xe, UHD: these borrow the PC's memory. An RX 6800M does not."""
    low = re.sub(r"\((?:tm|r)\)", "", name.lower())
    if "radeon" in low:
        return " rx " not in f" {low} " and bool(re.search(r"\b\d{3}m\b|graphics\b|vega \d{1,2}\b", low))
    return "intel" in low and not re.search(r"arc\s+(?:pro\s+)?[ab]\d{2,3}", low)


def _pc_memory() -> int:
    import psutil

    return int(psutil.virtual_memory().total)


def find_gpu() -> Gpu | None:
    """The graphics card with the most memory of its own, read from the registry (no tools needed)."""
    try:
        import winreg
    except ImportError:
        return None
    root = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    found: list[Gpu] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as key:
            for n in range(64):
                try:
                    with winreg.OpenKey(key, f"{n:04d}") as card:
                        name = str(winreg.QueryValueEx(card, "DriverDesc")[0])
                        try:
                            memory = winreg.QueryValueEx(card, "HardwareInformation.qwMemorySize")[0]
                        except OSError:
                            if not _built_in(name):
                                continue  # a virtual display, not a graphics card
                            memory = 0
                        if isinstance(memory, bytes):
                            memory = int.from_bytes(memory, "little")
                        version = str(winreg.QueryValueEx(card, "DriverVersion")[0])
                except OSError:
                    continue
                nvidia, shared = "nvidia" in name.lower(), _built_in(name)
                if shared:  # Windows lets it use up to half of the PC's memory on top of its own slice
                    memory = int(memory) + _pc_memory() // 2
                found.append(Gpu(name, int(memory), nvidia, _nvidia_driver(version) if nvidia else 0.0, shared))
    except OSError:
        return None
    # A real card with room for the model beats a built-in one that borrows more.
    return max(found, key=lambda g: (not g.shared and g.memory >= 5.5 * GB, g.memory), default=None)


def card_verdict(gpu: Gpu | None) -> tuple[bool, str]:
    """(good enough, what to tell the person)."""
    if gpu is None or gpu.memory < 1 * GB:
        return False, "No graphics card with its own memory. Freefall will run, but slowly."
    size = f"{round(gpu.memory / GB)} GB"
    name = gpu.name.replace("NVIDIA ", "").replace("(TM)", "").replace("(R)", "")
    if gpu.shared:
        if _pc_memory() < 14 * GB:
            return False, f"{name}, built in. This PC has little memory for the model, so expect slow replies."
        return False, f"{name}, built in. Freefall works, but slower than on a separate card."
    if gpu.memory < 7.5 * GB:
        return False, f"{name}, {size}. Freefall works best with 8 GB, so expect slower replies."
    return True, f"{name}, {size}"


def free_space(folder: Path) -> int:
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return shutil.disk_usage(folder).free


# ---------------------------------------------------------------- what is missing


def missing(have_engine: bool, have_model: bool, have_voice: bool, gpu: Gpu | None) -> list[Item]:
    items: list[Item] = []
    if not have_engine:
        items += engine_items(bool(gpu and gpu.cuda))
    if not have_model:
        items += model_items()
    if not have_voice:
        items += voice_items()
    return [i for i in items if not i.present]


def space_needed(items: list[Item]) -> int:
    """Room for what is still to come. Zips need their own size plus about twice that unpacked."""
    total = 0
    for i in items:
        got = i.part.stat().st_size if i.part.exists() else 0
        total += i.size * (3 if i.unpack else 1) - got
    return max(0, total)


# ---------------------------------------------------------------- fetching


class SetupError(Exception):
    """Carries a sentence the person can act on."""


@dataclass(slots=True)
class Progress:
    what: str
    done: int
    total: int
    seconds_left: float | None = None
    waiting: bool = False  # lost the connection, trying again


@dataclass
class Fetcher:
    """Downloads a list of items. Stopping keeps what arrived; the next run carries on from there."""

    items: list[Item]
    on_progress: Callable[[Progress], None] = lambda p: None
    retry_for: float = 90.0  # how long to keep trying after the connection drops
    client: httpx.Client | None = None
    _stop: threading.Event = field(default_factory=threading.Event)

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def run(self) -> bool:
        """True when everything is in place, False when stopped. Raises SetupError otherwise."""
        need, room = space_needed(self.items), free_space(data_dir())
        if need > room:
            raise SetupError(
                f"Not enough space. Freefall needs {size_text(need)} free and this drive has {size_text(room)}."
            )
        self._total = sum(i.size for i in self.items)
        self._before = 0  # bytes in finished items
        self._rate_mark = (time.perf_counter(), None)
        self._rate = 0.0
        self._last_told = 0.0
        own = self.client is None
        client = self.client or httpx.Client(
            follow_redirects=True, timeout=httpx.Timeout(30.0, connect=10.0), headers={"User-Agent": "Freefall"}
        )
        try:
            for n, item in enumerate(self.items):
                if not item.present and not self._fetch(client, item):
                    return False
                self._before += item.size
                after = self.items[n + 1] if n + 1 < len(self.items) else None
                # Count what an earlier run left of the next file, so the amount never goes backwards.
                self._tell(item, after.part.stat().st_size if after and after.part.exists() else 0, force=True)
            return True
        except OSError as exc:
            if getattr(exc, "winerror", 0) in (39, 112) or exc.errno == 28:
                raise SetupError("This drive is full. Free some space, then try again.") from exc
            raise SetupError("Freefall couldn't save the files. Check that your antivirus isn't blocking it.") from exc
        finally:
            if own:
                client.close()

    def _tell(self, item: Item, got: int, force: bool = False, waiting: bool = False) -> None:
        now = time.perf_counter()
        if not force and now - self._last_told < 0.2:
            return
        self._last_told = now
        done = self._before + got
        then, had = self._rate_mark
        if had is None or done < had:
            self._rate_mark = (now, done)
        elif now - then >= 1.0:
            speed = (done - had) / (now - then)
            self._rate = speed if not self._rate else self._rate * 0.8 + speed * 0.2
            self._rate_mark = (now, done)
        left = (self._total - done) / self._rate if self._rate > 1000 else None
        self.on_progress(Progress(item.what, done, self._total, left, waiting))

    def _fetch(self, client: httpx.Client, item: Item) -> bool:
        item.folder.mkdir(parents=True, exist_ok=True)
        for attempt in range(2):
            if not self._download(client, item):
                return False
            if self._whole(item):
                if item.unpack:
                    self._unpack(item)
                else:
                    os.replace(item.part, item.path)
                return True
            item.part.unlink(missing_ok=True)  # damaged on the way: once more from the start
        raise SetupError("A file arrived damaged twice. Try again, or try another network.")

    def _whole(self, item: Item) -> bool:
        if item.part.stat().st_size != item.size:
            return False
        if not item.sha256:
            return True
        digest = hashlib.sha256()
        with open(item.part, "rb") as f:
            while chunk := f.read(4 << 20):
                digest.update(chunk)
        return digest.hexdigest() == item.sha256

    def _download(self, client: httpx.Client, item: Item) -> bool:
        lost_at: float | None = None
        wait = 1.0
        while not self.stopped:
            got = item.part.stat().st_size if item.part.exists() else 0
            if got > item.size:
                item.part.unlink()
                got = 0
            if got == item.size:
                return True
            try:
                headers = {"Range": f"bytes={got}-"} if got else {}
                with client.stream("GET", item.url, headers=headers) as r:
                    if r.status_code in (401, 403, 404, 410, 451):
                        raise SetupError("A file Freefall needs isn't available right now. Try again later.")
                    if r.status_code == 416:
                        item.part.unlink(missing_ok=True)
                        continue
                    r.raise_for_status()
                    if got and r.status_code != 206:
                        got = 0  # the server sent the whole file again
                    with open(item.part, "ab" if got else "wb") as f:
                        for chunk in r.iter_bytes(1 << 20):
                            if self.stopped:
                                return False
                            f.write(chunk)
                            got += len(chunk)
                            lost_at, wait = None, 1.0
                            self._tell(item, got)
                            if got > item.size:
                                break
            except httpx.HTTPError as exc:
                now = time.perf_counter()
                lost_at = lost_at or now
                if now - lost_at > self.retry_for:
                    raise SetupError(
                        "The connection was lost. Check your internet, then try again. What arrived so far is kept."
                    ) from exc
                self._tell(item, got, force=True, waiting=True)
                self._stop.wait(wait)
                wait = min(wait * 2, 15.0)
        return False

    def _unpack(self, item: Item) -> None:
        root = item.folder.resolve()
        try:
            with zipfile.ZipFile(item.part) as z:
                for info in z.infolist():
                    if not (root / info.filename).resolve().is_relative_to(root):
                        raise SetupError("The engine download isn't what it should be, so Freefall didn't use it.")
                z.extractall(root)
        except zipfile.BadZipFile as exc:
            item.part.unlink(missing_ok=True)
            raise SetupError("The engine arrived damaged. Try again.") from exc
        item.receipt.write_text(item.sha256, encoding="utf-8")
        item.part.unlink(missing_ok=True)


def size_text(n: int) -> str:
    if n >= 1e10:
        return f"{n / 1e9:,.0f} GB"
    if n >= 1e9:
        return f"{n / 1e9:.1f} GB"
    return f"{max(1, round(n / 1e6))} MB"


def time_text(seconds: float | None) -> str:
    if seconds is None:
        return ""
    if seconds < 50:
        return "less than a minute left"
    minutes = round(seconds / 60) or 1
    if minutes < 60:
        return f"about {minutes} minute{'s' if minutes != 1 else ''} left"
    hours = round(seconds / 3600) or 1
    return f"about {hours} hour{'s' if hours != 1 else ''} left"


# ---------------------------------------------------------------- open when you sign in

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launch_command() -> str:
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")
    return f'"{quiet if quiet.exists() else exe}" -m freefall.main --quiet'


def opens_at_sign_in() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, "Freefall")[0])
    except (ImportError, OSError):
        return False


def set_open_at_sign_in(on: bool) -> bool:
    """Returns the state it ended up in."""
    try:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if on:
                winreg.SetValueEx(key, "Freefall", 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(key, "Freefall")
                except FileNotFoundError:
                    pass
    except (ImportError, OSError):
        pass
    return opens_at_sign_in()
