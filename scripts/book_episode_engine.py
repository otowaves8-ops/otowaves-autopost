#!/usr/bin/env python3
"""
Dynamic Book-Driven Reel Engine (Full Episode, No Line Cap, Karaoke ASS).
Reads full episode narration from incoming_books/<book_file> + queue/book_state.json.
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
READY_NEW = ROOT / "queue" / "ready_new"
READY_V2 = ROOT / "queue" / "ready_v2"
BUILD_DIR = ROOT / "build_new"

HEADING_RE = re.compile(
    r"^\s*(?:#+\s*)?(?:episode|ep|एपिसोड|chapter|भाग)\s*0?(\d{1,3})\b[:\-–—.\s]*(.*)$",
    re.IGNORECASE,
)


def clean_text(text: str) -> str:
    s = str(text or "")
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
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
        candidates = [p, ROOT / p, BOOKS_DIR / p, BOOKS_DIR / p.name]
        for c in candidates:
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


def split_full_episode_chunks(body: str) -> List[str]:
    """Split full episode text into natural narration chunks with NO episode truncation."""
    chunks: List[str] = []
    for raw_line in body.splitlines():
        line = re.sub(r"^\s*(?:[-*•]+|\d+[\.)])\s*", "", raw_line)
        line = clean_text(line)
        if not line or re.fullmatch(r"[-_=*~]{3,}", line):
            continue
        sentences = [clean_text(p) for p in re.split(r"(?<=[।.!?])\s+", line) if clean_text(p)]
        for sent in sentences or [line]:
            if len(sent) <= 180:
                chunks.append(sent)
            else:
                # Break very long paragraphs on commas/clauses so gTTS & captions stay synced
                clauses = [clean_text(c) for c in re.split(r"[,;:]\s*", sent) if clean_text(c)]
                buf = ""
                for cl in clauses:
                    cand = f"{buf} {cl}".strip() if buf else cl
                    if len(cand) <= 160:
                        buf = cand
                    else:
                        if buf:
                            chunks.append(buf)
                        for i in range(0, len(cl), 160):
                            part = cl[i : i + 160].strip()
                            if part:
                                chunks.append(part)
                        buf = ""
                if buf:
                    chunks.append(buf)
    return chunks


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
            chunks = split_full_episode_chunks(body)
            if chunks:
                episodes.append({"ep": ep_num, "title": ep_title, "chunks": chunks})
    else:
        blocks = [b.strip() for b in re.split(r"\n\s*(?:-{3,}|={3,})\s*\n|\n{2,}", raw) if b.strip()]
        for i, blk in enumerate(blocks, start=1):
            chunks = split_full_episode_chunks(blk)
            if chunks:
                episodes.append({"ep": i, "title": f"Part {i}", "chunks": chunks})

    if not episodes:
        raise ValueError(f"Could not parse any episodes from {book_path}")
    return episodes


def find_fonts() -> Tuple[str, str]:
    """Return (hindi_font_path, latin_font_path)."""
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
    if not hindi_font:
        font_root = pathlib.Path("/usr/share/fonts")
        if font_root.exists():
            for fp in sorted(font_root.rglob("*.ttf")):
                n = fp.name.lower()
                if "deva" in n or "lohit" in n or "hindi" in n:
                    hindi_font = str(fp)
                    break

    latin_font = next((p for p in latin_candidates if os.path.exists(p)), hindi_font)
    if not hindi_font:
        hindi_font = latin_font
    return hindi_font, latin_font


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


def build_bg_image(ep_num: int, line_idx: int, out_png: pathlib.Path) -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    bgs = sorted(BG_DIR.glob("bg_*.jpg")) if BG_DIR.exists() else []
    if bgs:
        src = bgs[(ep_num * 7 + line_idx) % len(bgs)]
        im = Image.open(src).convert("RGB")
        scale = max(W / im.width, H / im.height)
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.Resampling.LANCZOS)
        x0 = (im.width - W) // 2
        y0 = (im.height - H) // 2
        im = im.crop((x0, y0, x0 + W, y0 + H))
        im = ImageEnhance.Contrast(im).enhance(1.15)
        im.save(out_png)
        return

    im = Image.new("RGB", (W, H), (16, 16, 22))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.ellipse([-100 + (line_idx % 4) * 120, 500, 780 + (line_idx % 4) * 90, 1380], fill=(255, 200, 0, 75))
    ov = ov.filter(ImageFilter.GaussianBlur(100))
    Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB").save(out_png)


def synth_tts(text: str, mp3_p: pathlib.Path, wav_p: pathlib.Path) -> float:
    mp3_p.parent.mkdir(parents=True, exist_ok=True)
    try:
        gTTS(text=text, lang="hi", tld="co.in", slow=False).save(str(mp3_p))
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(mp3_p),
                "-af", "atempo=1.15,loudnorm=I=-16:TP=-1.5:LRA=11",
                "-ar", "44100", "-ac", "1", str(wav_p),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except Exception:
        fallback_dur = max(2.2, min(8.0, len(text) * 0.06))
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=220:duration={fallback_dur:.2f}",
                "-ar", "44100", "-ac", "1", str(wav_p),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(wav_p)],
        capture_output=True, text=True, check=True,
    )
    try:
        return max(0.8, float(probe.stdout.strip()))
    except Exception:
        return 2.5


def build_karaoke_events(cursor: float, dur: float, text: str) -> List[str]:
    """Generate word-by-word karaoke highlight events across the chunk duration."""
    words = [ass_escape(w) for w in text.split() if ass_escape(w)]
    if not words:
        return []
    # Group into short windows (up to 4 words) so karaoke stays readable on mobile Reels
    events: List[str] = []
    win = 4
    total_w = len(words)
    for start_i in range(0, total_w, win):
        group = words[start_i : start_i + win]
        t0 = cursor + (start_i / total_w) * dur
        t1 = cursor + ((start_i + len(group)) / total_w) * dur
        if t1 <= t0:
            t1 = t0 + 0.25
        span = max(0.2, t1 - t0)
        w_dur = span / len(group)
        for j, active_word in enumerate(group):
            wt0 = t0 + j * w_dur
            wt1 = t1 if j == len(group) - 1 else (t0 + (j + 1) * w_dur)
            parts = []
            for k, w in enumerate(group):
                if k == j:
                    parts.append(f"{{\\c&H00D4FF&\\b1}}{w}{{\\c&HFFFFFF&\\b0}}")
                else:
                    parts.append(w)
            line_ass = " ".join(parts)
            events.append(f"Dialogue: 0,{fmt_ass(wt0)},{fmt_ass(wt1)},Karaoke,,0,0,0,,{line_ass}")
    return events


def render_episode(book_path: pathlib.Path, ep: Dict[str, object], total_eps: int) -> None:
    ep_num = int(ep["ep"])
    ep_title = clean_text(str(ep["title"]))
    chunks: List[str] = list(ep["chunks"])  # type: ignore[arg-type]
    hook_wrapped = "\n".join(textwrap.wrap(chunks[0], width=34)[:2])

    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    lines_dir = BUILD_DIR / "lines"
    lines_dir.mkdir(parents=True, exist_ok=True)
    READY_NEW.mkdir(parents=True, exist_ok=True)

    hindi_font, latin_font = find_fonts()
    karaoke_font_name = "Noto Sans Devanagari" if "NotoSansDevanagari" in hindi_font else (
        "Lohit Devanagari" if "Lohit" in hindi_font else "DejaVu Sans"
    )
    print(f"FONTS hindi={hindi_font} latin={latin_font} ass_style={karaoke_font_name}")

    clips: List[pathlib.Path] = []
    ass_events: List[str] = []
    cursor = 0.0

    for i, text_hi in enumerate(chunks):
        mp3_p = lines_dir / f"line_{i}.mp3"
        wav_p = lines_dir / f"line_{i}.wav"
        img_p = lines_dir / f"bg_{i}.png"
        clip_p = lines_dir / f"clip_{i}.mp4"

        dur = synth_tts(text_hi, mp3_p, wav_p)
        build_bg_image(ep_num, i, img_p)

        ass_events.extend(build_karaoke_events(cursor, dur, text_hi))
        cursor += dur

        frames = max(1, int(math.ceil(dur * FPS)))
        vf = (
            f"scale=1220:2168,"
            f"zoompan=z='1.0+0.04*on/{frames}':x='iw/2-(iw/zoom/2)+14*sin(on/26)':y='ih/2-(ih/zoom/2)+12*cos(on/30)':"
            f"d={frames}:s={W}x{H}:fps={FPS},format=yuv420p"
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-i", str(img_p), "-i", str(wav_p),
                "-vf", vf, "-map", "0:v", "-map", "1:a",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.2f}", str(clip_p),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        clips.append(clip_p)

    concat_p = lines_dir / "concat.txt"
    concat_p.write_text("".join(f"file '{c.resolve()}'\n" for c in clips), encoding="utf-8")
    merged_p = BUILD_DIR / "merged.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_p), "-c", "copy", str(merged_p)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    ass_p = BUILD_DIR / "words.ass"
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

    overlay_meta = {
        "episode": f"Episode {ep_num}",
        "title": book_title,
        "left_title": "OTOWAVES",
        "left_sub": "PRODUCTION",
        "right_title": "PAARTH WADHWA",
        "right_sub": "DIRECTOR",
        "hook": chunks[0],
        "chunks_count": len(chunks),
        "duration_sec": round(cursor, 2),
        "source_book": book_path.name,
    }
    caption = (
        f"Book: {book_title}\n"
        f"Episode: एपिसोड {ep_num:02d}: {ep_title} ({ep_num}/{total_eps})\n"
        f"Production: Otowaves\n"
        f"Director: Paarth Wadhwa\n\n"
        f"#Otowaves #KachchaChittha #HindiStories #Reels\n"
    )
    write_json(READY_V2 / "overlay.json", overlay_meta)
    (READY_V2 / "caption.txt").write_text(caption, encoding="utf-8")
    (READY_V2 / "reel.txt").write_text(caption, encoding="utf-8")
    (READY_NEW / "caption.txt").write_text(caption, encoding="utf-8")
    (READY_NEW / "script.txt").write_text("\n".join(chunks) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Full-episode dynamic book reel builder")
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

    render_episode(book_path, ep, len(episodes))

    if args.advance:
        state["index"] = (idx + 1) % len(episodes)
    state["current_book"] = book_path.name
    state["active_book"] = book_path.name
    write_json(STATE_PATH, state)

    print(f"BOOK_ENGINE_OK book={book_path.name} episode={ep['ep']}/{len(episodes)} chunks={len(ep['chunks'])} out={READY_V2 / 'reel.mp4'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
