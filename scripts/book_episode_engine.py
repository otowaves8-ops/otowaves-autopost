#!/usr/bin/env python3
"""
Otowaves Book Episode Engine
- GIF-first background priority
- Series-wise one-paragraph-per-episode (no duration cap)
- Paragraph emotion detection (tense, comedy, emotional, dramatic)
- Emotion-shaped TTS voice + story-matched BGM ducking
"""

import argparse
import json
import math
import os
import pathlib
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

EMOTION_RULES: Dict[str, Tuple[List[str], Dict[str, float]]] = {
    "tense": (
        [
            "डर", "खौफ", "दहशत", "खतरा", "साजिश", "अंधेरा", "शीशे", "लाश", "खून",
            "पुलिस", "छुपा", "भाग", "सन्नाटा", "आवाज", "दस्तक", "रहस्य", "धोखा",
            "fear", "dark", "blood", "kill", "trap", "secret", "gun", "shadow",
        ],
        {"pitch": 0.95, "tempo": 0.96, "bgm_db": -12.0, "bass_g": 4.5},
    ),
    "comedy": (
        [
            "हंस", "हँसी", "मजाक", "मज़ाक", "पागल", "बेवकूफ", "जुगाड़", "कॉमेडी",
            "चटपटा", "नौटंकी", "उल्टा", "ठहाका", "funny", "joke", "crazy", "laugh",
        ],
        {"pitch": 1.03, "tempo": 1.03, "bgm_db": -11.5, "bass_g": 1.5},
    ),
    "emotional": (
        [
            "आंसू", "रोया", "रोना", "दर्द", "याद", "माँ", "पिता", "अकेला", "दिल",
            "टूटा", "विदा", "मोहब्बत", "प्यार", "sad", "cry", "tears", "heart",
        ],
        {"pitch": 0.98, "tempo": 0.90, "bgm_db": -12.5, "bass_g": 2.0},
    ),
}


def clean_text(text: str) -> str:
    s = str(text or "")
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    s = re.sub(r"[□▯▭\ufffd]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def read_json(path: pathlib.Path) -> Dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid JSON object in {path}")
    return data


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

    if BOOKS_DIR.exists():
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
            ep_num = int(m.group(1))
            ep_title = clean_text(m.group(2) or f"Episode {ep_num}")
            markers.append((i, ep_num, ep_title))

    episodes: List[Dict[str, object]] = []
    if markers:
        for idx, (start_i, ep_num, ep_title) in enumerate(markers):
            end_i = markers[idx + 1][0] if idx + 1 < len(markers) else len(lines)
            body = "\n".join(lines[start_i + 1 : end_i]).strip()
            para = body_to_single_paragraph(body)
            if para:
                episodes.append({"ep": ep_num, "title": ep_title, "paragraph": para})
    else:
        blocks = [b.strip() for b in re.split(r"\n\s*(?:-{3,}|={3,})\s*\n|\n{2,}", raw) if b.strip()]
        for i, blk in enumerate(blocks):
            para = body_to_single_paragraph(blk)
            if para:
                episodes.append({"ep": i, "title": f"Part {i}", "paragraph": para})

    if not episodes:
        raise ValueError(f"Could not parse any episodes from {book_path}")
    return episodes


def detect_emotion(paragraph: str) -> str:
    low = paragraph.lower()
    scores = {k: 0 for k in EMOTION_RULES}
    for mood, (keywords, _) in EMOTION_RULES.items():
        for kw in keywords:
            if kw in low:
                scores[mood] += 1
    best_mood, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_mood if best_score > 0 else "dramatic"


def build_bgm_track(mood: str, dur: float, out_bgm: pathlib.Path) -> pathlib.Path:
    """Pick custom BGM from assets/bgm/<mood>.* if present, else synthesize mood BGM."""
    out_bgm.parent.mkdir(parents=True, exist_ok=True)
    if BGM_DIR.exists():
        for ext in (".mp3", ".wav", ".m4a", ".ogg"):
            matches = sorted(BGM_DIR.glob(f"{mood}*{ext}"))
            if matches:
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(matches[0]),
                        "-t", f"{dur:.2f}", "-ar", "44100", "-ac", "1", str(out_bgm),
                    ],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return out_bgm

    if mood == "tense":
        expr = "0.22*sin(2*PI*55*t)*(0.5+0.5*sin(2*PI*0.35*t)) + 0.12*sin(2*PI*116.54*t)"
    elif mood == "comedy":
        expr = "0.18*sin(2*PI*261.63*t)*abs(sin(2*PI*2.2*t)) + 0.12*sin(2*PI*392.0*t)*abs(sin(2*PI*1.1*t))"
    elif mood == "emotional":
        expr = "0.18*sin(2*PI*146.83*t) + 0.12*sin(2*PI*220.0*t)*(0.6+0.4*sin(2*PI*0.25*t))"
    else:
        expr = "0.15*sin(2*PI*98.0*t) + 0.08*sin(2*PI*146.83*t)"

    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", f"aevalsrc='{expr}':s=44100:d={dur:.2f}",
            "-af", "lowpass=f=1800,afade=t=in:st=0:d=1.2,afade=t=out:st=" + f"{max(0.0, dur-1.5):.2f}:d=1.5",
            "-ar", "44100", "-ac", "1", str(out_bgm),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return out_bgm


def synth_paragraph_audio(paragraph: str, mood: str, work_dir: pathlib.Path) -> Tuple[pathlib.Path, float]:
    work_dir.mkdir(parents=True, exist_ok=True)
    cfg = EMOTION_RULES.get(mood, ("", {"pitch": 1.0, "tempo": 0.96, "bgm_db": -12.5, "bass_g": 2.5}))[1]
    pitch = cfg["pitch"]
    tempo = cfg["tempo"]
    bgm_db = cfg["bgm_db"]
    bass_g = cfg["bass_g"]

    sentences = [clean_text(s) for s in re.split(r"(?<=[।.!?])\s+", paragraph) if clean_text(s)]
    segments = sentences or [paragraph]

    part_wavs: List[pathlib.Path] = []
    for idx, seg in enumerate(segments):
        mp3_p = work_dir / f"seg_{idx}.mp3"
        wav_p = work_dir / f"seg_{idx}.wav"
        try:
            gTTS(text=seg, lang="hi", tld="co.in", slow=False).save(str(mp3_p))
            # Emotion-shaped voice: asetrate shifts pitch, atempo restores natural cadence
            rate_hz = int(44100 * pitch)
            rel_tempo = max(0.5, min(2.0, tempo / pitch))
            af = (
                f"asetrate={rate_hz},aresample=44100,atempo={rel_tempo:.3f},"
                f"equalizer=f=180:width_type=o:w=1.5:g={bass_g},"
                f"loudnorm=I=-16:TP=-1.5:LRA=11"
            )
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(mp3_p), "-af", af, "-ar", "44100", "-ac", "1", str(wav_p)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception:
            dur_fb = max(2.5, len(seg) * 0.065)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=220:duration={dur_fb:.2f}",
                    "-ar", "44100", "-ac", "1", str(wav_p),
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        part_wavs.append(wav_p)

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

    bgm_wav = build_bgm_track(mood, dur, work_dir / "bgm_full.wav")
    mixed_wav = work_dir / "final_mix.wav"
    fc = (
        f"[0:a]volume=1.0[v];"
        f"[1:a]volume={bgm_db}dB[b];"
        f"[v][b]amix=inputs=2:duration=first:normalize=0:dropout_transition=2,loudnorm=I=-15:TP=-1.5:LRA=11[out]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(voice_wav), "-i", str(bgm_wav),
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


def pick_bg_media(series_idx: int) -> Tuple[str, Optional[pathlib.Path]]:
    gifs = list_priority_gifs()
    if gifs:
        return "gif", gifs[series_idx % len(gifs)]
    jpgs = sorted(BG_DIR.glob("bg_*.jpg")) if BG_DIR.exists() else []
    if jpgs:
        return "jpg", jpgs[series_idx % len(jpgs)]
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


def render_episode(book_path: pathlib.Path, ep: Dict[str, object], total_eps: int, series_idx: int) -> None:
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

    mixed_wav, dur = synth_paragraph_audio(paragraph, mood, work_dir)
    kind, media_path = pick_bg_media(series_idx)
    print(f"EP_RENDER mood={mood} bg_kind={kind} bg_file={media_path.name if media_path else 'proc'} dur={dur:.2f}s")

    merged_p = BUILD_DIR / "merged.mp4"
    if kind == "gif" and media_path is not None:
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},format=yuv420p"
        cmd = [
            "ffmpeg", "-y", "-ignore_loop", "0", "-stream_loop", "-1", "-i", str(media_path),
            "-i", str(mixed_wav), "-vf", vf, "-map", "0:v", "-map", "1:a",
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
            "ffmpeg", "-y", "-loop", "1", "-i", str(img_p), "-i", str(mixed_wav),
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
        "duration_sec": round(dur, 2),
        "bg_kind": kind,
        "bg_file": media_path.name if media_path else "proc",
        "source_book": book_path.name,
    })
    (READY_V2 / "caption.txt").write_text(caption, encoding="utf-8")
    (READY_V2 / "reel.txt").write_text(caption, encoding="utf-8")
    (READY_NEW / "caption.txt").write_text(caption, encoding="utf-8")
    (READY_NEW / "script.txt").write_text(paragraph + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Emotion-aware series-wise book reel engine")
    parser.add_argument("--book", default="", help="Optional book filename inside incoming_books/")
    parser.add_argument("--reset", action="store_true", help="Reset state index to 0")
    parser.add_argument("--advance", action="store_true", help="Advance state index after rendering")
    args = parser.parse_args()

    state = read_json(STATE_PATH) if STATE_PATH.exists() else {"index": 0, "posted_ids": []}
    if args.reset:
        state["index"] = 0
        state["posted_ids"] = []

    book_path = resolve_book_path(state, args.book or None)
    episodes = parse_book_episodes(book_path)

    idx = int(state.get("index", 0)) % len(episodes)
    ep = episodes[idx]

    render_episode(book_path, ep, len(episodes), idx)

    if args.advance:
        state["index"] = (idx + 1) % len(episodes)
    state["current_book"] = book_path.name
    state["active_book"] = book_path.name
    write_json(STATE_PATH, state)

    print(f"BOOK_ENGINE_OK book={book_path.name} series_idx={idx} ep={ep['ep']}/{len(episodes)} out={READY_V2 / 'reel.mp4'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
