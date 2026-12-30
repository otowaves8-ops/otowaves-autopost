import json, pathlib, re

ROOT = pathlib.Path(__file__).resolve().parent.parent
BOOKS_DIR = ROOT / "incoming_books"
STATE_PATH = ROOT / "queue" / "book_state.json"
OUT_SCRIPT = ROOT / "queue" / "ready_new" / "script.txt"
OUT_CAPTION_NEW = ROOT / "queue" / "ready_new" / "caption.txt"
OUT_CAPTION_V2 = ROOT / "queue" / "ready_v2" / "caption.txt"

PRODUCTION = "Otowaves"
DIRECTOR = "Paarth Wadhwa"

def parse_episodes(text: str):
    parts = re.split(r"(?m)^(?=एपिसोड\s+\d+\s*:)", text.strip())
    episodes = [p.strip() for p in parts if p.strip()]
    if len(episodes) <= 1:
        episodes = [p.strip() for p in text.strip().split("\n\n") if p.strip()]
    return episodes

def format_book_title(filename: str) -> str:
    stem = pathlib.Path(filename).stem.replace("_", " ").strip()
    return re.sub(r"\s+\d+\s*Episodes?$", "", stem, flags=re.I).strip()

def extract_ep_label(ep_text: str, fallback_num: int, total: int) -> str:
    m = re.match(r"^(एपिसोड\s*\d+\s*:\s*[^\n]+)", ep_text.strip())
    if m:
        return f"{m.group(1).strip()} ({fallback_num}/{total})"
    return f"Episode {fallback_num}/{total}"

def main():
    books = sorted(BOOKS_DIR.glob("*.txt"))
    if not books:
        raise SystemExit("No .txt books found in incoming_books/")

    state = {"current_book": books[0].name, "index": 0, "completed_books": []}
    if STATE_PATH.exists():
        state.update(json.loads(STATE_PATH.read_text(encoding="utf-8")))

    book_names = [b.name for b in books]
    if state["current_book"] not in book_names:
        state["current_book"] = books[0].name
        state["index"] = 0

    book_path = ROOT / "incoming_books" / state["current_book"]
    episodes = parse_episodes(book_path.read_text(encoding="utf-8"))

    if state["index"] >= len(episodes):
        if state["current_book"] not in state["completed_books"]:
            state["completed_books"].append(state["current_book"])
        cur_i = book_names.index(state["current_book"])
        next_i = (cur_i + 1) % len(book_names)
        state["current_book"] = book_names[next_i]
        state["index"] = 0
        book_path = ROOT / "incoming_books" / state["current_book"]
        episodes = parse_episodes(book_path.read_text(encoding="utf-8"))

    ep_num = state["index"] + 1
    ep_text = episodes[state["index"]]
    book_title = format_book_title(state["current_book"])
    ep_label = extract_ep_label(ep_text, ep_num, len(episodes))

    OUT_SCRIPT.write_text(ep_text + "\n", encoding="utf-8")

    caption = (
        f"Book: {book_title}\n"
        f"Episode: {ep_label}\n"
        f"Production: {PRODUCTION}\n"
        f"Director: {DIRECTOR}\n\n"
        f"#Otowaves #KachchaChittha #HindiStories #Reels"
    )
    OUT_CAPTION_NEW.write_text(caption + "\n", encoding="utf-8")
    OUT_CAPTION_V2.write_text(caption + "\n", encoding="utf-8")

    print(f"BOOK={book_title} | EPISODE={ep_num}/{len(episodes)} | PRODUCTION={PRODUCTION} | DIRECTOR={DIRECTOR}")


    overlay_path = OUT_SCRIPT.parent.parent / "ready_v2" / "overlay.json"
    overlay_path.write_text(json.dumps({
        "episode": f"Episode {ep_num}",
        "title": book_title,
        "left_title": PRODUCTION.upper(),
        "left_sub": "PRODUCTION",
        "right_title": DIRECTOR.upper(),
        "right_sub": "DIRECTOR",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    state["index"] += 1
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

if __name__ == "__main__":
    main()
