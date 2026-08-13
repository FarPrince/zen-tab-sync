#!/usr/bin/env python3
"""Regenerate the PNG sizes and .ico from zen-sync-logo.svg.

Requires: pip install cairosvg

    python3 assets/icons/generate.py
"""
import cairosvg
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
SVG = HERE / "zen-sync-logo.svg"

SIZES = [16, 24, 32, 48, 64, 128, 256, 512]
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main():
    for size in SIZES:
        cairosvg.svg2png(url=str(SVG), write_to=str(HERE / f"zen-tab-sync-{size}.png"),
                          output_width=size, output_height=size)

    cairosvg.svg2png(url=str(SVG), write_to=str(HERE / "zen-tab-sync.png"),
                      output_width=512, output_height=512)

    # Render oversized for a crisp .ico, then downscale for each entry.
    oversized_path = HERE / "_ico_source_1024.png"
    cairosvg.svg2png(url=str(SVG), write_to=str(oversized_path), output_width=1024, output_height=1024)
    Image.open(oversized_path).convert("RGBA").save(HERE / "zen-tab-sync.ico", sizes=ICO_SIZES)
    oversized_path.unlink()

    print("Regenerated icons in", HERE)


if __name__ == "__main__":
    main()
