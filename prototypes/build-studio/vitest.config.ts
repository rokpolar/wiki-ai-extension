import { defineConfig } from 'vitest/config';

export default defineConfig({
  esbuild: { jsx: 'automatic' },
  test: {
    include: ['tests/frontend/**/*.test.{ts,tsx}'],
  },
});
