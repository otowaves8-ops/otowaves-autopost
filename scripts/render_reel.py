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
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return f
    return None


def escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("\n", " ")
        .strip()
    )


def build_silent_audio(out_wav: Path, duration: float) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        f"{duration:.2f}",
        "-c:a",
        "pcm_s16le",
        str(out_wav),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def probe_duration(media_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    try:
        val = float((res.stdout or "").strip())
        return val if val > 0 else 12.0
    except ValueError:
        return 12.0


def render_reel(
    out_mp4: Path,
    audio_path: Path | None = None,
    bg_image: Path | None = None,
    hook_text: str = "",
    duration: float = 12.0,
    enable_text: bool = False,
) -> None:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_audio = out_mp4.parent / "_reel_audio.wav"

    if audio_path and audio_path.exists():
        dur = probe_duration(audio_path)
        audio_input = str(audio_path)
    else:
        dur = duration
        build_silent_audio(tmp_audio, dur)
        audio_input = str(tmp_audio)

    # Full-bleed 9:16 canvas (no letterbox/pillarbox bars)
    if bg_image and bg_image.exists():
        vf_parts = [
            "scale=1080:1920:force_original_aspect_ratio=increase",
            "crop=1080:1920",
            "setsar=1",
            "format=yuv420p",
        ]
        video_inputs = ["-loop", "1", "-i", str(bg_image)]
    else:
        vf_parts = [
            "color=c=#111318:s=1080x1920:r=30",
            "format=yuv420p",
        ]
        video_inputs = []

    # Text overlay OFF by default to prevent tofu/boxes; only enable when a verified font exists
    font_path = find_font()
    if enable_text and hook_text.strip() and font_path:
        safe_txt = escape_drawtext(hook_text[:90])
        vf_parts.insert(
            -1,
            f"drawtext=fontfile='{font_path}':text='{safe_txt}':"
            "fontcolor=white:fontsize=54:x=(w-text_w)/2:y=h*0.78:"
            "box=0:shadowcolor=black@0.85:shadowx=2:shadowy=2",
        )

    vf_expr = ",".join(vf_parts)

    cmd = ["ffmpeg", "-y"]
    if video_inputs:
        cmd.extend(video_inputs)
    else:
        cmd.extend(["-f", "lavfi", "-i", f"color=c=#111318:s=1080x1920:r=30:d={dur:.2f}"])

    cmd.extend(["-i", audio_input])

    if bg_image and bg_image.exists():
        cmd.extend(["-t", f"{dur:.2f}"])

    cmd.extend(
        [
            "-vf",
            vf_expr,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(out_mp4),
        ]
    )

    subprocess.run(cmd, check=True)
    if tmp_audio.exists():
        tmp_audio.unlink()


def main() -> None:
    if not shutil.which("ffmpeg"):
        print("ERROR: ffmpeg not found in PATH", file=sys.stderr)
        sys.exit(1)

    parser = argparse.ArgumentParser(description="Clean 1080x1920 reel renderer without boxes")
    parser.add_argument("--out", required=True, help="Output MP4 path")
    parser.add_argument("--audio", default="", help="Optional input audio file")
    parser.add_argument("--bg", default="", help="Optional background image")
    parser.add_argument("--hook", default="", help="Optional hook text")
    parser.add_argument("--duration", type=float, default=12.0)
    parser.add_argument("--enable-text", action="store_true", help="Draw text if font exists")
    args = parser.parse_args()

    render_reel(
        out_mp4=Path(args.out),
        audio_path=Path(args.audio) if args.audio else None,
        bg_image=Path(args.bg) if args.bg else None,
        hook_text=args.hook,
        duration=args.duration,
        enable_text=args.enable_text,
    )
    print(f"Rendered clean reel: {args.out}")


if __name__ == "__main__":
    main()
