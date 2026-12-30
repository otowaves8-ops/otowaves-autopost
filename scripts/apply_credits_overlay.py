import json, pathlib, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OVERLAY_JSON = ROOT / "queue" / "ready_v2" / "overlay.json"

def esc(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
         .replace(":", "\\:")
         .replace("'", "\\'")
         .replace("[", "\\[")
         .replace("]", "\\]")
    )

def find_font() -> str:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for c in candidates:
        if pathlib.Path(c).exists():
            return c
    return ""

def main():
    inp = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "queue" / "ready_v2" / "reel.mp4"
    out = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "queue" / "ready_v2" / "reel_branded.mp4"

    meta = {
        "episode": "Episode 1",
        "title": "Kachcha Chittha",
        "left_title": "OTOWAVES",
        "left_sub": "PRODUCTION",
        "right_title": "PAARTH WADHWA",
        "right_sub": "DIRECTOR",
        "hook": "",
    }
    if OVERLAY_JSON.exists():
        meta.update(json.loads(OVERLAY_JSON.read_text(encoding="utf-8")))

    font = find_font()
    font_opt = f":fontfile='{esc(font)}'" if font else ""

if meta.get("hook"):
        filters.append(
            f"drawtext=text='{esc(meta['hook'])}'{font_opt}:fontcolor=white:fontsize=32:borderw=3:bordercolor=black@0.9:box=1:boxcolor=black@0.55:boxborderw=12:x=(w-text_w)/2:y=h-250:enable='gte(t,0)'"
        )
    filters = [
        # Episode 1 - Yellow Bold
        f"drawtext=text='{esc(meta['episode'])}'{font_opt}:fontcolor=#FFD400:fontsize=56:borderw=4:bordercolor=black@0.9:x=(w-text_w)/2:y=140",
        # Title - Bold Highlighted Box
        f"drawbox=x=60:y=225:w=iw-120:h=96:color=#FFD400@0.95:t=fill",
        f"drawtext=text='{esc(meta['title'])}'{font_opt}:fontcolor=#111111:fontsize=46:x=(w-text_w)/2:y=250",
        # Bottom-Left: OTOWAVES + PRODUCTION subtitle
        f"drawtext=text='{esc(meta['left_title'])}'{font_opt}:fontcolor=white:fontsize=34:borderw=3:bordercolor=black@0.85:x=48:y=h-145",
        f"drawtext=text='{esc(meta['left_sub'])}'{font_opt}:fontcolor=#FFD400:fontsize=20:borderw=2:bordercolor=black@0.85:x=48:y=h-102",
        # Bottom-Right: PAARTH WADHWA + DIRECTOR subtitle
        f"drawtext=text='{esc(meta['right_title'])}'{font_opt}:fontcolor=white:fontsize=34:borderw=3:bordercolor=black@0.85:x=w-text_w-48:y=h-145",
        f"drawtext=text='{esc(meta['right_sub'])}'{font_opt}:fontcolor=#FFD400:fontsize=20:borderw=2:bordercolor=black@0.85:x=w-text_w-48:y=h-102",
    ]

    cmd = [
        "ffmpeg", "-y", "-i", str(inp),
        "-vf", ",".join(filters),
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-c:a", "copy",
        str(out),
    ]
    subprocess.run(cmd, check=True)
    print(f"RENDERED={out}")

if __name__ == "__main__":
    main()
