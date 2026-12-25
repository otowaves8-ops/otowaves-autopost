import fs from "fs";
import path from "path";

const GEMINI_API_KEY = process.env.GEMINI_API_KEY;
const READY_DIR = path.join(process.cwd(), "queue/ready");
const QUEUE_FILE = path.join(process.cwd(), "queue/queue.json");
const SKILL_FILE = path.join(process.cwd(), "skills/insta-hook.md");

if (!GEMINI_API_KEY) {
  console.error("Missing GEMINI_API_KEY secret.");
  process.exit(1);
}

const skillRules = fs.existsSync(SKILL_FILE)
  ? fs.readFileSync(SKILL_FILE, "utf-8")
  : "Write a punchy Hinglish Instagram Reel hook, 2-line story caption, CTA, and 10 relevant hashtags.";

let queue = [];
if (fs.existsSync(QUEUE_FILE)) {
  queue = JSON.parse(fs.readFileSync(QUEUE_FILE, "utf-8"));
}

const videoFiles = fs.existsSync(READY_DIR)
  ? fs.readdirSync(READY_DIR).filter((f) => f.endsWith(".mp4")).sort()
  : [];

const existingFiles = new Set(queue.map((item) => item.file));

async function generateCaption(filename) {
  // Turns "ep02_karna_entry.mp4" into "ep02 karna entry"
  const topic = filename.replace(/\.mp4$/i, "").replace(/[_-]+/g, " ");

  const prompt = `
Follow these skill instructions strictly:
${skillRules}

Generate the final Instagram Reel caption (hook + short body + CTA + AI note + hashtags) for the video titled: "${topic}".
Return ONLY the ready-to-post caption text with no extra explanations or markdown fences.
`.trim();

  const url = `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${GEMINI_API_KEY}`;
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      contents: [{ parts: [{ text: prompt }] }],
    }),
  });

  if (!res.ok) {
    throw new Error(`Gemini API error: ${res.status} ${await res.text()}`);
  }

  const data = await res.json();
  return data.candidates?.[0]?.content?.parts?.[0]?.text?.trim() || "";
}

async function run() {
  let added = 0;

  for (const file of videoFiles) {
    if (existingFiles.has(file)) continue;

    console.log(`Generating AI caption for: ${file}`);
    const caption = await generateCaption(file);

    queue.push({
      file,
      status: "ready",
      caption,
      createdAt: new Date().toISOString(),
    });
    added++;
  }

  if (added > 0) {
    fs.writeFileSync(QUEUE_FILE, JSON.stringify(queue, null, 2));
    console.log(`Added ${added} new video(s) with AI captions to queue.json.`);
  } else {
    console.log("No new videos found in queue/ready/.");
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
