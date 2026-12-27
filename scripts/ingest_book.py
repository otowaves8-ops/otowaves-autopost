cat << 'EOF' > scripts/ingest_book.py
import json, pathlib, re, sys

try:
    import docx
except Exception:
    docx = None

IN_DIR = pathlib.Path("incoming_books")
TXT_OUT = pathlib.Path("prompts/kachcha_chittha_80_prompts.txt")
JSON_OUT = pathlib.Path("queue/my_scripts.json")

def read_file(p: pathlib.Path) -> str:
    ext = p.suffix.lower()
    if ext in {".txt", ".md"}:
        return p.read_text(encoding="utf-8", errors="ignore")
    if ext == ".docx" and docx is not None:
        d = docx.Document(str(p))
        parts = [para.text for para in d.paragraphs if para.text.strip()]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n".join(parts)
    raise RuntimeError(f"Unsupported or missing parser for {p.name}. Upload .txt/.md or install python-docx.")

def main():
    IN_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(
        [p for p in IN_DIR.iterdir() if p.is_file() and p.suffix.lower() in {".docx", ".txt", ".md"}],
        key=lambda x: x.stat().st_mtime,
    )
    if not files:
        print("No book file in incoming_books/")
        sys.exit(0)
    latest = files[-1]
    text = read_file(latest)
    TXT_OUT.parent.mkdir(parents=True, exist_ok=True)
    TXT_OUT.write_text(text, encoding="utf-8")

    entries, cur_ep = [], "Kachcha Chittha"
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"^Episode\s+\d+\s*:", s):
            cur_ep = s
        elif re.match(r"^Clip\s+\d+\s*\([^)]+\)\s*\|", s):
            entries.append({"ep": cur_ep, "header": s, "hindi": "", "prompt": [s]})
        elif entries and s.startswith("LIP-SYNC (Hindi):"):
            q = re.findall(r'"([^"]+)"', s)
            entries[-1]["hindi"] = q[0] if q else s.split(":", 1)[1].strip()
            entries[-1]["prompt"].append(s)
        elif entries and s:
            entries[-1]["prompt"].append(s)

    scripts = []
    for i, e in enumerate(entries, 1):
        ep_m = re.search(r"Episode\s+(\d+)", e["ep"])
        cl_m = re.search(r"Clip\s+(\d+)", e["header"])
        tag = f"E{(ep_m.group(1) if ep_m else str(i)).zfill(2)}C{cl_m.group(1) if cl_m else '0'}"
        hook = f"{tag}: {e['ep'].split(':', 1)[-1].strip()}"[:60]
        voice = e["hindi"] or e["header"]
        scripts.append({
            "id": tag,
            "hook": hook,
            "voice": voice,
            "caption": f"{voice}\n\n#KachchaChittha #Otowaves #FacelessReels #HindiDrama",
            "video_prompt": "\n".join(e["prompt"]),
        })

    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_text(json.dumps(scripts, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Ingested {latest.name} -> {len(scripts)} clips in {JSON_OUT}")

if __name__ == "__main__":
    main()
EOF
python scripts/ingest_book.py && ls -la queue/ready_v2/ && git add scripts/ingest_book.py queue/my_scripts.json prompts/ && git commit -m "Fix ingest_book.py and ingest Kachcha Chittha" && git push
