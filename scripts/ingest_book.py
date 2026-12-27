import hashlib, json, pathlib, re, sys

try:
    import docx
except Exception:
    docx = None

IN_DIR = pathlib.Path("incoming_books")
STATE_FILE = pathlib.Path("queue/book_state.json")
HISTORY_FILE = pathlib.Path("queue/ig_history.json")
JSON_OUT = pathlib.Path("queue/my_scripts.json")

def read_file(p: pathlib.Path) -> str:
    ext = p.suffix.lower()
    if ext in {".txt", ".md"}:
        return p.read_text(encoding="utf-8", errors="ignore")
    if ext == ".docx" and docx is not None:
        d = docx.Document(str(p))
        parts = [para.text.strip() for para in d.paragraphs if para.text.strip()]
        return "\n\n".join(parts)
    raise RuntimeError(f"Unsupported file format: {p.name}")

def file_sig(p: pathlib.Path) -> str:
    h = hashlib.sha256(p.read_bytes()).hexdigest()[:12]
    return f"{p.name}:{h}"

def parse_universal_script(text: str, book_key: str) -> list[dict]:
    scripts = []
    blocks = re.split(r"(?m)^(?:#+\s*)?(?:Episode|एपिसोड)\s*\d+[:\s\-–]*", text)
    headers = re.findall(r"(?m)^(?:#+\s*)?((?:Episode|एपिसोड)\s*\d+[^\n]*)", text)
    if len(headers) >= 2 and len(blocks) >= 2:
        total = len(headers)
        for i, (hdr, body) in enumerate(zip(headers, blocks[1:]), 1):
            clean_body = " ".join(
                line.strip()
                for line in body.splitlines()
                if line.strip() and not line.strip().startswith("---")
            )
            if len(clean_body) < 15:
                continue
            ep_id = f"{book_key}:EP{str(i).zfill(3)}"
            scripts.append({
                "id": ep_id,
                "book": book_key,
                "index": i,
                "total": total,
                "hook": f"[{ep_id}] {hdr.strip()[:50]}",
                "voice": clean_body,
                "caption": f"{hdr.strip()} ({i}/{total})\n\n{clean_body[:200]}...\n\n#Otowaves #FacelessReels #HindiStory",
            })
        if scripts:
            return scripts

    paras = [p.strip() for p in re.split(r"\n\s*\n+", text) if len(p.strip()) > 20]
    total = len(paras)
    for i, para in enumerate(paras, 1):
        clean_p = " ".join(para.split())
        ep_id = f"{book_key}:PART{str(i).zfill(3)}"
        scripts.append({
            "id": ep_id,
            "book": book_key,
            "index": i,
            "total": total,
            "hook": f"[{ep_id}] ({i}/{total})",
            "voice": clean_p,
            "caption": f"Part {i}/{total}\n\n{clean_p[:200]}\n\n#Otowaves #FacelessReels #HindiStory",
        })
    return scripts

def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"active_book": None, "completed_books": [], "posted_ids": []}

def sync_posted_ids(state: dict) -> set[str]:
    posted = set(state.get("posted_ids", []))
    if HISTORY_FILE.exists():
        hist = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        for h in hist.get("used_hooks", []):
            m = re.search(r"\[([^\]]+)\]", str(h))
            if m:
                posted.add(m.group(1))
    state["posted_ids"] = sorted(posted)
    return posted

def main():
    IN_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)

    state = load_state()
    posted = sync_posted_ids(state)
    completed = set(state.get("completed_books", []))

    books = sorted(
        [p for p in IN_DIR.iterdir() if p.is_file() and p.suffix.lower() in {".docx", ".txt", ".md"}],
        key=lambda x: x.stat().st_mtime,
    )

    chosen = None
    chosen_items = []
    chosen_total = 0

    # 1. Pehle active_book
