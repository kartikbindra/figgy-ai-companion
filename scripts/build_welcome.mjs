// Build the welcome page into one file that opens anywhere: node scripts/build_welcome.mjs
// Figgy is the desktop pet's own 3D model, so run this again after changing cube.js, faces.js or figgy-cube.bin.
import { build } from 'esbuild';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

const root = new URL('../', import.meta.url);
const path = name => fileURLToPath(new URL(name, root));
const page = 'apps/figgy-welcome/';
const target = path(page + 'welcome.html');

const { outputFiles } = await build({
  entryPoints: [path(page + 'welcome.js')], bundle: true, charset: 'utf8', write: false, minify: true, format: 'iife', target: ['es2022'],
  legalComments: 'inline',
  // The app serves three.js at this address.
  plugins: [{ name: 'app-vendor', setup: ({ onResolve }) => onResolve({ filter: /^\/vendor\/three\.module\.js$/ },
    () => ({ path: path('apps/figgy-desktop/node_modules/three/build/three.module.js') })) }],
});
const script = outputFiles[0].text.replaceAll('</script', '<\\/script');
const model = gzipSync(await readFile(path('apps/figgy-desktop/renderer/figgy-cube.bin')), { level: 9 }).toString('base64');
const html = (await readFile(path(page + 'index.html'), 'utf8')).replace('<script type="module" src="welcome.js"></script>',
  () => `<script type="application/octet-stream" id="figgy-model">${model}</script>\n<script>${script}</script>`);
if (!html.includes('id="figgy-model"')) throw new Error('index.html no longer loads welcome.js the way this script expects.');
await writeFile(target, html);
console.log(`Built ${target} (${(Buffer.byteLength(html) / 1e6).toFixed(1)} MB)`);
