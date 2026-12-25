// Fails the build when the initial JS (entry + preloaded modules of the app shell) exceeds 150 KB gzipped.
import { readFileSync, existsSync } from 'node:fs';
import { join } from 'node:path';
import { gzipSync } from 'node:zlib';

const BUDGET = 150 * 1024;
const buildDir = 'build';
const html = readFileSync(join(buildDir, 'index.html'), 'utf8');
const refs = new Set();
for (const m of html.matchAll(/(?:href|src)="([^"]+\.js)"/g)) refs.add(m[1]);
for (const m of html.matchAll(/import\("([^"]+\.js)"\)/g)) refs.add(m[1]);
let total = 0;
const rows = [];
for (const ref of refs) {
  const p = join(buildDir, ref.replace(/^\.?\//, ''));
  if (!existsSync(p)) continue;
  const size = gzipSync(readFileSync(p)).length;
  total += size;
  rows.push([ref, size]);
}
rows.sort((a, b) => b[1] - a[1]);
for (const [ref, size] of rows) console.log(`${(size / 1024).toFixed(1).padStart(7)} KB  ${ref}`);
console.log(`initial JS (gzip): ${(total / 1024).toFixed(1)} KB / budget ${(BUDGET / 1024).toFixed(0)} KB`);
if (rows.length === 0) {
  console.error('bundle-budget: no JS found in build/index.html');
  process.exit(1);
}
if (total > BUDGET) {
  console.error('bundle-budget: FAILED — initial JS exceeds budget');
  process.exit(1);
}
