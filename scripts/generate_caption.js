const fs = require('fs');
const path = require('path');

const VIDEO_EXTS = new Set(['.mp4', '.mov']);
const rootDir = process.cwd();
const readyDir = path.join(rootDir, 'queue', 'ready');
const queueDir = path.join(rootDir, 'queue');
const queuePath = path.join(queueDir, 'queue.json');
const skillPath = path.join(rootDir, 'skills', 'insta-hook.md');

function loadQueue() {
  if (!fs.existsSync(queuePath)) return { items: [] };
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

function parseNameContext(fileName) {
  const stem = fileName.replace(/\.[^.]+$/, '');
  const isHashOnly = /^(authenticated_video_)?[0-9a-f]{16,}$/i.test(stem);
  const readableTitle = isHashOnly
    ? 'Untitled reel (no topic in filename)'
    : stem.replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim();

  return { stem, readableTitle, isHashOnly };
}

function buildRawVideoUrl(fileName) {
  const repo = process.env.REPO_FULL_NAME || process.env.GITHUB_REPOSITORY || 'otowaves8-ops/otowaves-autopost';
  const branch = process.env.BRANCH_NAME || 'main';
  return `https://raw.githubusercontent.com/${repo}/${branch}/queue/ready/${encodeURIComponent(fileName)}`;
}

async function generateCaptionWithGemini(fileName, item, skillRules) {
  const apiKey = process.env.GEMINI_API_KEY;
  const { readableTitle, isHashOnly } = parseNameContext(fileName);
  const topicNote = item?.topic || item?.notes || '';

  const fallback = isHashOnly && !topicNote
    ? `Naya AI cut ready hai.\n\nKaunsa frame sabse best laga? Comment mein batao.\n\n#otowaves #reelsindia #aivisuals #creator`
    : `${topicNote || readableTitle}\n\nIs vibe ke baare mein aapka kya kehna hai?\n\n#otowaves #reelsindia #storytelling`;

  if (!apiKey) return fallback;

  const prompt = [
    skillRules,
    '',
    `Filename: ${fileName}`,
    `Decoded name: ${readableTitle}`,
    `Is hash-only filename: ${isHashOnly ? 'yes' : 'no'}`,
    `Optional topic/notes: ${topicNote || 'none'}`,
    'Write one ready-to-post Instagram Reel caption.',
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
      topic: '',
      caption: '',
      created_at: new Date().toISOString(),
    };
    queue.items.push(item);
  }

  const stem = fileName.replace(/\.[^.]+$/, '');
  const sidecarPath = path.join(readyDir, `${stem}.txt`);
  item.caption = await generateCaptionWithGemini(fileName, item, skillRules);
  item.video_url = item.video_url || buildRawVideoUrl(fileName);
  item.updated_at = new Date().toISOString();

  fs.writeFileSync(sidecarPath, item.caption + '\n');
  fs.writeFileSync(queuePath, JSON.stringify(queue, null, 2) + '\n');
  console.log(`Prepared name-based caption for ${fileName}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
