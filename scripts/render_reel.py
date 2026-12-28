import asyncio
import json
import pathlib
import re
import subprocess
import edge_tts


def _ensure_local_cuts(base_candidates, out_dir="/tmp/scene_cuts"):
    out_path = pathlib.Path(out_dir)
    existing = sorted(out_path.glob("cut*.jpg"))
    if existing:
        return [str(p) for p in existing]

    base = next((p for p in base_candidates if pathlib.Path(p).exists()), None)
    if not base:
        return []

    out_path.mkdir(parents=True, exist_ok=True)
    specs = [
        ("cut0.jpg", "scale=1280:2280:force_original_aspect_ratio=increase,crop=1080:1920:100:180,eq=brightness=0.08:contrast=1.15:saturation=1.12"),
        ("cut1.jpg", "scale=1600:2840:force_original_aspect_ratio=increase,crop=1080:1920:360:320,eq=brightness=0.10:contrast=1.18:saturation=1.15"),
        ("cut2.jpg", "scale=1450:2580:force_original_aspect_ratio=increase,crop=1080:1920:40:520,hflip,eq=brightness=0.06:contrast=1.16:saturation=1.12"),
        ("cut3.jpg", "scale=1700:3020:force_original_aspect_ratio=increase,crop=1080:1920:480:120,eq=brightness=0.09:contrast=1.20:saturation=1.14"),
    ]
    cuts = []
    for name, vf in specs:
        dst = out_path / name
        subprocess.run(
            ["ffmpeg", "-y", "-i", base, "-vf", vf, "-frames:v", "1", "-update", "1", str(dst)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        cuts.append(str(dst))
    return cuts


async def _tts_with_words(text: str, audio_path: str, voice: str = "hi-IN-MadhurNeural"):
    comm = edge_tts.Communicate(text, voice)
    words = []
    with open(audio_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                t0 = chunk["offset"] / 1e7
                t1 = t0 + (chunk["duration"] / 1e7)
                tok = chunk["text"].strip()
                if tok:
                    words.append((t0, t1, tok))
    return words


def _esc_ff(s: str) -> str:
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def render_final_reel(
    episode: dict,
    out_mp4: str,
    hi_font: str,
    use_api_images: bool = False,
    voice: str = "hi-IN-MadhurNeural",
):
    out_path = pathlib.Path(out_mp4)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    hook_txt = re.sub(r"\s+", " ", episode.get("hook", "")).strip()
    voice_txt = re.sub(r"\s+", " ", episode.get("voice", "")).strip()

    audio_path = f"/tmp/{out_path.stem}_tts.mp3"
    words = asyncio.run(_tts_with_words(voice_txt, audio_path, voice=voice))

    dur_raw = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", audio_path,
        ],
        text=True,
    ).strip()
    dur = max(6.0, float(dur_raw or "15.0"))

    chunks = []
    for i in range(0, len(words), 3):
        grp = words[i:i + 3]
        chunks.append((grp[0][0], grp[-1][1] + 0.12, " ".join(w[2] for w in grp)))

    if not chunks:
        toks = voice_txt.split() or [hook_txt]
        step = dur / max(1, (len(toks) + 2) // 3)
        for i in range(0, len(toks), 3):
            t0 = (i // 3) * step
            chunks.append((t0, t0 + step, " ".join(toks[i:i + 3])))

    scene_imgs = []
    if use_api_images and "generate_scene_image" in globals():
        num_scenes = min(4, max(2, int(dur // 7) + 1))
        for s_idx in range(num_scenes):
            a = int(s_idx * len(voice_txt) / num_scenes)
            b = int((s_idx + 1) * len(voice_txt) / num_scenes)
            seg = voice_txt[a:b].strip() or voice_txt[:120]
            try:
                img = generate_scene_image(f"{hook_txt} | shot {s_idx + 1}", f"{seg} [scene_{s_idx}]")
                if img and pathlib.Path(img).exists():
                    scene_imgs.append(img)
            except Exception:
                scene_imgs = []
                break

    if not scene_imgs:
        scene_imgs = _ensure_local_cuts([
            "/tmp/scene_e66b22470682ce45.jpg",
            "/tmp/scene_d8d7ac0e2eda4d66.jpg",
            "/tmp/scene_1b456d3c08dc97f1.jpg",
        ])
    if not scene_imgs:
        raise RuntimeError("No scene images available for final render")

    seg_dur = dur / len(scene_imgs)
    inputs = ["-i", audio_path]
    bg_parts, concat_tags = [], []
    for idx, img in enumerate(scene_imgs):
        inputs.extend(["-loop", "1", "-t", f"{seg_dur:.2f}", "-i", img])
        bg_parts.append(
            f"[{idx + 1}:v]scale=1280:2280:force_original_aspect_ratio=increase,"
            f"crop=1080:1920:(iw-1080)/2+sin(t*0.35+{idx})*45:(ih-1920)/2+cos(t*0.25+{idx})*35,"
            f"eq=brightness=0.08:contrast=1.15:saturation=1.12,setsar=1[s{idx}];"
        )
        concat_tags.append(f"[s{idx}]")

    bg_chain = (
        "".join(bg_parts)
        + f"{''.join(concat_tags)}concat=n={len(scene_imgs)}:v=1:a=0,trim=duration={dur:.2f},setpts=PTS-STARTPTS[bg];"
    )

    latin_font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    if not pathlib.Path(latin_font).exists():
        latin_font = hi_font

    hook_file = pathlib.Path(f"/tmp/{out_path.stem}_hook.txt")
    hook_file.write_text(hook_txt, encoding="utf-8")

    chunk_dir = pathlib.Path(f"/tmp/{out_path.stem}_chunks")
    chunk_dir.mkdir(parents=True, exist_ok=True)
    sync_filters = []
    for idx, (t0, t1, phrase) in enumerate(chunks[:120]):
        cf = chunk_dir / f"c_{idx:03d}.txt"
        cf.write_text(phrase, encoding="utf-8")
        sync_filters.append(
            f"drawtext=fontfile='{_esc_ff(hi_font)}':textfile='{_esc_ff(str(cf))}':reload=0:"
            f"fontcolor=#ffd166:fontsize=54:x=95:y=1360:enable='between(t,{t0:.2f},{t1:.2f})'"
        )

    fc = (
        bg_chain
        + "[bg]drawbox=x=0:y=0:w=1080:h=14:color=#f5b942@1.0:t=fill,"
          "drawbox=x=65:y=62:w=310:h=68:color=#000000@0.72:t=fill,"
          f"drawtext=fontfile='{_esc_ff(latin_font)}':text='OTOWAVES':fontcolor=#f5b942:fontsize=38:x=85:y=76,"
          "drawbox=x=65:y=155:w=950:h=115:color=#000000@0.60:t=fill,"
          f"drawtext=fontfile='{_esc_ff(hi_font)}':textfile='{_esc_ff(str(hook_file))}':reload=0:fontcolor=#ffffff:fontsize=48:x=85:y=185[top];"
        + "[0:a]aformat=channel_layouts=mono,aresample=24000,volume=6.0,"
          "showwaves=s=940x200:mode=cline:colors=white:scale=sqrt:rate=25,"
          "format=rgba,colorchannelmixer=rr=1.0:gg=0.82:bb=0.40[wave];"
        + "[top]drawbox=x=65:y=890:w=950:h=220:color=#000000@0.56:t=fill[band];"
          "[band][wave]overlay=x=70:y=900:shortest=1[mid];"
        + "[mid]drawbox=x=65:y=1240:w=950:h=520:color=#000000@0.70:t=fill,"
        + ",".join(sync_filters)
        + "[vout]"
    )

    subprocess.run(
        [
            "ffmpeg", "-y", *inputs, "-filter_complex", fc,
            "-map", "[vout]", "-map", "0:a:0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out_path),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    return str(out_path)
