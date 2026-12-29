import json
import shutil
import os
import subprocess
import sys
from pathlib import Path

HISTORY_PATH = Path("queue/ig_history.json")
OUT_VIDEO = Path("out_reel.mp4")


def load_history() -> dict:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not HISTORY_PATH.exists():
        return {"posted": [], "used_hooks": []}
    raw = HISTORY_PATH.read_text(encoding="utf-8").strip()
    if not raw:
        return {"posted": [], "used_hooks": []}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"posted": [], "used_hooks": []}
    if not isinstance(data, dict):
        return {"posted": [], "used_hooks": []}
    data.setdefault("posted", [])
    data.setdefault("used_hooks", [])
    return data


def save_history(history: dict) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(
        json.dumps(history, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def pick_next_item() -> dict:
    queue_candidates = [
        Path("queue/my_scripts.json"),
        Path("queue/episodes.json"),
    ]
    for qp in queue_candidates:
        if qp.exists():
            raw = qp.read_text(encoding="utf-8").strip()
            if raw:
                try:
                    items = json.loads(raw)
                    if isinstance(items, list) and items:
                        return items[0] if isinstance(items[0], dict) else {"hook": str(items[0])}
                    if isinstance(items, dict):
                        return items
                except json.JSONDecodeError:
                    pass
    return {
        "id": "ep1",
        "hook": "काला चिट्ठा — Episode 1",
        "caption": "काला चिट्ठा — Episode 1 #otowaves #reels",
    }


def render_clean_video(item: dict) -> Path:
    cmd = [
        sys.executable,
        "scripts/render_reel.py",
        "--out",
        str(OUT_VIDEO),
        "--title",
        str(item.get("hook", "")),
        "--duration",
        "12",
    ]
    # Boxes से बचने के लिए text overlay तभी ऑन करें जब explicitly बोला जाए
    if os.environ.get("ENABLE_REEL_TEXT", "false").lower() == "true":
        cmd.append("--enable-text")

    subprocess.run(cmd, check=True)
    return OUT_VIDEO


def publish_to_instagram(video_path: Path, caption: str) -> dict:
    enabled = os.environ.get("PUBLISH_TO_IG", "false").lower() == "true"
    if not enabled:
        print("PUBLISH_TO_IG is not 'true' — skipping Instagram upload for safety.")
        return {"hook": caption[:60], "skipped": True}

    env = os.environ.copy()
    env["REEL_VIDEO_PATH"] = str(video_path)
    env["REEL_CAPTION"] = caption

    ready_dir = Path("queue/ready_v2")
    ready_dir.mkdir(parents=True, exist_ok=True)
    for old_f in ready_dir.glob("*.mp4"):
        old_f.unlink()
    staged = ready_dir / "reel.mp4"
    shutil.copy2(video_path, staged)

    res = subprocess.run(
        ["node", "scripts/publish_v2.js"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.stderr:
        print(res.stderr, file=sys.stderr)
    if res.returncode != 0:
        raise RuntimeError(f"publish_v2.js failed ({res.returncode}): {res.stderr[-500:]}")
    out = (res.stdout or "").strip()
    if out:
        print(out)
    return {"hook": caption[:60], "published": True, "stdout": out[-300:]}

def main() -> None:
    history = load_history()
    item = pick_next_item()
    video_path = render_clean_video(item)

    record = publish_to_instagram(video_path, str(item.get("caption", item.get("hook", ""))))
    hook_val = record.get("hook") or str(item.get("hook", "ep1"))
    history.setdefault("used_hooks", []).append(hook_val)
    history.setdefault("posted", []).append(record)
    save_history(history)
    print("Done. History updated safely.")


if __name__ == "__main__":
    main()
