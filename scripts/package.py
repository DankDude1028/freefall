"""Make the zip you give to someone: only what Freefall needs to run, none of the research or test files."""

from __future__ import annotations

from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
LEAVE_OUT = re.compile(r"(_bench|arena_runner|shootout|benchmark)\.py$|__pycache__")


def files() -> list[tuple[Path, str]]:
    found = [(ROOT / "installer" / "Install Freefall.cmd", "Install Freefall.cmd")]
    found += [(p, f"installer/{p.name}") for p in sorted((ROOT / "installer").glob("*.ps1"))]
    found += [(ROOT / n, f"app/{n}") for n in ("pyproject.toml", "uv.lock", "config.yaml", "README.md")]
    for folder in ("src/freefall", "assets"):
        for p in sorted((ROOT / folder).rglob("*")):
            rel = p.relative_to(ROOT).as_posix()
            if p.is_file() and not LEAVE_OUT.search(rel):
                found.append((p, f"app/{rel}"))
    return found


def main() -> int:
    version = re.search(r'^version = "(.+?)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / f"Freefall-{version}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    personal = re.compile(rb"[A-Za-z0-9._%+-]+@(gmail|outlook|hotmail|yahoo|icloud)\.com|[\\/]Users[\\/]\w+", re.I)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, name in files():
            data = path.read_bytes()
            if personal.search(data):
                print(f"Stopped: {name} holds an email address or a personal folder path.")
                z.close()
                out.unlink()
                return 1
            if path.suffix in (".cmd", ".ps1"):  # Windows reads these reliably only with Windows line endings
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            z.writestr(f"Freefall/{name}", data)
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
