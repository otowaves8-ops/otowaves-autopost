const fs = require('fs');
const path = require('path');

const ROOT_DIR = process.cwd();
const READY_DIR = path.join(ROOT_DIR, 'queue', 'ready_v2');
const POSTED_DIR = path.join(ROOT_DIR, 'queue', 'posted');
const QUEUE_FILE = path.join(ROOT_DIR, 'queue', 'queue.json');

const IG_USER_ID = process.env.IG_USER_ID;
const TOKEN = process.env.IG_ACCESS_TOKEN;
const REPO = process.env.GITHUB_REPOSITORY || process.env.REPO_FULL_NAME || 'otowaves8-ops/otowaves-autopost';
const BRANCH = process.env.BRANCH_NAME || 'main';
const DRY_RUN = process.env.DRY_RUN === 'true';

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function loadQueue() {
  if (!fs.existsSync(QUEUE_FILE)) return { items: [] };
  const parsed = JSON.parse(fs.readFileSync(QUEUE_FILE, 'utf8'));
  return Array.isArray(parsed.items) ? parsed : { items: [] };
}

function saveQueue(queue) {
  fs.mkdirSync(path.dirname(QUEUE_FILE), { recursive: true });
  fs.writeFileSync(QUEUE_FILE, JSON.stringify(queue, null, 2) + '\n');
}

async function graphPost(endpoint, payload) {
  const url = `https://graph.facebook.com/v27.0/${endpoint}`;
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok || !data.id) {
    throw new Error(`Meta Graph API error on ${endpoint}: ${JSON.stringify(data)}`);
  }
  return data;
}

async function waitForContainerReady(creationId) {
  for (let i = 0; i < 24; i += 1) {
    const url = `https://graph.facebook.com/v27.0/${creationId}?fields=status_code,status&access_token=${encodeURIComponent(TOKEN)}`;
    const res = await fetch(url);
    const data = await res.json();
    if (data.status_code === 'FINISHED') return;
    if (data.status_code === 'ERROR') {
      throw new Error(`IG media container failed: ${JSON.stringify(data)}`);
    }
    await sleep(5000);
  }
  throw new Error('Timed out waiting for IG Reel media container to finish processing.');
}

async function main() {
  if (!fs.existsSync(READY_DIR)) {
    console.log('Queue directory missing: queue/ready_v2/');
    return;
  }

  const videos = fs
    .readdirSync(READY_DIR)
    .filter((f) => /\.(mp4|mov)$/i.test(f))
    .sort();

  if (videos.length === 0) {
    console.log('Queue is empty. Add an .mp4 or .mov file to queue/ready_v2/.');
    return;
  }

  const videoFile = videos[0];
  const baseName = videoFile.replace(/\.(mp4|mov)$/i, '');
  const captionFile = path.join(READY_DIR, `${baseName}.txt`);

  const queue = loadQueue();
  const queueEntry = queue.items.find((item) => item.file === videoFile && item.status !== 'posted');

  const caption = fs.existsSync(captionFile)
    ? fs.readFileSync(captionFile, 'utf8').trim()
    : queueEntry?.caption || 'Created with AI #Otowaves #Reels';

  const videoUrl = `https://raw.githubusercontent.com/${REPO}/${BRANCH}/queue/ready_v2/${encodeURIComponent(videoFile)}`;

  console.log(`Next Reel: ${videoFile}`);
  console.log(`Video URL: ${videoUrl}`);
  console.log(`Caption: ${caption}`);

  if (DRY_RUN) {
    console.log('DRY_RUN=true - Skipping live Instagram publish.');
    return;
  }

  if (!IG_USER_ID || !TOKEN || !REPO) {
    throw new Error('Missing IG_USER_ID, IG_ACCESS_TOKEN, or GITHUB_REPOSITORY');
  }

  // 1. Create Reels container
  const container = await graphPost(`${IG_USER_ID}/media`, {
    media_type: 'REELS',
    video_url: videoUrl,
    caption,
    access_token: TOKEN,
  });

  // 2. Wait for Meta to finish processing video
  await waitForContainerReady(container.id);

  // 3. Publish Reel
  const published = await graphPost(`${IG_USER_ID}/media_publish`, {
    creation_id: container.id,
    access_token: TOKEN,
  });

  fs.mkdirSync(POSTED_DIR, { recursive: true });
  fs.renameSync(path.join(READY_DIR, videoFile), path.join(POSTED_DIR, videoFile));
  if (fs.existsSync(captionFile)) {
    fs.renameSync(captionFile, path.join(POSTED_DIR, `${baseName}.txt`));
  }

  if (queueEntry) {
    queueEntry.status = 'posted';
    queueEntry.ig_media_id = published.id;
    queueEntry.posted_at = new Date().toISOString();
  } else {
    queue.items.push({
      file: videoFile,
      video_url: videoUrl,
      caption,
      status: 'posted',
      ig_media_id: published.id,
      posted_at: new Date().toISOString(),
    });
  }

  saveQueue(queue);
  console.log(`Published ${videoFile} -> IG Media ID: ${published.id}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
