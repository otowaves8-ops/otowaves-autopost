#!/usr/bin/env python3
import argparse
import math
import pathlib
import subprocess
import sys
import wave
import struct

from PIL import Image, ImageDraw


def read_rms_windows(wav_path: pathlib.Path, fps: int = 30):
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_ch = wf.getnchannels()
        sw = wf.getsampwidth()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if sw != 2 or n_frames == 0:
        return [0.0]

    fmt = "<" + "h" * (n_frames * n_ch)
    samples = struct.unpack(fmt, raw)
    if n_ch > 1:
        samples = samples[::n_ch]

    step = max(1, sr // fps)
    rms_list = []
    for i in range(0, len(samples), step):
        chunk = samples[i : i + step]
        if not chunk:
            break
        mean_sq = sum(s * s for s in chunk) / len(chunk)
        rms = math.sqrt(mean_sq) / 32768.0
        rms_list.append(min(1.0, rms * 4.2))
    return rms_list or [0.0]


def draw_fallback_mouth(size=(360, 140), openness=0.0):
    im = Image.new("RGBA", size, (0, 255, 0, 255))  # green key for clean chromakey
    d = ImageDraw.Draw(im)
    w, h = size
    cx, cy = w // 2, h // 2
    rx = int(w * 0.28)
    ry = max(4, int(h * 0.06 + openness * h * 0.34))

    # Outer dark outline
    d.ellipse([cx - rx - 6, cy - ry - 6, cx + rx + 6, cy + ry + 6], fill=(20, 20, 26, 255))
    # Inner mouth cavity
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(120, 24, 34, 255))
    if openness > 0.25:
        # Tongue / warm highlight
        d.ellipse([cx - rx // 2, cy + 2, cx + rx // 2, cy + ry], fill=(220, 95, 105, 255))
    return im


def load_sprite_or_fallback(sprite_dir: pathlib.Path, state: str, openness: float, size=(360, 140)):
    p = sprite_dir / f"{state}.png"
    if p.exists():
        im = Image.open(p).convert("RGBA").resize(size, Image.Resampling.LANCZOS)
        bg = Image.new("RGBA", size, (0, 255, 0, 255))
        return Image.alpha_composite(bg, im)
    return draw_fallback_mouth(size=size, openness=openness)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wav_path")
    ap.add_argument("out_mov")
    ap.add_argument("--sprites", default="assets/lipsync")
    ap.add_argument("--fps", type=int, default=30)
    args = ap.parse_args()

    wav_p = pathlib.Path(args.wav_path)
    out_p = pathlib.Path(args.out_mov)
    sprite_dir = pathlib.Path(args.sprites)
    frames_dir = out_p.parent / "_lipsync_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    rms_list = read_rms_windows(wav_p, fps=args.fps)
    for i, val in enumerate(rms_list):
        if val < 0.14:
            state = "closed"
        elif val < 0.45:
            state = "half"
        else:
            state = "open"
        im = load_sprite_or_fallback(sprite_dir, state, val)
        im.convert("RGB").save(frames_dir / f"f_{i:05d}.png")

    cmd = [
        "ffmpeg", "-y",
        "-framerate", str(args.fps),
        "-i", str(frames_dir / "f_%05d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
        str(out_p),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("LIPSYNC_SPRITE_OK", out_p, "frames=", len(rms_list))


if __name__ == "__main__":
    sys.exit(main())
