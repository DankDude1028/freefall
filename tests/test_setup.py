"""First run on a new PC, including the ways a download goes wrong."""

from __future__ import annotations

import hashlib
import io
import socket
import threading
import time
import zipfile

import httpx
import pytest

from freefall import setup
from freefall.llm import launcher
from freefall.setup import Fetcher, Gpu, Item, SetupError


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
    return tmp_path


class Host:
    """A file host that can misbehave on request."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.asked: list[str | None] = []
        self.faults: list[str] = []
        self.ranges = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request.headers.get("Range"))
        data = self.files[request.url.path.strip("/")]
        fault = self.faults.pop(0) if self.faults else ""
        if fault == "offline":
            raise httpx.ConnectError("no network")
        if fault == "busy":
            return httpx.Response(503)
        if fault == "gone":
            return httpx.Response(404)
        if fault == "damaged":
            return httpx.Response(200, content=b"\0" * len(data))
        start = int(request.headers["Range"][6:-1]) if "Range" in request.headers and self.ranges else 0
        body = data[start:]
        if fault == "drops":
            def cut():
                yield body[: len(body) // 2]
                raise httpx.ReadError("connection reset")
            return httpx.Response(206 if start else 200, content=cut())
        return httpx.Response(206 if start else 200, content=body)


def item(name: str, data: bytes, unpack: bool = False) -> Item:
    return Item("the model", name, f"https://files.test/{name}", len(data), hashlib.sha256(data).hexdigest(),
                setup.models_dir() / "m", unpack)


def fetch(host: Host, items: list[Item], **kw) -> Fetcher:
    return Fetcher(items, client=httpx.Client(transport=httpx.MockTransport(host)), **kw)


DATA = bytes(range(256)) * 20000


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(threading.Event, "wait", lambda self, timeout=None: self.is_set())


def test_everything_arrives_and_progress_reaches_the_end():
    host, seen = Host({"a": DATA, "b": DATA[:999]}), []
    a, b = item("a", DATA), item("b", DATA[:999])
    assert fetch(host, [a, b], on_progress=seen.append).run()
    assert a.path.read_bytes() == DATA and b.present and not a.part.exists()
    assert seen[-1].done == seen[-1].total == len(DATA) + 999
    assert [p.done for p in seen] == sorted(p.done for p in seen)


def test_a_dropped_connection_carries_on_from_where_it_was():
    host = Host({"a": DATA})
    host.faults = ["drops", "offline", "busy"]
    a = item("a", DATA)
    assert fetch(host, [a]).run()
    assert a.path.read_bytes() == DATA
    assert host.asked[0] is None and host.asked[-1] == f"bytes={2 << 20}-"  # whole megabytes are kept


def test_next_launch_carries_on_and_skips_what_is_done():
    a, b = item("a", DATA), item("b", DATA)
    a.folder.mkdir(parents=True)
    a.path.write_bytes(DATA)
    b.part.write_bytes(DATA[:1000])
    host = Host({"a": DATA, "b": DATA})
    assert fetch(host, [a, b]).run()
    assert host.asked == ["bytes=1000-"] and b.path.read_bytes() == DATA


def test_a_host_that_ignores_resume_starts_over_cleanly():
    host = Host({"a": DATA})
    host.ranges = False
    a = item("a", DATA)
    a.folder.mkdir(parents=True)
    a.part.write_bytes(DATA[:1000])
    assert fetch(host, [a]).run() and a.path.read_bytes() == DATA


def test_a_damaged_file_is_never_used():
    host = Host({"a": DATA})
    host.faults = ["damaged"]
    a = item("a", DATA)
    assert fetch(host, [a]).run() and a.path.read_bytes() == DATA  # fetched once more
    host.faults = ["damaged", "damaged"]
    b = item("b", DATA)
    host.files["b"] = DATA
    with pytest.raises(SetupError, match="damaged"):
        fetch(host, [b]).run()
    assert not b.present


def test_offline_too_long_says_so_and_keeps_what_arrived():
    host = Host({"a": DATA})
    host.faults = ["drops"] + ["offline"] * 50
    a = item("a", DATA)
    with pytest.raises(SetupError, match="connection was lost"):
        fetch(host, [a], retry_for=0.0).run()
    assert a.part.stat().st_size == 2 << 20


def test_pausing_keeps_what_arrived():
    host, a = Host({"a": DATA}), item("a", DATA)
    f = fetch(host, [a])
    f.on_progress = lambda p: f.stop()
    f._tell = lambda *a, **k: f.stop()
    assert f.run() is False
    assert not a.present and 0 < a.part.stat().st_size < len(DATA)
    assert fetch(host, [a]).run() and a.path.read_bytes() == DATA


def test_a_full_drive_is_caught_before_downloading(monkeypatch):
    host, a = Host({"a": DATA}), item("a", DATA)
    monkeypatch.setattr(setup, "free_space", lambda folder: 1000)
    with pytest.raises(SetupError, match="Not enough space"):
        fetch(host, [a]).run()
    assert host.asked == []


def test_a_missing_file_does_not_retry_forever():
    host, a = Host({"a": DATA}), item("a", DATA)
    host.faults = ["gone"]
    with pytest.raises(SetupError, match="isn't available"):
        fetch(host, [a]).run()


def zipped(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_engine_is_unpacked_and_its_zip_removed():
    data = zipped({"llama-server.exe": b"MZ", "ggml.dll": b"x"})
    e = item("e.zip", data, unpack=True)
    assert fetch(Host({"e.zip": data}), [e]).run()
    assert (e.folder / "llama-server.exe").read_bytes() == b"MZ" and e.present and not e.part.exists()


def test_a_zip_cannot_write_outside_its_folder(home):
    data = zipped({"../../../evil.exe": b"MZ"})
    e = item("e.zip", data, unpack=True)
    with pytest.raises(SetupError):
        fetch(Host({"e.zip": data}), [e]).run()
    assert not list(home.rglob("evil.exe"))


# ---------- what a PC needs


NVIDIA = Gpu("NVIDIA GeForce RTX 4070 Ti", 12 * setup.GB, True, 621.47)


def test_a_new_pc_needs_everything_and_gets_the_engine_for_its_card():
    items = setup.missing(False, False, False, NVIDIA)
    assert {i.what for i in items} == {"the engine", "the model", "voice"}
    assert any("cuda-12.4" in i.name for i in items)
    old_driver = Gpu("NVIDIA GeForce GTX 1080", 8 * setup.GB, True, 460.0)
    amd = Gpu("AMD Radeon RX 7800 XT", 16 * setup.GB, False)
    for card in (old_driver, amd, None):
        engine = [i for i in setup.missing(False, True, True, card)]
        assert len(engine) == 1 and "vulkan" in engine[0].name


def test_every_file_is_pinned():
    for i in setup.missing(False, False, False, NVIDIA) + setup.engine_items(False):
        assert i.url.startswith("https://") and "/main/" not in i.url and "latest" not in i.url
        assert len(i.sha256) == 64 or i.size < 3_000_000


def test_driver_version_and_card_wording():
    assert setup._nvidia_driver("32.0.16.2147") == 621.47
    assert setup.card_verdict(NVIDIA) == (True, "GeForce RTX 4070 Ti, 12 GB")
    assert not setup.card_verdict(Gpu("NVIDIA GeForce RTX 2060", 6 * setup.GB, True))[0]
    assert not setup.card_verdict(None)[0]


def test_built_in_graphics_borrow_memory_and_say_so(monkeypatch):
    for name in ("AMD Radeon(TM) 680M", "AMD Radeon 780M Graphics", "AMD Radeon(TM) Graphics", "Intel(R) Iris(R) Xe Graphics",
                 "Intel(R) UHD Graphics 770", "Intel(R) Arc(TM) 140V GPU"):
        assert setup._built_in(name), name
    for name in ("AMD Radeon RX 7800 XT", "AMD Radeon RX 6800M", "AMD Radeon RX 7600M XT", "NVIDIA GeForce RTX 4070 Ti",
                 "Intel(R) Arc(TM) A770 Graphics", "Intel(R) Arc(TM) B580 Graphics", "Parsec Virtual Display Adapter"):
        assert not setup._built_in(name), name
    laptop = Gpu("AMD Radeon(TM) 680M", 8 * setup.GB, False, shared=True)
    monkeypatch.setattr(setup, "_pc_memory", lambda: 16 * setup.GB)
    assert setup.card_verdict(laptop) == (False, "AMD Radeon 680M, built in. Freefall works, but slower than on a separate card.")
    assert "vulkan" in setup.missing(False, True, True, laptop)[0].name


def test_the_engine_can_find_microsofts_files_on_a_clean_pc():
    folder = launcher._runtime_folder()
    for dll in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        assert (launcher.Path(folder) / dll).exists()


def test_voice_falls_back_when_the_card_fails_on_real_sound(monkeypatch):
    import faster_whisper

    from freefall.config import VoiceConfig
    from freefall.voice import stt

    class Model:
        def __init__(self, name, device, **kw):
            self.device = device

        def transcribe(self, audio, **kw):
            if self.device == "cuda":
                raise RuntimeError("cublas64_12.dll is not found")
            return iter(()), None

    monkeypatch.setattr(faster_whisper, "WhisperModel", Model)
    monkeypatch.setattr(stt, "voice_on_disk", lambda cfg: True)
    s = stt.LocalSTT(VoiceConfig(device="cuda"))
    assert s.warm_up()[0] and s.device_used == "cpu" and s.ready


def test_nothing_installed_is_reported_as_nothing(home):
    assert not launcher.has_model("gemma-4-e4b") and not launcher.has_fast_engine()
    assert launcher.find_best_local_gguf() is None and launcher.list_local_gguf_models() == []


def test_a_half_finished_download_does_not_count_as_a_model():
    model = setup.model_items()[-1]
    model.folder.mkdir(parents=True)
    model.part.write_bytes(b"half")
    assert not launcher.has_model("gemma-4-e4b")
    model.path.write_bytes(b"whole")
    assert launcher.has_model("gemma-4-e4b") and not launcher.has_model("qwen3.5-4b")


def test_half_an_engine_is_not_used():
    runtime, engine = setup.engine_items(True)
    engine.folder.mkdir(parents=True)
    (engine.folder / "llama-server.exe").write_bytes(b"MZ")
    engine.receipt.write_text("x")
    assert launcher.own_engine() is None
    runtime.receipt.write_text("x")
    assert launcher.own_engine() == engine.folder / "llama-server.exe"


def test_lm_studio_versions_compare_as_numbers(home):
    base = home / ".lmstudio" / "extensions" / "backends"
    for v in ("2.90.0", "2.100.0", "2.9.1"):
        d = base / f"llama.cpp-win-x86_64-nvidia-cuda12-avx2-{v}"
        d.mkdir(parents=True)
        (d / "llama-server.exe").write_bytes(b"MZ")
    assert "2.100.0" in str(launcher.find_cuda_llama_server()[0])


def test_a_busy_port_is_stepped_around():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert not launcher.port_is_free(port)
        backend = launcher.ManagedBackend(port=port)
        assert backend._settle_on_port() is False and backend._port != port


def test_someone_elses_server_is_never_stopped():
    backend = launcher.ManagedBackend()
    backend._adopt()  # no record of us having started it
    assert backend._adopted_pid == 0


@pytest.mark.asyncio
async def test_missing_model_is_explained_in_plain_words(monkeypatch):
    from freefall.config import LLMConfig
    from freefall.llm import client as c

    llm = c.LocalLLMClient(LLMConfig(backend="llama", model="gemma-4-e4b"))

    async def none():
        raise httpx.ConnectError("refused")

    async def refuse(*a, **k):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(llm, "list_models", none)
    monkeypatch.setattr(llm._client, "get", refuse)
    monkeypatch.setattr(llm._managed_backend, "_settle_on_port", lambda: False)
    with pytest.raises(c.ModelUnavailable, match="isn't on this PC yet"):
        await llm.ensure_ready()


@pytest.mark.asyncio
async def test_two_requests_at_once_start_one_server(monkeypatch):
    import asyncio

    from freefall.config import LLMConfig
    from freefall.llm import client as c

    llm, starts = c.LocalLLMClient(LLMConfig()), []

    async def connect():
        starts.append(1)
        await asyncio.sleep(0.02)
        llm._active_model = c.ModelInfo("gemma", True, "")
        return llm._active_model

    monkeypatch.setattr(llm, "_connect", connect)
    await asyncio.gather(llm.ensure_ready(), llm.ensure_ready())
    assert starts == [1]


# ---------- the window


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from freefall.ui.setup_window import SetupWindow

    app = QApplication.instance() or QApplication([])
    calls: list[str] = []
    w = SetupWindow(
        on_ready_to_load=lambda: calls.append("load"), on_done=lambda: calls.append("done"),
        on_quit=lambda: calls.append("quit"), on_skip=lambda: calls.append("skip"), on_sign_in=lambda on: False,
    )
    w.calls, w.app = calls, app
    yield w
    w.phase = "closed"
    w.deleteLater()


def test_nothing_downloads_before_the_person_agrees(window):
    window.show_start(setup.missing(False, False, False, NVIDIA), NVIDIA)
    assert window._fetcher is None and window._first.text() == "Download 6.1 GB"


def test_a_full_drive_disables_the_download(window, monkeypatch):
    monkeypatch.setattr(setup, "free_space", lambda f: 10**9)
    window.show_start(setup.missing(False, False, False, NVIDIA), NVIDIA)
    assert not window._first.isEnabled() and "needs" in window._space[1].text()


def test_download_then_load_then_ready(window, monkeypatch):
    a = item("a", DATA)
    client = httpx.Client(transport=httpx.MockTransport(Host({"a": DATA})))
    real = setup.Fetcher
    monkeypatch.setattr(setup, "Fetcher", lambda items, on_progress: real(items, on_progress=on_progress, client=client))
    window.show_start([a], NVIDIA)
    window._first_do()
    end = time.time() + 5
    while window.phase == "fetch" and time.time() < end:
        window.app.processEvents()
        time.sleep(0.01)
    assert window.phase == "load" and window.calls == ["load"] and a.present
    window.show_ready()
    window.tried("open")
    window._first_do()
    assert window.calls == ["load", "done"]


def test_a_failed_download_offers_another_go(window, monkeypatch):
    class Broken:
        def __init__(self, *a, **k): pass
        def stop(self): pass
        def run(self): raise SetupError("The connection was lost.")

    monkeypatch.setattr(setup, "Fetcher", Broken)
    window.show_start([item("a", DATA)], NVIDIA)
    window._first_do()
    end = time.time() + 5
    while window.phase == "fetch" and time.time() < end:
        window.app.processEvents()
        time.sleep(0.01)
    assert window.phase == "problem" and window._first.text() == "Try again"
    assert window._body.text() == "The connection was lost."


def test_closing_means_what_the_moment_suggests(window):
    window.show_start(setup.voice_items(), NVIDIA, only_voice=True)
    window.close()
    assert window.calls == ["skip"]
    window.show_ready()
    window.show()
    window.close()
    assert window.calls == ["skip", "done"]
    window.show_start(setup.model_items(), NVIDIA)
    window.show()
    window.close()
    assert window.calls[-1] == "quit"


def test_a_refused_sign_in_switch_goes_back(window):
    window.show_ready()
    window.sign_in.click()
    assert not window.sign_in.isChecked()
