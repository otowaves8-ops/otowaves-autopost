#!/usr/bin/env python3
"""
Otowaves Book Episode Engine
- GIF-first background priority with non-repeating random selection
- Series-wise one-paragraph-per-episode (no duration cap)
- Natural human-like voice (no harsh pitch shifting)
- Real assets/bgm/* only (zero synthetic BGM)
"""

import argparse
import asyncio
import json
import math
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import textwrap
from typing import Dict, List, Optional, Tuple

from gtts import gTTS
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

ROOT = pathlib.Path(__file__).resolve().parent.parent
W, H = 1080, 1920
FPS = 30

STATE_PATH = ROOT / "queue" / "book_state.json"
BOOKS_DIR = ROOT / "incoming_books"
BG_DIR = ROOT / "assets" / "backgrounds"
BGM_DIR = ROOT / "assets" / "bgm"
READY_NEW = ROOT / "queue" / "ready_new"
READY_V2 = ROOT / "queue" / "ready_v2"
BUILD_DIR = ROOT / "build_new"

HEADING_RE = re.compile(
    r"^\s*(?:#+\s*)?(?:episode|ep|एपिसोड|chapter|भाग)\s*0?(\d{1,3})\b[:\-–—.\s]*(.*)$",
    re.IGNORECASE,
)

EMOTION_KEYWORDS: Dict[str, List[str]] = {
    "tense": ["डर", "खौफ", "दहशत", "खतरा", "साजिश", "अंधेरा", "शीशे", "लाश", "खून", "पुलिस", "रहस्य"],
    "comedy": ["हंस", "हँसी", "मजाक", "मज़ाक", "पागल", "जुगाड़", "कॉमेडी", "ठहाका"],
    "emotional": ["आंसू", "रोया", "रोना", "दर्द", "याद", "माँ", "पिता", "अकेला", "दिल", "टूटा"],
}


def clean_text(text: str) -> str:
    s = str(text or "")
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    s = re.sub(r"[□▯▭\ufffd]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def read_json(path: pathlib.Path) -> Dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def write_json(path: pathlib.Path, data: Dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def resolve_book_path(state: Dict[str, object], explicit_book: Optional[str]) -> pathlib.Path:
    if explicit_book:
        p = pathlib.Path(explicit_book)
        for c in (p, ROOT / p, BOOKS_DIR / p, BOOKS_DIR / p.name):
            if c.exists() and c.is_file():
                return c
        raise FileNotFoundError(f"Book file not found: {explicit_book}")

    for key in ("current_book", "active_book", "book_file"):
        val = state.get(key)
        if isinstance(val, str) and val.strip():
            name = clean_text(val)
            for c in (ROOT / name, BOOKS_DIR / name, BOOKS_DIR / pathlib.Path(name).name):
                if c.exists() and c.is_file():
                    return c

    txt_files = sorted(p for p in BOOKS_DIR.glob("*.txt") if p.stat().st_size > 0)
    if txt_files:
        return txt_files[0]
    raise FileNotFoundError(f"No non-empty book .txt file found in {BOOKS_DIR}")


def body_to_single_paragraph(body: str) -> str:
    parts: List[str] = []
    for raw_line in body.splitlines():
        line = re.sub(r"^\s*(?:[-*•]+|\d+[\.)])\s*", "", raw_line)
        line = clean_text(line)
        if not line or re.fullmatch(r"[-_=*~]{3,}", line):
            continue
        parts.append(line)
    return clean_text(" ".join(parts))


def parse_book_episodes(book_path: pathlib.Path) -> List[Dict[str, object]]:
    raw = book_path.read_text(encoding="utf-8", errors="ignore").strip()
    if not raw:
        raise ValueError(f"Book file is empty: {book_path}")

    lines = raw.splitlines()
    markers: List[Tuple[int, int, str]] = []
    for i, ln in enumerate(lines):
        m = HEADING_RE.match(ln)
        if m:
            markers.append((i, int(m.group(1)), clean_text(m.group(2) or f"Episode {m.group(1)}")))

    episodes: List[Dict[str, object]] = []
    if markers:
        for idx, (start_i, ep_num, ep_title) in enumerate(markers):
            end_i = markers[idx + 1][0] if idx + 1 < len(markers) else len(lines)
            para = body_to_single_paragraph("\n".join(lines[start_i + 1 : end_i]))
            if para:
                episodes.append({"ep": ep_num, "title": ep_title, "paragraph": para})
    else:
        for i, blk in enumerate(re.split(r"\n\s*(?:-{3,}|={3,})\s*\n|\n{2,}", raw)):
            para = body_to_single_paragraph(blk)
            if para:
                episodes.append({"ep": i, "title": f"Part {i}", "paragraph": para})

    if not episodes:
        raise ValueError(f"Could not parse any episodes from {book_path}")
    return episodes


def detect_emotion(paragraph: str) -> str:
    low = paragraph.lower()
    scores = {k: sum(1 for kw in kws if kw in low) for k, kws in EMOTION_KEYWORDS.items()}
    best_mood, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_mood if best_score > 0 else "dramatic"


def find_real_bgm(mood: str) -> Optional[pathlib.Path]:
    if not BGM_DIR.exists():
        return None
    exts = (".mp3", ".wav", ".m4a", ".ogg")
    for pattern in (f"{mood}*", "*"):
        for p in sorted(BGM_DIR.iterdir()):
            if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 0:
                if pattern == "*" or p.stem.lower().startswith(mood):
                    return p
    return None


def try_edge_tts(text: str, out_mp3: pathlib.Path, mood: str) -> bool:
    try:
        import edge_tts  # type: ignore
    except Exception:
        return False

    rate_map = {"tense": "+14%", "comedy": "+20%", "emotional": "+8%", "dramatic": "+14%"}
    rate = rate_map.get(mood, "0%")

    async def _run() -> None:
        communicate = edge_tts.Communicate(text=text, voice="hi-IN-MadhurNeural", rate=rate)
        await communicate.save(str(out_mp3))

    try:
        asyncio.run(_run())
        return out_mp3.exists() and out_mp3.stat().st_size > 0
    except Exception:
        return False


def synth_human_audio(paragraph: str, mood: str, work_dir: pathlib.Path) -> Tuple[pathlib.Path, float]:
    work_dir.mkdir(parents=True, exist_ok=True)
    sentences = [clean_text(s) for s in re.split(r"(?<=[।.!?])\s+", paragraph) if clean_text(s)]
    segments = sentences or [paragraph]

    tempo_map = {"tense": 0.98, "comedy": 1.03, "emotional": 0.94, "dramatic": 0.99}
    tempo = tempo_map.get(mood, 0.99)

    part_wavs: List[pathlib.Path] = []
    for idx, seg in enumerate(segments):
        mp3_p = work_dir / f"seg_{idx}.mp3"
        wav_p = work_dir / f"seg_{idx}.wav"
        used_edge = try_edge_tts(seg, mp3_p, mood)
        if not used_edge:
            gTTS(text=seg, lang="hi", tld="co.in", slow=False).save(str(mp3_p))

        af = f"atempo={tempo:.2f},loudnorm=I=-16:TP=-1.5:LRA=11"
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(mp3_p), "-af", af, "-ar", "44100", "-ac", "1", str(wav_p)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        part_wavs.append(wav_p)

        # Natural short breath pause between sentences
        pause_dur = 0.45 if mood == "emotional" else (0.32 if mood == "tense" else 0.22)
        pause_wav = work_dir / f"pause_{idx}.wav"
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono",
                "-t", f"{pause_dur:.2f}", "-c:a", "pcm_s16le", str(pause_wav),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        part_wavs.append(pause_wav)

    concat_txt = work_dir / "voice_concat.txt"
    concat_txt.write_text("".join(f"file '{w.resolve()}'\n" for w in part_wavs), encoding="utf-8")
    voice_wav = work_dir / "voice_full.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(voice_wav)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(voice_wav)],
        capture_output=True, text=True, check=True,
    )
    dur = max(1.0, float(probe.stdout.strip()))

    bgm_file = find_real_bgm(mood)
    if bgm_file is None:
        return voice_wav, dur

    mixed_wav = work_dir / "final_mix.wav"
    fc = (
        f"[0:a]volume=1.0[v];"
        f"[1:a]volume=-15dB[b];"
        f"[v][b]amix=inputs=2:duration=first:normalize=0:dropout_transition=2,loudnorm=I=-15:TP=-1.5:LRA=11[out]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(voice_wav),
            "-stream_loop", "-1", "-i", str(bgm_file),
            "-filter_complex", fc, "-map", "[out]", "-ar", "44100", "-ac", "1", str(mixed_wav),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return mixed_wav, dur


def find_fonts() -> Tuple[str, str]:
    hindi_candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
    ]
    latin_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    hindi_font = next((p for p in hindi_candidates if os.path.exists(p)), "")
    if not hindi_font and pathlib.Path("/usr/share/fonts").exists():
        for fp in sorted(pathlib.Path("/usr/share/fonts").rglob("*.ttf")):
            n = fp.name.lower()
            if "deva" in n or "lohit" in n or "hindi" in n:
                hindi_font = str(fp)
                break
    latin_font = next((p for p in latin_candidates if os.path.exists(p)), hindi_font)
    return hindi_font or latin_font, latin_font or hindi_font


def esc_drawtext(s: str) -> str:
    s = clean_text(s)
    return (
        s.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def fmt_ass(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60.0
    return f"{h}:{m:02d}:{s:05.2f}"


def ass_escape(s: str) -> str:
    s = clean_text(s)
    return s.replace("\\", " ").replace("{", "(").replace("}", ")")


def list_priority_gifs() -> List[pathlib.Path]:
    if not BG_DIR.exists():
        return []
    return sorted(
        {p.resolve() for p in BG_DIR.rglob("*.gif") if p.is_file() and p.stat().st_size > 0},
        key=lambda p: p.name.lower(),
    )


def pick_bg_media(last_gif: str) -> Tuple[str, Optional[pathlib.Path]]:
    gifs = list_priority_gifs()
    if gifs:
        pool = [g for g in gifs if g.name != last_gif] or gifs
        return "gif", random.choice(pool)
    jpgs = sorted(BG_DIR.glob("bg_*.jpg")) if BG_DIR.exists() else []
    if jpgs:
        return "jpg", random.choice(jpgs)
    return "proc", None


def build_karaoke_events(total_dur: float, paragraph: str) -> List[str]:
    words = [ass_escape(w) for w in paragraph.split() if ass_escape(w)]
    if not words:
        return []
    events: List[str] = []
    win = 4
    total_w = len(words)
    for start_i in range(0, total_w, win):
        group = words[start_i : start_i + win]
        t0 = (start_i / total_w) * total_dur
        t1 = ((start_i + len(group)) / total_w) * total_dur
        if t1 <= t0:
            t1 = t0 + 0.25
        w_dur = max(0.15, (t1 - t0) / len(group))
        for j in range(len(group)):
            wt0 = t0 + j * w_dur
            wt1 = t1 if j == len(group) - 1 else (t0 + (j + 1) * w_dur)
            parts = [
                f"{{\\c&H00D4FF&\\b1}}{w}{{\\c&HFFFFFF&\\b0}}" if k == j else w
                for k, w in enumerate(group)
            ]
            events.append(f"Dialogue: 0,{fmt_ass(wt0)},{fmt_ass(wt1)},Karaoke,,0,0,0,,{' '.join(parts)}")
    return events


def render_episode(book_path: pathlib.Path, ep: Dict[str, object], total_eps: int, series_idx: int, last_gif: str) -> str:
    ep_num = int(ep["ep"])
    ep_title = clean_text(str(ep["title"]))
    paragraph = clean_text(str(ep["paragraph"]))
    mood = detect_emotion(paragraph)
    hook_wrapped = "\n".join(textwrap.wrap(paragraph, width=36)[:2])

    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    work_dir = BUILD_DIR / "ep_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    READY_NEW.mkdir(parents=True, exist_ok=True)

    audio_wav, dur = synth_human_audio(paragraph, mood, work_dir)
    kind, media_path = pick_bg_media(last_gif)
    bgm_used = find_real_bgm(mood)
    print(f"EP_RENDER mood={mood} bg_kind={kind} bg_file={media_path.name if media_path else 'proc'} bgm={bgm_used.name if bgm_used else 'none'} dur={dur:.2f}s")

    merged_p = BUILD_DIR / "merged.mp4"
    if kind == "gif" and media_path is not None:
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},format=yuv420p"
        cmd = [
            "ffmpeg", "-y", "-ignore_loop", "0", "-stream_loop", "-1", "-i", str(media_path),
            "-i", str(audio_wav), "-vf", vf, "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.2f}", str(merged_p),
        ]
    else:
        img_p = work_dir / "bg.png"
        if kind == "jpg" and media_path is not None:
            im = Image.open(media_path).convert("RGB")
            scale = max(W / im.width, H / im.height)
            im = im.resize((int(im.width * scale), int(im.height * scale)), Image.Resampling.LANCZOS)
            im = im.crop(((im.width - W) // 2, (im.height - H) // 2, (im.width + W) // 2, (im.height + H) // 2))
            im = ImageEnhance.Contrast(im).enhance(1.15)
            im.save(img_p)
        else:
            im = Image.new("RGB", (W, H), (16, 16, 22))
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(ov).ellipse([120, 520, 960, 1360], fill=(255, 200, 0, 75))
            Image.alpha_composite(im.convert("RGBA"), ov.filter(ImageFilter.GaussianBlur(100))).convert("RGB").save(img_p)
        frames = max(1, int(math.ceil(dur * FPS)))
        vf = f"scale=1220:2168,zoompan=z='1.0+0.03*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},format=yuv420p"
        cmd = [
            "ffmpeg", "-y", "-loop", "1", "-i", str(img_p), "-i", str(audio_wav),
            "-vf", vf, "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.2f}", str(merged_p),
        ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    hindi_font, latin_font = find_fonts()
    karaoke_font_name = "Noto Sans Devanagari" if "NotoSansDevanagari" in hindi_font else (
        "Lohit Devanagari" if "Lohit" in hindi_font else "DejaVu Sans"
    )
    ass_p = BUILD_DIR / "words.ass"
    ass_events = build_karaoke_events(dur, paragraph)
    ass_header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {W}",
        f"PlayResY: {H}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Karaoke,{karaoke_font_name},62,&H00FFFFFF,&H0000D4FF,&H00000000,&HB8000000,-1,0,0,0,100,100,0,0,3,14,0,2,50,50,360,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    ass_p.write_text("\n".join(ass_header + ass_events) + "\n", encoding="utf-8")

    book_title = clean_text(book_path.stem.replace("_", " "))
    h_opt = f":fontfile='{esc_drawtext(hindi_font)}'" if hindi_font else ""
    l_opt = f":fontfile='{esc_drawtext(latin_font)}'" if latin_font else ""
    fonts_dir = str(pathlib.Path(hindi_font).parent) if hindi_font else "/usr/share/fonts/truetype"

    overlay_vf = (
        f"drawtext=text='{esc_drawtext(f'Episode {ep_num}')}'{l_opt}:fontcolor=#FFD400:fontsize=56:borderw=4:bordercolor=black@0.9:x=(w-text_w)/2:y=140,"
        f"drawbox=x=60:y=225:w=iw-120:h=96:color=#FFD400@0.95:t=fill,"
        f"drawtext=text='{esc_drawtext(book_title)}'{l_opt}:fontcolor=#111111:fontsize=44:x=(w-text_w)/2:y=251,"
        f"drawtext=text='{esc_drawtext(hook_wrapped)}'{h_opt}:fontcolor=white:fontsize=32:borderw=2:bordercolor=black@0.85:box=1:boxcolor=black@0.72:boxborderw=14:x=(w-text_w)/2:y=352:enable='gte(t,0)',"
        f"ass='{esc_drawtext(str(ass_p))}':fontsdir='{esc_drawtext(fonts_dir)}',"
        f"drawtext=text='OTOWAVES'{l_opt}:fontcolor=white:fontsize=34:borderw=3:bordercolor=black@0.85:x=48:y=h-145,"
        f"drawtext=text='PRODUCTION'{l_opt}:fontcolor=#FFD400:fontsize=20:borderw=2:bordercolor=black@0.85:x=48:y=h-102,"
        f"drawtext=text='PAARTH WADHWA'{l_opt}:fontcolor=white:fontsize=34:borderw=3:bordercolor=black@0.85:x=w-text_w-48:y=h-145,"
        f"drawtext=text='DIRECTOR'{l_opt}:fontcolor=#FFD400:fontsize=20:borderw=2:bordercolor=black@0.85:x=w-text_w-48:y=h-102,"
        f"format=yuv420p"
    )

    out_new = READY_NEW / "reel.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(merged_p), "-vf", overlay_vf,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "copy", "-movflags", "+faststart", str(out_new),
        ],
        check=True,
    )

    if READY_V2.exists():
        shutil.rmtree(READY_V2)
    READY_V2.mkdir(parents=True, exist_ok=True)
    (READY_V2 / ".gitkeep").write_text("", encoding="utf-8")
    shutil.copy2(out_new, READY_V2 / "reel.mp4")

    caption = (
        f"Book: {book_title}\n"
        f"Episode: एपिसोड {ep_num:02d}: {ep_title} ({series_idx + 1}/{total_eps})\n"
        f"Production: Otowaves\n"
        f"Director: Paarth Wadhwa\n\n"
        f"#Otowaves #KachchaChittha #HindiStories #Reels\n"
    )
    write_json(READY_V2 / "overlay.json", {
        "episode": f"Episode {ep_num}",
        "title": book_title,
        "emotion": mood,
        "bgm": bgm_used.name if bgm_used else "none",
        "duration_sec": round(dur, 2),
        "bg_kind": kind,
        "bg_file": media_path.name if media_path else "proc",
        "source_book": book_path.name,
    })
    (READY_V2 / "caption.txt").write_text(caption, encoding="utf-8")
    (READY_V2 / "reel.txt").write_text(caption, encoding="utf-8")
    (READY_NEW / "caption.txt").write_text(caption, encoding="utf-8")
    (READY_NEW / "script.txt").write_text(paragraph + "\n", encoding="utf-8")
    return media_path.name if media_path else ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Natural-voice non-repeating GIF book reel engine")
    parser.add_argument("--book", default="", help="Optional book filename inside incoming_books/")
    parser.add_argument("--reset", action="store_true", help="Reset state index to 0")
    parser.add_argument("--advance", action="store_true", help="Advance state index after rendering")
    parser.add_argument("--paragraph-done", action="store_true", help="Mark current episode paragraph as finished before +1")
    args = parser.parse_args()

    state = read_json(STATE_PATH) if STATE_PATH.exists() else {"index": 0, "posted_ids": []}
    if args.reset:
        state["index"] = 0
        state["posted_ids"] = []

    book_path = resolve_book_path(state, args.book or None)
    episodes = parse_book_episodes(book_path)

    idx = int(state.get("index", 0)) % len(episodes)
    ep = episodes[idx]
    last_gif = str(state.get("last_gif", ""))

    picked_gif = render_episode(book_path, ep, len(episodes), idx, last_gif)

    para_done = bool(args.paragraph_done or state.get("paragraph_complete", False))
    if args.advance and para_done:
        state["index"] = (idx + 1) % len(episodes)
        state["paragraph_complete"] = False
    elif args.advance and not para_done:
        print(f"HOLD_INDEX idx={idx} reason=paragraph_not_complete")
    if picked_gif:
        state["last_gif"] = picked_gif
    state["current_book"] = book_path.name
    state["active_book"] = book_path.name
    write_json(STATE_PATH, state)

    print(f"BOOK_ENGINE_OK book={book_path.name} series_idx={idx} ep={ep['ep']}/{len(episodes)} out={READY_V2 / 'reel.mp4'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
