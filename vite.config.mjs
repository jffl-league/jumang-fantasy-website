import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SITE_DIR = path.resolve(__dirname, 'preview-fusion');
const DIST_DIR = path.resolve(__dirname, 'dist');

function discoverHtmlInputs() {
  const inputs = { main: path.join(SITE_DIR, 'index.html') };
  for (const subDirName of ['atlas', 'ops', 'intel']) {
    const subDir = path.join(SITE_DIR, subDirName);
    if (fs.existsSync(subDir)) {
      for (const name of fs.readdirSync(subDir)) {
        if (name.endsWith('.html')) {
          inputs[`${subDirName}-${name.replace(/\.html$/, '')}`] = path.join(subDir, name);
        }
      }
    }
  }
  return inputs;
}

function copyTreeFiltered(srcDir, dstDir) {
  if (!fs.existsSync(srcDir)) return;
  fs.mkdirSync(dstDir, { recursive: true });
  for (const entry of fs.readdirSync(srcDir, { withFileTypes: true })) {
    if (entry.name === '.DS_Store') continue;
    const src = path.join(srcDir, entry.name);
    const dst = path.join(dstDir, entry.name);
    if (entry.isDirectory()) {
      copyTreeFiltered(src, dst);
    } else if (entry.isFile()) {
      fs.copyFileSync(src, dst);
    }
  }
}

function jfflCopyStaticAssets() {
  return {
    name: 'jffl-copy-static-assets',
    closeBundle() {
      for (const rel of [
        'favicon.ico',
        'manifest.json',
        'sw.js',
        'build-info.json',
        '周报长图.png',
      ]) {
        const src = path.join(SITE_DIR, rel);
        if (fs.existsSync(src)) {
          fs.copyFileSync(src, path.join(DIST_DIR, rel));
        }
      }
      copyTreeFiltered(path.join(SITE_DIR, 'scoring'), path.join(DIST_DIR, 'scoring'));
      copyTreeFiltered(path.join(SITE_DIR, 'userscripts'), path.join(DIST_DIR, 'userscripts'));
      copyTreeFiltered(path.join(SITE_DIR, 'assets'), path.join(DIST_DIR, 'assets'));
      copyTreeFiltered(path.join(SITE_DIR, 'modules'), path.join(DIST_DIR, 'modules'));
      copyTreeFiltered(path.join(SITE_DIR, 'data'), path.join(DIST_DIR, 'data'));
      copyTreeFiltered(path.join(SITE_DIR, 'atlas', 'data'), path.join(DIST_DIR, 'atlas', 'data'));

      // Restore root/relative manifest.json links so icon paths inside manifest.json resolve against site root.
      const bundlesDir = path.join(DIST_DIR, 'bundles');
      if (fs.existsSync(bundlesDir)) {
        for (const name of fs.readdirSync(bundlesDir)) {
          if (/^manifest-.*\.json$/.test(name)) {
            fs.unlinkSync(path.join(bundlesDir, name));
          }
        }
      }
      const rootHtml = path.join(DIST_DIR, 'index.html');
      if (fs.existsSync(rootHtml)) {
        const text = fs.readFileSync(rootHtml, 'utf8');
        fs.writeFileSync(
          rootHtml,
          text.replace(/href="\.\/bundles\/manifest-[^"]+\.json"/g, 'href="./manifest.json"'),
          'utf8'
        );
      }
      for (const subDirName of ['atlas', 'ops', 'intel']) {
        const subDistDir = path.join(DIST_DIR, subDirName);
        if (!fs.existsSync(subDistDir)) continue;
        for (const name of fs.readdirSync(subDistDir)) {
          if (!name.endsWith('.html')) continue;
          const filePath = path.join(subDistDir, name);
          const text = fs.readFileSync(filePath, 'utf8');
          fs.writeFileSync(
            filePath,
            text.replace(/href="\.\.\/bundles\/manifest-[^"]+\.json"/g, 'href="../manifest.json"'),
            'utf8'
          );
        }
      }
    },
  };
}

export default defineConfig({
  root: SITE_DIR,
  base: './',
  publicDir: false,
  appType: 'mpa',
  build: {
    outDir: DIST_DIR,
    emptyOutDir: true,
    assetsDir: 'bundles',
    rollupOptions: {
      input: discoverHtmlInputs(),
    },
  },
  plugins: [jfflCopyStaticAssets()],
});
