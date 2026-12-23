import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5180,
    proxy: {
      '/console': { target: 'http://127.0.0.1:8000', changeOrigin: false },
      '/admin': { target: 'http://127.0.0.1:8000', changeOrigin: false },
      '/fulfilment': { target: 'http://127.0.0.1:8000', changeOrigin: false },
      '/audit': { target: 'http://127.0.0.1:8000', changeOrigin: false },
      '/enrolment': { target: 'http://127.0.0.1:8000', changeOrigin: false },
      '/staff': { target: 'http://127.0.0.1:8000', changeOrigin: false },
    },
  },
});

