import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/lohit-deva/Lohit-Devanagari.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def find_font() -> str | None:
    env_font = os.environ.get("REEL_FONT_PATH", "").strip()
    if env_font and Path(env_font).exists():
        return env_font
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return path
    return None


def esc(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("\n", " ")
        .strip()
    )


def probe_duration(path: Path, fallback: float = 12.0) -> float:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        val = float((res.stdout or "").strip())
        return val if val > 0 else fallback
    except ValueError:
        return fallback


def render_reel(
    out_mp4: Path,
    title: str,
    words: str,
    images: list[Path],
    audio_path: Path | None,
    duration: float,
    enable_text: bool,
) -> None:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    font = find_font()
    valid_imgs = [p for p in images if p.exists()]

    cmd = ["ffmpeg", "-y"]
    inputs_count = 0

    if valid_imgs:
        seg = max(2.0, duration / len(valid_imgs))
        for img in valid_imgs:
            cmd.extend(["-loop", "1", "-t", f"{seg:.2f}", "-i", str(img)])
            inputs_count += 1
    else:
        cmd.extend(["-f", "lavfi", "-t", f"{duration:.2f}", "-i", "color=c=#0e1015:s=1080x1920:r=30"])
        inputs_count += 1

    # Animated gold wave overlay stream (no rectangle box)
    wave_idx = inputs_count
    cmd.extend(
        [
            "-f",
            "lavfi",
            "-t",
            f"{duration:.2f}",
            "-i",
            "color=c=black@0.0:s=1080x360:r=30,format=rgba,"
            "geq=r='245':g='195':b='70':"
            "a='if(lt(abs(Y-(180+55*sin(2*PI*(X/540+T*1.6)))),10),210,0)'",
        ]
    )
    inputs_count += 1

    has_audio = bool(audio_path and audio_path.exists())
    audio_idx = inputs_count
    if has_audio:
        cmd.extend(["-i", str(audio_path)])
    else:
        cmd.extend(["-f", "lavfi", "-t", f"{duration:.2f}", "-i", "anullsrc=r=44100:cl=stereo"])

    # Build filter_complex
    fc = []
    if valid_imgs:
        prep_labels = []
        for i in range(len(valid_imgs)):
            lbl = f"v{i}"
            fc.append(
                f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                f"crop=1080:1920,setsar=1,format=rgba[{lbl}]"
            )
            prep_labels.append(f"[{lbl}]")
        fc.append(f"{''.join(prep_labels)}concat=n={len(valid_imgs)}:v=1:a=0,format=rgba[bg]")
    else:
        fc.append("[0:v]format=rgba[bg]")

    fc.append(f"[bg][{wave_idx}:v]overlay=0:1240:shortest=1[cur]")

    if enable_text and font:
        t_esc = esc(title[:60])
        w_esc = esc(words[:110])
        if t_esc:
            fc.append(
                f"[cur]drawtext=fontfile='{font}':text='{t_esc}':"
                "fontcolor=#FFD86B:fontsize=56:x=(w-text_w)/2:y=170:"
                "box=0:shadowcolor=black@0.85:shadowx=2:shadowy=2[cur2]"
            )
            cur_lbl = "cur2"
        else:
            cur_lbl = "cur"

        if w_esc:
            fc.append(
                f"[{cur_lbl}]drawtext=fontfile='{font}':text='{w_esc}':"
                "fontcolor=white:fontsize=46:x=(w-text_w)/2:y=1560:"
                "box=0:shadowcolor=black@0.9:shadowx=2:shadowy=2[outv]"
            )
        else:
            fc.append(f"[{cur_lbl}]copy[outv]")
    else:
        fc.append("[cur]copy[outv]")

    fc.append("[outv]format=yuv420p[vfinal]")

    cmd.extend(
        [
            "-filter_complex",
            ";".join(fc),
            "-map",
            "[vfinal]",
            "-map",
            f"{audio_idx}:a",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-t",
            f"{duration:.2f}",
            str(out_mp4),
        ]
    )
    subprocess.run(cmd, check=True)


def main() -> None:
    if not shutil.which("ffmpeg"):
        print("ERROR: ffmpeg not found", file=sys.stderr)
        sys.exit(1)

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="test_ep1.mp4")
    ap.add_argument("--title", default="काला चिट्ठा — Ep 1")
    ap.add_argument("--words", default="")
    ap.add_argument("--images", nargs="*", default=[])
    ap.add_argument("--audio", default="")
    ap.add_argument("--duration", type=float, default=12.0)
    ap.add_argument("--enable-text", action="store_true")
    args = ap.parse_args()

    audio_p = Path(args.audio) if args.audio else None
    dur = probe_duration(audio_p, args.duration) if (audio_p and audio_p.exists()) else args.duration
    render_reel(
        out_mp4=Path(args.out),
        title=args.title,
        words=args.words,
        images=[Path(x) for x in args.images],
        audio_path=audio_p,
        duration=dur,
        enable_text=args.enable_text,
    )
    print(f"Done: {args.out}")


if __name__ == "__main__":
    main()
