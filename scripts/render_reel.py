import pathlib, subprocess, textwrap

def pick_font() -> str:
    for p in [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]:
        if pathlib.Path(p).exists():
            return p
    return ""

def escape_txt(s: str) -> str:
    return s.replace("\\", "\\\\").replace(":", r"\:").replace("'", "").replace("%", r"\%")

def build_graphic_reel(voice_mp3: str, out_mp4: str, title: str, script_text: str):
    font = pick_font()
    f_opt = f":fontfile='{font}'" if font else ""
    wrapped = "\n".join(textwrap.wrap(" ".join(script_text.split()), width=28)[:7])
    safe_title = escape_txt(title[:40])
    safe_body = escape_txt(wrapped)

    fc = (
        "[0:v]geq=lum='p(X,Y)*(1-0.30*hypot(X-540,Y-960)/1100)':cb=128:cr=128,format=yuv420p[bg];"
        "[1:a]aformat=channel_layouts=mono,showwaves=s=920x180:mode=cline:colors=#f5b942:rate=30[wave];"
        "[bg][wave]overlay=80:760:format=auto,"
        "drawbox=x=60:y=110:w=960:h=10:color=#f5b942@0.85:t=fill,"
        f"drawtext=text='OTOWAVES'{f_opt}:fontcolor=#f5b942:fontsize=30:x=70:y=145,"
        f"drawtext=text='{safe_title}'{f_opt}:fontcolor=white:fontsize=40:x=70:y=200,"
        "drawbox=x=60:y=1020:w=960:h=620:color=black@0.55:t=fill,"
        f"drawtext=text='{safe_body}'{f_opt}:fontcolor=white:fontsize=42:line_spacing=18:x=(w-text_w)/2:y=1090[vout]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "color=c=#0c0f16:s=1080x1920:r=30",
        "-i", voice_mp3,
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "1:a",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "192k", "-shortest",
        out_mp4,
    ]
    subprocess.run(cmd, check=True)
