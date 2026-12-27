import json
import math
import os
import pathlib
import re
import subprocess
import tempfile
import textwrap


FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerifDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerifDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
]


def find_hindi_font() -> str:
    env_font = os.environ.get("REEL_FONT_PATH", "").strip()
    if env_font and pathlib.Path(env_font).exists():
        return env_font

    for p in FONT_CANDIDATES:
        if pathlib.Path(p).exists():
            return p

    try:
        out = subprocess.check_output(
            ["fc-list", ":lang=hi", "file"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        paths = []
        for line in out.splitlines():
            path = line.split(":", 1)[0].strip()
            if path and pathlib.Path(path).exists():
                paths.append(path)
        for pref in ("NotoSansDevanagari", "NotoSerifDevanagari", "Devanagari", "Lohit"):
            for p in paths:
                if pref.lower() in p.lower():
                    return p
        if paths:
            return paths[0]
    except Exception:
        pass

    return "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _escape_drawtext(text: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("\\", "\\\\")
    cleaned = cleaned.replace(":", "\\:")
    cleaned = cleaned.replace("'", "\\'")
    cleaned = cleaned.replace("%", "\\%")
    return cleaned


def _wrap_lines(text: str, width: int = 28, max_lines: int = 10) -> str:
    normalized = re.sub(r"\s+", " ", (text or "")).strip()
    if not normalized:
        return ""
    lines = textwrap.wrap(normalized, width=width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .") + "..."
    return "\n".join(lines)


def _get_audio_duration(audio_path: str) -> float:
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                audio_path,
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        dur = float(out)
        if math.isfinite(dur) and dur > 0.5:
            return dur
    except Exception:
        pass
    return 15.0


def build_graphic_reel(
    audio_path: str,
    out_mp4: str,
    hook: str = "OTOWAVES",
    text: str = "",
    brand: str = "OTOWAVES",
) -> str:
    audio_file = pathlib.Path(audio_path)
    if not audio_file.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    out_file = pathlib.Path(out_mp4)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    duration = _get_audio_duration(str(audio_file))
    font_path = find_hindi_font()
    font_esc = _escape_drawtext(font_path)

    brand_esc = _escape_drawtext((brand or "OTOWAVES").strip()[:30])
    hook_wrapped = _wrap_lines(hook or "EPISODE", width=26, max_lines=2)
    body_wrapped = _wrap_lines(text or "", width=28, max_lines=9)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        hook_txt = tmp / "hook.txt"
        body_txt = tmp / "body.txt"
        hook_txt.write_text(hook_wrapped, encoding="utf-8")
        body_txt.write_text(body_wrapped, encoding="utf-8")

        hook_path_esc = _escape_drawtext(str(hook_txt))
        body_path_esc = _escape_drawtext(str(body_txt))

        filter_complex = (
            f"color=c=#0b0e14:s=1080x1920:r=30:d={duration:.2f}[bg];"
            f"[bg]drawbox=x=0:y=0:w=1080:h=16:color=#f5b942@1.0:t=fill[bar];"
            f"[bar]drawbox=x=90:y=155:w=900:h=3:color=#f5b942@0.65:t=fill[rule];"
            f"[rule]drawtext=fontfile='{font_esc}':text='{brand_esc}':"
            f"fontcolor=#f5b942:fontsize=34:x=90:y=86[btxt];"
            f"[btxt]drawtext=fontfile='{font_esc}':textfile='{hook_path_esc}':reload=0:"
            f"fontcolor=#ffffff:fontsize=54:line_spacing=12:x=90:y=200[htxt];"
            f"[0:a]aformat=channel_layouts=mono,aresample=24000,"
            f"showwaves=s=920x320:mode=cline:colors=#f5b942|#ffd166:scale=sqrt:rate=30[wave];"
            f"[htxt][wave]overlay=x=80:y=780:shortest=1[withwave];"
            f"[withwave]drawbox=x=70:y=1185:w=940:h=590:color=#000000@0.62:t=fill[box];"
            f"[box]drawtext=fontfile='{font_esc}':textfile='{body_path_esc}':reload=0:"
            f"fontcolor=#f3f4f6:fontsize=44:line_spacing=18:x=110:y=1235[vout]"
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(audio_file),
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "0:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            str(out_file),
        ]

        subprocess.run(cmd, check=True)

    return str(out_file)


def main():
    scripts_path = pathlib.Path("queue/my_scripts.json")
    if not scripts_path.exists():
        print("queue/my_scripts.json not found.")
        return

    items = json.loads(scripts_path.read_text(encoding="utf-8"))
    if not items:
        print("No scripts in queue/my_scripts.json.")
        return

    print(f"Using Hindi font: {find_hindi_font()}")
    print(f"Loaded {len(items)} script entries.")


if __name__ == "__main__":
    main()
