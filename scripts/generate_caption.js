const fs = require('fs');
const path = require('path');

const VIDEO_EXTS = new Set(['.mp4', '.mov']);
const rootDir = process.cwd();
const readyDir = path.join(rootDir, 'queue', 'ready');
const queueDir = path.join(rootDir, 'queue');
const queuePath = path.join(queueDir, 'queue.json');
const skillPath = path.join(rootDir, 'skills', 'insta-hook.md');

function loadQueue() {
  if (!fs.existsSync(queuePath)) {
    return { items: [] };
  }
  const parsed = JSON.parse(fs.readFileSync(queuePath, 'utf8'));
  return Array.isArray(parsed.items) ? parsed : { items: [] };
}

function getReadyFiles() {
  if (!fs.existsSync(readyDir)) return [];
  return fs
    .readdirSync(readyDir)
    .filter((file) => VIDEO_EXTS.has(path.extname(file).toLowerCase()))
    .sort();
}

function buildRawVideoUrl(fileName) {
  const repo = process.env.REPO_FULL_NAME || 'otowaves8-ops/otowaves-autopost';
  const branch = process.env.BRANCH_NAME || 'main';
  return `https://raw.githubusercontent.com/${repo}/${branch}/queue/ready/${encodeURIComponent(fileName)}`;
}

async function generateCaptionWithGemini(fileName, skillRules) {
  const apiKey = process.env.GEMINI_API_KEY;
  const fallback = `${fileName.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ')}\n\nKaunsa part sabse interesting laga? Comment mein batao.\n\n#otowaves #mahabharat #reelsindia #storytelling`;

  if (!apiKey) return fallback;

  const prompt = [
    skillRules,
    '',
    `Video filename: ${fileName}`,
    'Write one ready-to-post Instagram Reel caption following the rules above.',
  ].join('\n');

  const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key=${encodeURIComponent(apiKey)}`;
  const res = await fetch(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      contents: [{ parts: [{ text: prompt }] }],
    }),
  });

  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`Gemini API error (${res.status}): ${errText}`);
  }

  const data = await res.json();
  const text = data?.candidates?.[0]?.content?.parts?.[0]?.text?.trim();
  return text || fallback;
}

async function main() {
  fs.mkdirSync(queueDir, { recursive: true });
  const queue = loadQueue();
  const readyFiles = getReadyFiles();
  const skillRules = fs.existsSync(skillPath) ? fs.readFileSync(skillPath, 'utf8') : '';

  if (readyFiles.length === 0) {
    console.log('No .mp4 or .mov files found in queue/ready/.');
    fs.writeFileSync(queuePath, JSON.stringify(queue, null, 2) + '\n');
    return;
  }

  const fileName = readyFiles[0];
  let item = queue.items.find((entry) => entry.file === fileName && entry.status !== 'posted');

  if (!item) {
    item = {
      file: fileName,
      ext: path.extname(fileName).toLowerCase(),
      video_url: buildRawVideoUrl(fileName),
      status: 'ready',
      caption: '',
      created_at: new Date().toISOString(),
    };
    queue.items.push(item);
  }

  item.caption = await generateCaptionWithGemini(fileName, skillRules);
  item.video_url = item.video_url || buildRawVideoUrl(fileName);
  item.updated_at = new Date().toISOString();

  fs.writeFileSync(queuePath, JSON.stringify(queue, null, 2) + '\n');
  console.log(`Prepared caption for ${fileName}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
