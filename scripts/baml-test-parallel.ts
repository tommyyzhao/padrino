#!/usr/bin/env bun
/**
 * Runs every BAML test across parallel OS processes (`baml test -i ... --output-format jsonl`)
 * so CPU-bound BAML VM tests saturate all available cores without oversubscription.
 *
 * Dynamically discovers every test via `baml test --list --output-format json -q`, guaranteeing
 * 100% partition coverage with zero missed or duplicate tests, and cleans up children on SIGINT/SIGTERM.
 */
import { availableParallelism } from 'node:os';
import { resolve } from 'node:path';

const backendDir = resolve(import.meta.dir, '..', 'backend');
const t0 = performance.now();

const activeProcs = new Set<ReturnType<typeof Bun.spawn>>();
function killChildren(signal: NodeJS.Signals): void {
  for (const proc of activeProcs) {
    try {
      proc.kill(signal);
    } catch {
      // already exited
    }
  }
  process.exit(130);
}
process.on('SIGINT', () => killChildren('SIGTERM'));
process.on('SIGTERM', () => killChildren('SIGTERM'));

const listProc = Bun.spawn(['baml', 'test', '--list', '--output-format', 'json', '-q'], {
  cwd: backendDir,
  stdout: 'pipe',
  stderr: 'pipe'
});
activeProcs.add(listProc);
const [listOut, listErr, listCode] = await Promise.all([
  new Response(listProc.stdout).text(),
  new Response(listProc.stderr).text(),
  listProc.exited
]);
activeProcs.delete(listProc);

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
  Math.min(Number(process.env.BAML_TEST_WORKERS) || availableParallelism(), 12, tests.length)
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

interface JsonlSummary {
  outcome?: string;
  passed?: number;
  failed?: number;
  total?: number;
}

const results = await Promise.all(
  activeBins.map(async (bin, idx) => {
    const args = ['baml', 'test', '--output-format', 'jsonl', '--max-concurrency', '1', '-q'];
    for (const id of bin.ids) {
      args.push('-i', id);
    }
    const proc = Bun.spawn(args, {
      cwd: backendDir,
      stdout: 'pipe',
      stderr: 'pipe'
    });
    activeProcs.add(proc);
    const [stdout, stderr, code] = await Promise.all([
      new Response(proc.stdout).text(),
      new Response(proc.stderr).text(),
      proc.exited
    ]);
    activeProcs.delete(proc);

    let summary: JsonlSummary | null = null;
    const failures: string[] = [];
    for (const line of stdout.split('\n')) {
      const trimmed = line.trim();
      if (!trimmed.startsWith('{')) continue;
      try {
        const obj = JSON.parse(trimmed) as { id?: string; status?: string; summary?: JsonlSummary };
        if (obj.summary) summary = obj.summary;
        else if (obj.status && obj.status !== 'pass') failures.push(trimmed);
      } catch {
        // ignore non-JSON log lines
      }
    }
    const passed = summary?.passed ?? 0;
    const failed = summary?.failed ?? 0;
    return { idx, expected: bin.ids.length, passed, failed, code, failures, stdout, stderr };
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
    if (r.failures.length > 0) console.error(r.failures.join('\n'));
    else if (r.stdout.trim()) console.error(r.stdout.trim());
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
