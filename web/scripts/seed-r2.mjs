#!/usr/bin/env node
/**
 * seed:r2 — upload dist/r2/*.json shard files to the sf-ledger-data R2 bucket.
 * Local dev state for `wrangler dev` by default; --remote only when a deploy
 * is authorized through /ship.
 *
 * Local miniflare state is a single sqlite file: parallel `wrangler r2 object
 * put --local` processes contend on it and 500 (verified 2026-09-29), so local
 * seeds run at CONCURRENCY=2 with per-file retries and a resume state file.
 * The state file records each uploaded file's content hash, so a rebuilt
 * shard under the same name is uploaded again.
 *
 * Usage: npm run seed:r2 [-- --remote]
 */
import { readdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";

const WEB = join(fileURLToPath(new URL(".", import.meta.url)), "..");
const R2DIR = join(WEB, "dist", "r2");
const remote = process.argv.includes("--remote");
const CONCURRENCY = remote ? 8 : 2;
const MAX_RETRIES = remote ? 8 : 4;
const STATE = join(WEB, "dist", "r2", remote ? ".seed-remote.json" : ".seed-local.json");

const files = readdirSync(R2DIR).filter((f) => f.endsWith(".json") && !f.startsWith(".")).sort();
const sha16 = (f) => createHash("sha256").update(readFileSync(join(R2DIR, f))).digest("hex").slice(0, 16);
const current = new Map(files.map((f) => [f, sha16(f)]));
let seeded = new Map(); // file name -> sha16 of the uploaded content
try {
  // An older state file is a list of names with no hashes: nothing in it can be trusted.
  const state = existsSync(STATE) ? JSON.parse(readFileSync(STATE, "utf8")) : {};
  if (!Array.isArray(state)) seeded = new Map(Object.entries(state));
} catch { /* start fresh */ }
const saveState = () => writeFileSync(STATE, JSON.stringify(Object.fromEntries(seeded)));
const pending = files.filter((f) => seeded.get(f) !== current.get(f));
// Forget the old hashes first: a run that stops half way must not leave them claiming a match.
for (const f of pending) seeded.delete(f);
saveState();
console.log(`[seed:r2] uploading ${pending.length}/${files.length} objects to sf-ledger-data ${remote ? "(remote)" : "(local)"} ...`);

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

function putOnce(f) {
  return new Promise((resolve, reject) => {
    const args = ["wrangler", "r2", "object", "put", `sf-ledger-data/${f}`, "--file", join(R2DIR, f)];
    args.push(remote ? "--remote" : "--local");
    execFile("npx", args, { cwd: WEB, timeout: 180000 }, (err) => (err ? reject(err) : resolve(f)));
  });
}

async function put(f) {
  for (let attempt = 1; attempt <= MAX_RETRIES; attempt++) {
    try {
      await putOnce(f);
      return;
    } catch (e) {
      if (attempt === MAX_RETRIES) throw e;
      await sleep(2000 * attempt);
    }
  }
}

let done = 0;
const queue = [...pending];
async function worker() {
  while (queue.length) {
    const f = queue.shift();
    await put(f);
    seeded.set(f, current.get(f));
    done++;
    if (done % 25 === 0 || done === pending.length) {
      saveState();
      console.log(`[seed:r2] ${done}/${pending.length}`);
    }
  }
}
await Promise.all(Array.from({ length: CONCURRENCY }, worker));
saveState();
console.log(`[seed:r2] DONE ${done}/${pending.length} (total tracked ${seeded.size}/${files.length})`);
