import { cp, mkdir, readFile, writeFile, mkdtemp } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const dmg = await readFile(process.argv[2] || 'SnapSort.dmg');
const expected = 'd416df7a23ba8a02b5ad8736fa6b386fb89c32ac7029feb5f6d641350a3a192b';
if (createHash('sha256').update(dmg).digest('hex') !== expected) {
  throw new Error('Expected the verified SnapSort 1.0.0 preview disk image');
}
await mkdir(root + 'dist', { recursive: true });
const out = await mkdtemp(root + 'dist/pages-');
for (const file of ['app.js','styles.css','reviews.css','reviews.js','purchase.js','_worker.js','translations/en.js']) {
  await cp(root + 'website/' + file, out + '/' + file);
}
for (const icon of ['Small','Color','White','Black']) {
  const file = 'SnapSort-Brand/Icons/' + icon + '.svg';
  await cp(root + 'website/' + file, out + '/' + file);
}
for (const page of ['index','purchase','reviews']) {
  const html = await readFile(root + 'website/' + page + '.html','utf8');
  await writeFile(out + '/' + page + '.html', html.replaceAll('href="index.html','href="/'));
}
await writeFile(out + '/SnapSort.dmg', dmg);
await writeFile(out + '/_headers','/SnapSort.dmg\n  Content-Disposition: attachment; filename="SnapSort.dmg"\n  Cache-Control: no-cache\n');
console.log(out);
