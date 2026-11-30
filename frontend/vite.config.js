import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// VITE_API_TARGET lets docker point the dev/preview proxy at the backend container.
const target = process.env.VITE_API_TARGET || 'http://localhost:8000';
const proxy = { '/api': { target, changeOrigin: true } };

export default defineConfig({
  plugins: [react()],
  server: { host: true, port: 5173, proxy },
  preview: { host: true, port: 4173, proxy },
});
