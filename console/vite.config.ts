import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { loadEnv, type Plugin } from 'vite';
import { defineConfig } from 'vitest/config';

/** Lock the built page down to its own files and the one API it talks to. */
function contentSecurityPolicy(api: string): Plugin {
  const policy = [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "font-src 'self'",
    "img-src 'self' data: blob:",
    'frame-src blob:',
    `connect-src 'self' ${new URL(api).origin}`,
    "base-uri 'none'",
    "form-action 'none'",
  ].join('; ');
  return {
    name: 'console-csp',
    apply: 'build',
    transformIndexHtml: () => [
      {
        tag: 'meta',
        attrs: { 'http-equiv': 'Content-Security-Policy', content: policy },
        injectTo: 'head-prepend',
      },
    ],
  };
}

export default defineConfig(({ mode }) => {
  const api = loadEnv(mode, import.meta.dirname).VITE_API_BASE_URL || 'http://localhost:8000';
  return {
    plugins: [react(), tailwindcss(), contentSecurityPolicy(api)],
    server: { host: 'localhost', port: 5180, strictPort: true },
    preview: { host: 'localhost', port: 5180, strictPort: true },
    build: { assetsInlineLimit: 0 },
    test: { environment: 'jsdom', setupFiles: ['src/test/setup.ts'], restoreMocks: true },
  };
});
