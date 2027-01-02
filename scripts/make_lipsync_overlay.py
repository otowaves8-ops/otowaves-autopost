import pathlib, subprocess, sys

if len(sys.argv) < 3:
    print("Usage: python3 scripts/make_lipsync_overlay.py <input_wav> <out_mov>")
    sys.exit(1)

wav_p = pathlib.Path(sys.argv[1])
out_p = pathlib.Path(sys.argv[2])
out_p.parent.mkdir(parents=True, exist_ok=True)

# Audio volume envelope se animated neon/amber mouth-bar + indicator graphic (transparent WebM/MOV)
fc = (
    "[0:a]aformat=channel_layouts=mono,showfreqs=s=320x90:mode=bar:ascale=log:fscale=log:colors=FFD400|FF7A00,"
    "colorkey=0x000000:0.18:0.1,format=rgba[fg]"
)
cmd = [
    "ffmpeg", "-y", "-i", str(wav_p),
    "-filter_complex", fc,
    "-map", "[fg]",
    "-c:v", "qtrle",
    "-r", "30",
    str(out_p),
]
subprocess.run(cmd, check=True)
print("LIPSYNC_OVERLAY_OK", out_p)
