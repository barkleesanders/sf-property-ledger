/**
 * typecheck: `tsc --noEmit`, with missing generated data told apart from a
 * type error (mirrors tests/run_tests.py SKIPPED-DATA-MISSING, exit 3).
 *
 * web/src/worker.ts imports ./data/bundle.json, a `build:data` output that
 * needs the Wave 1-4 data, so on a bare clone tsc fails TS2307 even when
 * every real type is fine. Only that exact sole error, with the bundle
 * absent, is data-missing. Any other error — or the same error with the
 * bundle present — is a real failure and keeps tsc's exit code.
 */
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const WEB_ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
export const BUNDLE_PATH = join(WEB_ROOT, "src", "data", "bundle.json");
const BUNDLE_TS2307 =
  /error TS2307: Cannot find module '\.\/data\/bundle\.json'/;

/** "pass" | "data-missing" | "fail" for one tsc run. */
export function classifyTypecheck({ status, output, bundleExists }) {
  if (status === 0) return "pass";
  const errors = output.split("\n").filter((l) => /error TS\d+:/.test(l));
  if (!bundleExists && errors.length === 1 && BUNDLE_TS2307.test(errors[0])) {
    return "data-missing";
  }
  return "fail";
}

function main() {
  const tsc = join(WEB_ROOT, "node_modules", ".bin", "tsc");
  const r = spawnSync(tsc, ["--noEmit"], { cwd: WEB_ROOT, encoding: "utf8" });
  const output = `${r.stdout ?? ""}${r.stderr ?? ""}`;
  if (output) process.stdout.write(output);
  if (r.error) {
    console.error(`typecheck: could not run tsc: ${r.error.message}`);
    process.exit(1);
  }
  const verdict = classifyTypecheck({
    status: r.status ?? 1,
    output,
    bundleExists: existsSync(BUNDLE_PATH),
  });
  if (verdict === "data-missing") {
    console.log(
      "SKIPPED-DATA-MISSING typecheck: src/data/bundle.json is not built, " +
        "so worker.ts cannot be fully checked. tsc reported no other errors. " +
        "This is NOT a pass. Remediation: place the Wave 1-4 data/ directory " +
        "next to the repo clone, run `npm run build:data`, then rerun " +
        "`npm run typecheck`.",
    );
    process.exit(3);
  }
  process.exit(r.status ?? 1);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main();
}
