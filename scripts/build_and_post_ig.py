def _load_history(path_str='queue/ig_history.json'):
    import json, pathlib
    hp = pathlib.Path(path_str)
    if not hp.exists():
        return {'posted': []}
    raw = hp.read_text(encoding='utf-8').strip()
    if not raw:
        return {'posted': []}
    try:
        data = json.loads(raw)
        return data if isinstance(data, (dict, list)) else {'posted': []}
    except Exception:
        return {'posted': []}

import json, os, subprocess, time, uuid, requests

SCRIPTS_PATH = "queue/my_scripts.json"
HISTORY_PATH = "queue/ig_history.json"

os.makedirs("queue", exist_ok=True)
if not os.path.exists(HISTORY_PATH):
    with open(HISTORY_PATH, "w") as f:
        json.dump({"used_hooks": []}, f)

with open(HISTORY_PATH, encoding="utf-8") as f:
    history = _load_history('queue/ig_history.json')
used = set(history.get("used_hooks", []))

def pick_from_user_scripts():
    if not os.path.exists(SCRIPTS_PATH):
        return None
    with open(SCRIPTS_PATH, encoding="utf-8") as f:
        items = json.load(f)
    for item in items:
        hook = (item.get("hook") or "").strip()
        voice = (item.get("voice") or "").strip()
        caption = (item.get("caption") or "#otowaves #reels").strip()
        if hook and voice and hook not in used:
            return {"hook": hook, "voice": voice, "caption": caption}
    return None

def make_script_fallback():
    key = os.environ.get("GEMINI_API_KEY", "")
    avoid = ", ".join(history["used_hooks"][-15:])
    if key:
        try:
            prompt = (
                f"Ek short faceless Instagram Reel ke liye Hinglish/Hindi mein 1 line hook (max 8 words), "
                f"35-45 words ka crisp voiceover, aur 5 hashtags do. In topics se alag ho: {avoid}. "
                f'JSON format: {{"hook":"...","voice":"...","caption":"..."}}'
            )
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=25,
            )
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            start, end = txt.find("{"), txt.rfind("}") + 1
            parsed = json.loads(txt[start:end])
            if parsed.get("hook") not in used:
                return parsed
        except Exception:
            pass
    return {
        "hook": "Ek chhoti aadat badalti hai game",
        "voice": "Bade badlav aksar shor nahi machate. Roz sirf das minute apne kaam ko do, teen mahine baad log poochenge yeh kaise hua.",
        "caption": "Roz ka consistency hi asli edge hai. #otowaves #hindiReels #mindset #faceless #dailygrowth",
    }

data = pick_from_user_scripts() or make_script_fallback()

tag = "faceless-media"
fname = f"reel-{uuid.uuid4().hex[:8]}.mp4"
mp3_path, mp4_path = "/tmp/voice.mp3", f"/tmp/{fname}"

# 1. Voice
subprocess.run(
    ["edge-tts", "--voice", "hi-IN-MadhurNeural", "--text", data["voice"], "--write-media", mp3_path],
    check=True,
)

# 2. 9:16 Video
safe_hook = data["hook"].replace(":", "").replace("'", "").replace('"', "")
subprocess.run(
    [
        "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=#0d0f14:s=1080x1920:r=30",
        "-i", mp3_path,
        "-vf", f"drawtext=text='{safe_hook}':fontcolor=white:fontsize=64:x=(w-text_w)/2:y=(h-text_h)/2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", mp4_path,
    ],
    check=True,
)

# 3. GitHub Release asset for public video_url
gh_headers = {
    "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
    "Accept": "application/vnd.github+json",
}
repo = os.environ["REPO"]
rel = requests.get(f"https://api.github.com/repos/{repo}/releases/tags/{tag}", headers=gh_headers)
if rel.status_code == 404:
    rel = requests.post(f"https://api.github.com/repos/{repo}/releases", headers=gh_headers, json={"tag_name": tag, "name": tag})
rel.raise_for_status()
upload_url = rel.json()["upload_url"].split("{")[0]

with open(mp4_path, "rb") as f:
    asset = requests.post(
        f"{upload_url}?name={fname}",
        headers={**gh_headers, "Content-Type": "video/mp4"},
        data=f.read(),
    )
asset.raise_for_status()
video_url = asset.json()["browser_download_url"]

# 4. Publish to Instagram Reels
ig_user, ig_tok = os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
create = requests.post(
    f"https://graph.facebook.com/v21.0/{ig_user}/media",
    data={"media_type": "REELS", "video_url": video_url, "caption": data["caption"], "access_token": ig_tok},
)
create.raise_for_status()
creation_id = create.json()["id"]

for _ in range(25):
    time.sleep(6)
    st = requests.get(
        f"https://graph.facebook.com/v21.0/{creation_id}",
        params={"fields": "status_code", "access_token": ig_tok},
    ).json()
    if st.get("status_code") == "FINISHED":
        break

pub = requests.post(
    f"https://graph.facebook.com/v21.0/{ig_user}/media_publish",
    data={"creation_id": creation_id, "access_token": ig_tok},
)
pub.raise_for_status()

history.setdefault('used_hooks', []).append(data["hook"])
with open(HISTORY_PATH, "w", encoding="utf-8") as f:
    json.dump(history, f, ensure_ascii=False, indent=2)

print("Published hook:", data["hook"])
print("Video URL:", video_url)
