import { defineConfig } from 'astro/config';
import { satteri } from '@astrojs/markdown-satteri';
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { linksPlugin } from './src/lib/links-plugin.ts';
import { TREE } from './src/lib/site.ts';

/**
 * Images the docs show (examples/*.png, spec/conformance/*.png) are copied from the release to /repo/ by the build;
 * `astro dev` serves them from the release as they are.
 */
const IMAGE_TYPES = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', svg: 'image/svg+xml', gif: 'image/gif' };
function repoImages() {
  return {
    name: 'bobina-repo-images',
    hooks: {
      'astro:server:setup': ({ server }) => {
        server.middlewares.use((req, res, next) => {
          const m = (req.url ?? '').split('?')[0].match(/^\/repo\/([\w./-]+\.(png|jpe?g|svg|gif))$/);
          const rel = m && decodeURIComponent(m[1]);
          if (!rel || rel.split('/').includes('..') || !existsSync(join(TREE, rel))) return next();
          res.setHeader('Content-Type', IMAGE_TYPES[m[2]]);
          res.end(readFileSync(join(TREE, rel)));
        });
      },
      'astro:build:done': ({ dir }) => {
        const out = fileURLToPath(dir);
        const wanted = new Map(); // image → the first built file that shows it
        const walk = (d) => {
          for (const f of readdirSync(d, { withFileTypes: true })) {
            const p = join(d, f.name);
            if (f.isDirectory()) walk(p);
            else if (/\.(html|md|txt)$/.test(f.name))
              for (const m of readFileSync(p, 'utf8').matchAll(/\/repo\/([\w./-]+\.(?:png|jpe?g|svg|gif))/g))
                if (!wanted.has(m[1])) wanted.set(m[1], relative(out, p));
          }
        };
        walk(out);
        const missing = [...wanted].filter(([rel]) => !existsSync(join(TREE, rel)));
        if (missing.length)
          throw new Error(
            `images the docs show but the release does not have:\n${missing.map(([rel, page]) => `  ${rel} (shown by ${page})`).join('\n')}\nAdd the file or fix the link in the doc.`,
          );
        for (const rel of wanted.keys()) {
          mkdirSync(dirname(join(out, 'repo', rel)), { recursive: true });
          copyFileSync(join(TREE, rel), join(out, 'repo', rel));
        }
      },
    },
  };
}

export default defineConfig({
  site: process.env.BOBINA_SITE_URL || 'https://bobina.md',
  output: 'static',
  trailingSlash: 'ignore',
  build: { format: 'directory', inlineStylesheets: 'auto' },
  devToolbar: { enabled: false },
  integrations: [repoImages()],
  markdown: {
    syntaxHighlight: false, // a 1-bit printer, a 1-bit site: code is ink on paper
    processor: satteri({
      features: { smartPunctuation: false }, // `--yes` must stay two hyphens
      mdastPlugins: [linksPlugin],
    }),
  },
});
