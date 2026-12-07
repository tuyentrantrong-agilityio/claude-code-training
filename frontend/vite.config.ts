/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test-setup.ts'],
    exclude: ['node_modules', 'dist', 'e2e'],
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: [
        'src/**/*.test.{ts,tsx}',
        'src/test-setup.ts',
        'src/test-helpers.ts',
        'src/main.tsx',
      ],
      reporter: ['text-summary', 'html'],
      reportsDirectory: 'coverage',
      // Measured 87.9 / 78.2 / 86.9 / 90.9 (statements / branches / functions / lines).
      thresholds: { statements: 84, branches: 74, functions: 83, lines: 87 },
    },
  },
});
