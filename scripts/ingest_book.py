import json, pathlib, re, sys

try:
    import docx
except Exception:
    docx = None

IN_DIR = pathlib.Path("incoming_books")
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

def parse_universal_script(text: str) -> list[dict]:
    scripts = []
    blocks = re.split(r"(?m)^(?:#+\s*)?(?:Episode|एपिसोड)\s*\d+[:\s\-–]*", text)
    headers = re.findall(r"(?m)^(?:#+\s*)?((?:Episode|एपिसोड)\s*\d+[^\n]*)", text)
    if len(headers) >= 2 and len(blocks) >= 2:
        for i, (hdr, body) in enumerate(zip(headers, blocks[1:]), 1):
            clean_body = " ".join(
                line.strip()
                for line in body.splitlines()
                if line.strip() and not line.strip().startswith("---")
            )
            if len(clean_body) < 15:
                continue
            scripts.append({
                "id": f"EP{str(i).zfill(2)}",
                "hook": hdr.strip()[:60],
                "voice": clean_body,
                "caption": f"{hdr.strip()}\n\n{clean_body[:200]}...\n\n#Otowaves #FacelessReels #HindiStory"
            })
        if scripts:
            return scripts

    paras = [p.strip() for p in re.split(r"\n\s*\n+", text) if len(p.strip()) > 20]
    for i, para in enumerate(paras, 1):
        clean_p = " ".join(para.split())
        scripts.append({
            "id": f"PART{str(i).zfill(2)}",
            "hook": f"PART {str(i).zfill(2)}",
            "voice": clean_p,
            "caption": f"{clean_p[:220]}\n\n#Otowaves #FacelessReels #HindiStory"
        })
    return scripts

def main():
    IN_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(
        [p for p in IN_DIR.iterdir() if p.is_file() and p.suffix.lower() in {".docx", ".txt", ".md"}],
        key=lambda x: x.stat().st_mtime,
    )
    if not files:
        print("No script file in incoming_books/ — keeping existing queue/my_scripts.json")
        sys.exit(0)

    latest = files[-1]
    raw_text = read_file(latest)
    scripts = parse_universal_script(raw_text)
    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_text(json.dumps(scripts, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Auto-ingested {latest.name} -> {len(scripts)} ready-to-post reels in {JSON_OUT}")

if __name__ == "__main__":
    main()
