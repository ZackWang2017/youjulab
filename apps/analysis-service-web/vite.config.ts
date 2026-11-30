import { defineConfig } from 'vite';
import { resolve } from 'node:path';

const web = resolve(__dirname, '../office-copilot-web');

export default defineConfig({
  publicDir: resolve(web, 'public'),
  server: {
    port: 5174,
    fs: { allow: [resolve(__dirname, '..')] },
    proxy: {
      '/backend': {
        target: 'http://127.0.0.1:8000',
        rewrite: (path: string) => path.replace(/^\/backend/, ''),
      },
    },
  },
});
