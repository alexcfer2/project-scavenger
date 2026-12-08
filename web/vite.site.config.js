// The public website (site/): a homepage, and the real app running on saved answers about a made-up home.
import { resolve } from 'node:path';
import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

const root = resolve(import.meta.dirname, 'site');
export default defineConfig({
  root,
  publicDir: resolve(root, 'static'),
  plugins: [svelte({ configFile: false })],
  build: {
    outDir: resolve(import.meta.dirname, 'site-dist'), emptyOutDir: true, assetsDir: 'assets', sourcemap: false, assetsInlineLimit: 0, modulePreload: { polyfill: false },
    rollupOptions: { input: { home: resolve(root, 'index.html'), demo: resolve(root, 'demo/index.html') } },
  },
});
