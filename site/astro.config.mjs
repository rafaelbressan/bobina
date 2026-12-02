import { defineConfig } from 'astro/config';
import { satteri } from '@astrojs/markdown-satteri';
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { linksPlugin } from './src/lib/links-plugin.ts';
import { TREE } from './src/lib/site.ts';

/** Images the docs show (examples/*.png, spec/conformance/*.png) are copied from the release to /repo/. */
function repoImages() {
  return {
    name: 'bobina-repo-images',
    hooks: {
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
