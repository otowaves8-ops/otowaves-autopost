const fs = require('fs');
const path = require('path');

const API_VER = process.env.META_API_VERSION || 'v21.0';
const IG_USER_ID = process.env.IG_USER_ID;
const TOKEN = process.env.IG_ACCESS_TOKEN;
const REPO = process.env.GITHUB_REPOSITORY; // e.g. otowaves8-ops/otowaves-autopost
const BRANCH = process.env.BRANCH || 'main';
const DRY_RUN = process.env.DRY_RUN !== 'false';

const READY_DIR = path.join(process.cwd(), 'queue', 'ready');
const POSTED_DIR = path.join(process.cwd(), 'queue', 'posted');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function graphPost(endpoint, params) {
  const url = `https://graph.facebook.com/${API_VER}/${endpoint}`;
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ ...params, access_token: TOKEN }),
  });
  const data = await res.json();
  if (!res.ok || data.error) {
    throw new Error(`Graph POST failed: ${JSON.stringify(data)}`);
  }
  return data;
}

async function graphGet(endpoint, params = {}) {
  const qs = new URLSearchParams({ ...params, access_token: TOKEN });
  const url = `https://graph.facebook.com/${API_VER}/${endpoint}?${qs}`;
  const res = await fetch(url);
  const data = await res.json();
  if (!res.ok || data.error) {
    throw new Error(`Graph GET failed: ${JSON.stringify(data)}`);
  }
  return data;
}

async function main() {
  if (!fs.existsSync(READY_DIR)) {
    console.log('No queue/ready folder found.');
    return;
  }

  const videos = fs.readdirSync(READY_DIR)
    .filter((f) => f.toLowerCase().endsWith('.mp4'))
    .sort();

  if (videos.length === 0) {
    console.log('Queue is empty. Add an .mp4 file to queue/ready/.');
    return;
  }

  const videoFile = videos[0];
  const baseName = videoFile.replace(/\.mp4$/i, '');
  const captionFile = path.join(READY_DIR, `${baseName}.txt`);
  const caption = fs.existsSync(captionFile)
    ? fs.readFileSync(captionFile, 'utf8').trim()
    : 'Created with AI #Otowaves #Reels';

  const videoUrl = `https://raw.githubusercontent.com/${REPO}/${BRANCH}/queue/ready/${encodeURIComponent(videoFile)}`;
  console.log(`Next Reel: ${videoFile}`);
  console.log(`Video URL: ${videoUrl}`);
  console.log(`Caption: ${caption}`);

  if (DRY_RUN) {
    console.log('DRY_RUN=true — Skipping live Instagram publish.');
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
    share_to_feed: 'true',
  });
  console.log(`Container created: ${container.id}`);

  // 2. Poll until video finishes processing
  let status = 'IN_PROGRESS';
  for (let i = 0; i < 20; i++) {
    await sleep(10000);
    const check = await graphGet(container.id, { fields: 'status_code' });
    status = check.status_code;
    console.log(`Processing status (${i + 1}/20): ${status}`);
    if (status === 'FINISHED') break;
    if (status === 'ERROR') throw new Error('Instagram video processing failed.');
  }
  if (status !== 'FINISHED') {
    throw new Error(`Timed out waiting for Reel processing. Last status: ${status}`);
  }

  // 3. Publish Reel
  const published = await graphPost(`${IG_USER_ID}/media_publish`, {
    creation_id: container.id,
  });
  console.log(`=== PUBLISHED REEL ID: ${published.id} ===`);

  // 4. Move to queue/posted so it won't post again
  fs.mkdirSync(POSTED_DIR, { recursive: true });
  fs.renameSync(path.join(READY_DIR, videoFile), path.join(POSTED_DIR, videoFile));
  if (fs.existsSync(captionFile)) {
    fs.renameSync(captionFile, path.join(POSTED_DIR, `${baseName}.txt`));
  }
}

main().catch((err) => {
  console.error(err.message);
  process.exit(1);
});
