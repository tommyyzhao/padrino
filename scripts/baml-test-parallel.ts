#!/usr/bin/env bun
/**
 * Runs every BAML test across parallel OS processes (`baml test -i ...`)
 * so CPU-bound BAML VM tests saturate all available cores.
 *
 * Dynamically discovers every test via `baml test --list`, guaranteeing 100%
 * partition coverage with zero missed or duplicate tests.
 */
import { availableParallelism } from 'node:os';
import { resolve } from 'node:path';

const backendDir = resolve(import.meta.dir, '..', 'backend');
const t0 = performance.now();

const listProc = Bun.spawn(['baml', 'test', '--list', '--output-format', 'json', '-q'], {
  cwd: backendDir,
  stdout: 'pipe',
  stderr: 'pipe'
});
const [listOut, listErr, listCode] = await Promise.all([
  new Response(listProc.stdout).text(),
  new Response(listProc.stderr).text(),
  listProc.exited
]);

if (listCode !== 0) {
  console.error(listErr || listOut);
  process.exit(listCode);
}

const parsed = JSON.parse(listOut) as { tests?: Array<{ id: string }> };
const tests = (parsed.tests ?? []).map((t) => t.id).filter(Boolean);

if (tests.length === 0) {
  console.error('baml-test-parallel: no tests discovered from `baml test --list`');
  process.exit(1);
}

// Empirical weight hints so LPT bin-packing balances slow fuzz/Monte-Carlo tests cleanly.
function weightOf(id: string): number {
  if (id.includes('set end to end')) return 32;
  if (id.includes('Monte Carlo recovery')) return 25;
  if (id.includes('Salem 15 shard')) return 18;
  if (id.includes('v2 fuzz')) return 15;
  if (id.includes('Classic 7 shard')) return 9;
  if (id.includes('ChatV2Block') || id.includes('ChatV2Runner')) return 5;
  return 1;
}

const maxWorkers = Math.max(
  1,
  Math.min(Number(process.env.BAML_TEST_WORKERS) || availableParallelism(), 8, tests.length)
);

const bins: Array<{ weight: number; ids: string[] }> = Array.from({ length: maxWorkers }, () => ({
  weight: 0,
  ids: []
}));

const sorted = [...tests].sort((a, b) => weightOf(b) - weightOf(a));
for (const id of sorted) {
  bins.sort((a, b) => a.weight - b.weight);
  bins[0].ids.push(id);
  bins[0].weight += weightOf(id);
}

const activeBins = bins.filter((b) => b.ids.length > 0);
const assignedCount = activeBins.reduce((sum, b) => sum + b.ids.length, 0);
if (assignedCount !== tests.length) {
  console.error(`baml-test-parallel: partition mismatch (${assignedCount} vs ${tests.length})`);
  process.exit(1);
}

const results = await Promise.all(
  activeBins.map(async (bin, idx) => {
    const args = ['baml', 'test'];
    for (const id of bin.ids) {
      args.push('-i', id);
    }
    const proc = Bun.spawn(args, {
      cwd: backendDir,
      stdout: 'pipe',
      stderr: 'pipe'
    });
    const [stdout, stderr, code] = await Promise.all([
      new Response(proc.stdout).text(),
      new Response(proc.stderr).text(),
      proc.exited
    ]);
    const passed = (stdout.match(/^PASS /gm) ?? []).length;
    const failed = (stdout.match(/^FAIL /gm) ?? []).length;
    return { idx, expected: bin.ids.length, passed, failed, code, stdout, stderr };
  })
);

let totalPassed = 0;
let totalFailed = 0;
let failedWorker = false;

for (const r of results) {
  totalPassed += r.passed;
  totalFailed += r.failed;
  if (r.code !== 0 || r.failed > 0 || r.passed !== r.expected) {
    failedWorker = true;
    console.error(
      `\n--- BAML test worker ${r.idx} FAILED (rc=${r.code}, pass=${r.passed}/${r.expected}, fail=${r.failed}) ---`
    );
    if (r.stdout.trim()) console.error(r.stdout.trim());
    if (r.stderr.trim()) console.error(r.stderr.trim());
  }
}

const elapsed = ((performance.now() - t0) / 1000).toFixed(2);
if (failedWorker || totalPassed !== tests.length) {
  console.error(
    `baml-test-parallel: FAILED (${totalPassed}/${tests.length} passed, ${totalFailed} failed in ${elapsed}s)`
  );
  process.exit(1);
}

console.log(
  `baml-test-parallel: ${totalPassed}/${tests.length} passed across ${activeBins.length} workers in ${elapsed}s`
);
