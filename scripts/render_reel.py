import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import tempfile
import textwrap
import urllib.parse
import urllib.request


FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerifDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerifDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
]

CACHE_DIR = pathlib.Path("/tmp/otowaves_scene_cache")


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
        paths = [line.split(":", 1)[0].strip() for line in out.splitlines()]
        paths = [p for p in paths if p and pathlib.Path(p).exists()]
        for pref in ("NotoSansDevanagari", "NotoSerifDevanagari", "Devanagari", "Lohit"):
            for p in paths:
                if pref.lower() in p.lower():
                    return p
        if paths:
            return paths[0]
    except Exception:
        pass

    return "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def build_scene_prompt(hook: str, text: str) -> str:
    blob = f"{hook} {text}"
    if any(w in blob for w in ["सैलून", "नीलू", "ट्रिमर", "शीशे", "विग"]):
        scene = "gritty Indian barber salon at night, mirror reflection, dramatic warm amber rim light"
    elif any(w in blob for w in ["थाना", "पुलिस", "इंस्पेक्टर", "नाकेबंदी"]):
        scene = "old Indian police station corridor at night, moody desk lamp, noir shadows"
    elif any(w in blob for w in ["वैन", "बैंक", "डफ़ल", "गार्ड"]):
        scene = "armored cash van on a rain-slicked Indian street at night, amber headlights"
    elif any(w in blob for w in ["माँ", "शांति", "स्टोररूम", "बोरी"]):
        scene = "dimly lit storeroom with burlap sacks, dusty bulb glow, suspenseful noir"
    elif any(w in blob for w in ["बस", "स्टैंड", "टिकट"]):
        scene = "crowded Indian bus stand at dusk, neon signs, motion blur"
    else:
        scene = "man in dark hooded jacket walking down a narrow Indian alley at night, noir cinematography"

    return (
        f"{scene}, vertical 9:16 framing, film grain, 35mm lens, "
        f"no text, no watermark, no logos, high contrast dark noir"
    )


def generate_scene_image(hook: str, text: str) -> pathlib.Path | None:
    if os.environ.get("DISABLE_TEXT_TO_IMAGE", "").strip() == "1":
        return None

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    prompt = build_scene_prompt(hook, text)
    key = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
    out_img = CACHE_DIR / f"scene_{key}.jpg"

    if out_img.exists() and out_img.stat().st_size > 2048:
        return out_img

    # 1) Optional OpenAI Images API (if OPENAI_API_KEY is set)
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if openai_key:
        try:
            import base64

            req = urllib.request.Request(
                "https://api.openai.com/v1/images/generations",
                data=json.dumps({
                    "model": "gpt-image-1",
                    "prompt": prompt,
                    "size": "1024x1536",
                }).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {openai_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                b64 = data["data"][0]["b64_json"]
                out_img.write_bytes(base64.b64decode(b64))
                return out_img
        except Exception:
            pass

    # 2) Free fallback: Pollinations text-to-image
    encoded = urllib.parse.quote(prompt)
    seed = int(key[:8], 16) % 100000
    url = f"https://image.pollinations.ai/prompt/{encoded}?width=1080&height=1920&seed={seed}&nologo=true"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=45) as resp:
            img_bytes = resp.read()
            if len(img_bytes) > 2048:
                out_img.write_bytes(img_bytes)
                return out_img
    except Exception:
        pass

    return None


def _escape_drawtext(text: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("\\", "\\\\")
    cleaned = cleaned.replace(":", "\\:")
    cleaned = cleaned.replace("'", "\\'")
    cleaned = cleaned.replace("%", "\\%")
    return cleaned


def _wrap_lines(text: str, width: int = 28, max_lines: int = 8) -> str:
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
    total_frames = max(30, int(math.ceil(duration * 30)))
    font_path = find_hindi_font()
    font_esc = _escape_drawtext(font_path)

    brand_esc = _escape_drawtext((brand or "OTOWAVES").strip()[:30])
    hook_wrapped = _wrap_lines(hook or "EPISODE", width=26, max_lines=2)
    body_wrapped = _wrap_lines(text or "", width=28, max_lines=7)

    scene_img = generate_scene_image(hook, text)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        hook_txt = tmp / "hook.txt"
        body_txt = tmp / "body.txt"
        hook_txt.write_text(hook_wrapped, encoding="utf-8")
        body_txt.write_text(body_wrapped, encoding="utf-8")

        hook_path_esc = _escape_drawtext(str(hook_txt))
        body_path_esc = _escape_drawtext(str(body_txt))

        inputs = ["-i", str(audio_file)]

        if scene_img is not None:
            inputs.extend(["-loop", "1", "-i", str(scene_img)])
            motion_stage = (
                f"[1:v]scale=1600:-1,zoompan=z='min(zoom+0.0008,1.18)':"
                f"x='iw/2-(iw/zoom/2)+sin(on/25)*35':"
                f"y='ih/2-(ih/zoom/2)+cos(on/35)*20':"
                f"d={total_frames}:s=1080x1920:fps=30,"
                f"eq=brightness=-0.08:contrast=1.12[bg];"
            )
        else:
            motion_stage = (
                f"color=c=#0b0e14:s=1080x1920:r=30:d={duration:.2f}[bg];"
            )

        filter_complex = (
            f"{motion_stage}"
            f"[bg]drawbox=x=0:y=0:w=1080:h=16:color=#f5b942@1.0:t=fill[bar];"
            f"[bar]drawbox=x=90:y=155:w=900:h=3:color=#f5b942@0.65:t=fill[rule];"
            f"[rule]drawtext=fontfile='{font_esc}':text='{brand_esc}':"
            f"fontcolor=#f5b942:fontsize=34:x=90:y=86[btxt];"
            f"[btxt]drawtext=fontfile='{font_esc}':textfile='{hook_path_esc}':reload=0:"
            f"fontcolor=#ffffff:fontsize=54:line_spacing=12:x=90:y=200[htxt];"
            f"[0:a]aformat=channel_layouts=mono,aresample=24000,"
            f"showwaves=s=920x240:mode=cline:colors=#f5b942|#ffd166:scale=sqrt:rate=30[wave];"
            f"[htxt][wave]overlay=x=80:y=880:shortest=1[withwave];"
            f"[withwave]drawbox=x=70:y=1215:w=940:h=560:color=#000000@0.68:t=fill[box];"
            f"[box]drawtext=fontfile='{font_esc}':textfile='{body_path_esc}':reload=0:"
            f"fontcolor=#f3f4f6:fontsize=44:line_spacing=18:x=110:y=1265[vout]"
        )

        cmd = [
            "ffmpeg",
            "-y",
            *inputs,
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
    print(f"Scene cache: {CACHE_DIR.resolve()}")
    print(f"Loaded {len(items)} script entries.")


if __name__ == "__main__":
    main()
