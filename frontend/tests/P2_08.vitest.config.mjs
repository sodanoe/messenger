// From frontend after npm ci --legacy-peer-deps:
// npm exec --no -- vitest run --config tests/P2_08.vitest.config.mjs
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  // Component tests do not load application .env files or share Vite's build config.
  envDir: false,
  plugins: [react()],
  test: {
    include: ['tests/P2_08.chat.test.jsx'],
    environment: 'jsdom',
    environmentOptions: { jsdom: { url: 'https://messenger.invalid/' } },
  },
});
