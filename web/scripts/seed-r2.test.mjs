// Runs seed-r2.mjs in a temporary folder with a stand-in `npx`, so nothing is uploaded anywhere.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { test } from "node:test";

function workspace(t) {
  const dir = mkdtempSync(join(tmpdir(), "seed-r2-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  for (const d of ["scripts", "bin", "dist/r2"]) mkdirSync(join(dir, d), { recursive: true });
  copyFileSync(new URL("./seed-r2.mjs", import.meta.url), join(dir, "scripts", "seed-r2.mjs"));
  // npx wrangler r2 object put sf-ledger-data/<key> --file <path> ...: record the key.
  writeFileSync(join(dir, "bin", "npx"), '#!/bin/sh\nbasename "$5" >> "$PUT_LOG"\n', { mode: 0o755 });
  const log = join(dir, "puts.log");
  return {
    write: (name, body) => writeFileSync(join(dir, "dist", "r2", name), body),
    seed(...args) {
      rmSync(log, { force: true });
      execFileSync(process.execPath, [join(dir, "scripts", "seed-r2.mjs"), ...args], {
        env: { ...process.env, PATH: `${join(dir, "bin")}${delimiter}${process.env.PATH}`, PUT_LOG: log },
      });
      return existsSync(log) ? readFileSync(log, "utf8").trim().split("\n").sort() : [];
    },
  };
}

for (const args of [[], ["--remote"]]) {
  test(`a changed shard is uploaded again, an unchanged one is not ${args}`, (t) => {
    const ws = workspace(t);
    ws.write("blocks.json", "[1]");
    ws.write("eas-01.json", "[1]");
    assert.deepEqual(ws.seed(...args), ["blocks.json", "eas-01.json"]);
    assert.deepEqual(ws.seed(...args), []);
    ws.write("eas-01.json", "[2]");
    assert.deepEqual(ws.seed(...args), ["eas-01.json"]);
    assert.deepEqual(ws.seed(...args), []);
  });
}

test("a state file from the old version (names only) does not count as uploaded", (t) => {
  const ws = workspace(t);
  ws.write("blocks.json", "[2]");
  ws.write(".seed-remote.json", JSON.stringify(["blocks.json"]));
  assert.deepEqual(ws.seed("--remote"), ["blocks.json"]);
});
