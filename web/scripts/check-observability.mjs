// Observability lint rule (native observability rollout, 2026-11-04).
//
// Dylan-style enforcement, Cloudflare-native: this Worker must never ship
// without the platform observability that feeds Workers Logs, Workers
// Traces, and Cloudflare Issues — and the wide-event wrap must stay wired
// into the Worker entry (src/worker.ts). Run via `npm run lint:observability`.
import { readFileSync } from 'node:fs';

const failures = [];

const wrangler = readFileSync(new URL('../wrangler.toml', import.meta.url), 'utf8');
const topBlock = /\[observability\]([^[]*)/.exec(wrangler)?.[1] ?? '';
if (!/enabled\s*=\s*true/.test(topBlock)) {
  failures.push('wrangler.toml: [observability] must exist with enabled = true');
}
for (const section of ['observability.logs']) {
  const block = new RegExp(`\\[${section}\\]([^[]*)`).exec(wrangler)?.[1] ?? '';
  if (!/enabled\s*=\s*true/.test(block)) {
    failures.push(`wrangler.toml: [${section}] must exist with enabled = true`);
  }
  if (!/persist\s*=\s*true/.test(block)) {
    failures.push(`wrangler.toml: [${section}] must exist with persist = true`);
  }
}

// Errors-only fleet policy (2026-12-22, Barklee-approved; lane H cloudflare-fgh): Workers Logs on at
// sampling 1 with invocation logs OFF, Workers Traces OFF, Issues on. Uncaught exceptions and console.*
// are still logged; Issues detects errors without logs or traces.
const eoBlock = (sec) => new RegExp(`\\[${sec.replace('.', '\\.')}\\]([^[]*)`).exec(wrangler)?.[1] ?? '';
if (!/invocation_logs\s*=\s*false/.test(eoBlock('observability.logs'))) {
  failures.push('wrangler.toml: [observability.logs] must set invocation_logs = false (errors-only)');
}
if (/enabled\s*=\s*true/.test(eoBlock('observability.traces'))) {
  failures.push('wrangler.toml: [observability.traces] must not be enabled (errors-only)');
}

const entry = readFileSync(new URL('../src/worker.ts', import.meta.url), 'utf8');
if (!entry.includes('from "./wide-event.js"') || !entry.includes('emitWideEvent')) {
  failures.push('src/worker.ts: wide-event wrap is not wired into the Worker entry');
}

if (failures.length > 0) {
  console.error(failures.join('\n'));
  process.exit(1);
}
console.log('observability check passed: errors-only (logs on, invocation logs + traces off), wideEvent wired');
