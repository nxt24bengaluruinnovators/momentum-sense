import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // Local mode (no VITE_COGNITO_CLIENT_ID): the page calls /api/..., served by `python src/inbox_api.py --serve 8501`.
    proxy: {
      '/api': { target: 'http://127.0.0.1:8501', rewrite: (path) => path.replace(/^\/api/, '') },
    },
  },
});
