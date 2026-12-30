#!/usr/bin/env python3
"""Zero-API procedural 9:16 (1080x1920) background generator for Otowaves reels."""

from __future__ import annotations

import argparse
import math
import os
import random
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920

PALETTES: list[tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = [
    ((10, 12, 24), (34, 24, 62), (245, 196, 81)),      # Gold wave on deep indigo
    ((14, 15, 18), (68, 34, 22), (255, 170, 64)),      # Warm amber cinema
    ((8, 22, 34), (18, 66, 78), (110, 235, 210)),      # Teal & cyan waves
    ((22, 10, 28), (92, 24, 64), (255, 120, 165)),     # Velvet rose gradient
    ((12, 14, 18), (28, 38, 48), (212, 175, 55)),      # Classic gold & slate
]


def make_gradient(rng: random.Random, c1: tuple[int, int, int], c2: tuple[int, int, int]) -> Image.Image:
    t_y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    t_x = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    angle = rng.uniform(0.0, math.pi)
    mix = np.clip(
        0.5 + 0.5 * (math.cos(angle) * (t_x - 0.5) + math.sin(angle) * (t_y - 0.5)) * 1.4,
        0.0,
        1.0,
    )
    arr = np.zeros((H, W, 3), dtype=np.uint8)
    for ch in range(3):
        arr[:, :, ch] = (c1[ch] * (1.0 - mix) + c2[ch] * mix).astype(np.uint8)
    return Image.fromarray(arr, mode="RGB")


def draw_gold_waves(img: Image.Image, rng: random.Random, accent: tuple[int, int, int]) -> Image.Image:
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    xs = np.linspace(0.0, float(W), 240)

    for _ in range(5):
        base_y = H * rng.uniform(0.28, 0.78)
        amp = rng.uniform(35.0, 130.0)
        freq = rng.uniform(0.004, 0.012)
        phase = rng.uniform(0.0, 2.0 * math.pi)
        thickness = rng.randint(3, 10)
        alpha = rng.randint(45, 155)

        pts = [
            (
                float(x),
                float(
                    base_y
                    + amp * math.sin(x * freq + phase)
                    + (amp * 0.35) * math.cos(x * freq * 2.1 - phase)
                ),
            )
            for x in xs
        ]
        draw.line(pts, fill=(*accent, alpha), width=thickness, joint="curve")

    base_rgba = img.convert("RGBA")
    glow = overlay.filter(ImageFilter.GaussianBlur(radius=14))
    composited = Image.alpha_composite(base_rgba, glow)
    composited = Image.alpha_composite(composited, overlay)
    return composited.convert("RGB")


def draw_random_shapes(img: Image.Image, rng: random.Random, accent: tuple[int, int, int]) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    for _ in range(14):
        kind = rng.choice(["circle", "ring", "pill"])
        cx = rng.randint(80, W - 80)
        cy = rng.randint(160, H - 160)
        r = rng.randint(35, 220)
        alpha = rng.randint(18, 70)
        col = (*accent, alpha)

        if kind == "circle":
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
        elif kind == "ring":
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=rng.randint(2, 6))
        else:
            draw.rounded_rectangle(
                [cx - r, cy - r // 3, cx + r, cy + r // 3],
                radius=max(8, r // 3),
                outline=col,
                width=3,
            )

    for _ in range(90):
        x = rng.randint(0, W - 1)
        y = rng.randint(0, H - 1)
        rad = rng.randint(1, 4)
        draw.ellipse([x - rad, y - rad, x + rad, y + rad], fill=(255, 255, 255, rng.randint(25, 95)))

    blurred = layer.filter(ImageFilter.GaussianBlur(radius=2))
    composited = Image.alpha_composite(img.convert("RGBA"), blurred)
    return composited.convert("RGB")


def generate_procedural_bg(out_path: str, seed: int = 0, mode: str = "hybrid") -> str:
    rng = random.Random(seed)
    c1, c2, accent = PALETTES[seed % len(PALETTES)]
    img = make_gradient(rng, c1, c2)

    if mode in ("wave", "hybrid"):
        img = draw_gold_waves(img, rng, accent)
    if mode in ("shapes", "hybrid"):
        img = draw_random_shapes(img, rng, accent)

    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    img.save(out_path, quality=92)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate procedural 9:16 backgrounds.")
    parser.add_argument("--count", type=int, default=4, help="Number of backgrounds to generate.")
    parser.add_argument("--seed-base", type=int, default=100, help="Starting seed.")
    parser.add_argument("--mode", choices=["gradient", "wave", "shapes", "hybrid"], default="hybrid")
    parser.add_argument("--out-dir", default="assets/backgrounds", help="Output directory.")
    args = parser.parse_args()

    for i in range(args.count):
        out_file = os.path.join(args.out_dir, f"bg_{i}.jpg")
        generate_procedural_bg(out_file, seed=args.seed_base + i, mode=args.mode)
    print(f"Generated {args.count} procedural 9:16 backgrounds in {args.out_dir}")


if __name__ == "__main__":
    main()
