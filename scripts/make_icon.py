"""Generate a crisp multi-resolution Windows .ico for Freefall."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def build_icon(out_path: Path) -> None:
    # Render at 1024x1024 and downsample with LANCZOS for razor-sharp edges
    size = 1024
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark obsidian squircle background with electric cyan rim
    pad = 48
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=220,
        fill=(11, 16, 28, 255),
        outline=(56, 189, 248, 255),
        width=28,
    )

    # Subtle inner radial-style accent ring
    draw.rounded_rectangle(
        [pad + 34, pad + 34, size - pad - 34, size - pad - 34],
        radius=190,
        outline=(16, 245, 160, 95),
        width=10,
    )

    # Sleek downward-swooping skydiver/cursor chevron wings (cyan + emerald)
    # Upper wing (electric cyan)
    draw.polygon(
        [
            (225, 295),
            (512, 485),
            (799, 295),
            (799, 410),
            (512, 605),
            (225, 410),
        ],
        fill=(56, 189, 248, 255),
    )

    # Lower speed chevron / precision tip (neon emerald-mint)
    draw.polygon(
        [
            (305, 535),
            (512, 675),
            (719, 535),
            (719, 635),
            (512, 795),
            (305, 635),
        ],
        fill=(16, 245, 160, 255),
    )

    # Precision reticle dot at apex
    r = 34
    draw.ellipse([512 - r, 235 - r, 512 + r, 235 + r], fill=(240, 253, 255, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Also save PNG for Qt window icon / README
    img.resize((256, 256), Image.Resampling.LANCZOS).save(out_path.with_suffix(".png"))
    img.save(
        out_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Generated {out_path}")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    build_icon(root / "assets" / "freefall.ico")
