import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [tailwindcss(), sveltekit()],
  // `vite dev` reads real matches from production (read-only GETs).
  server: { proxy: { '/api': { target: 'https://padrino.tz.mt', changeOrigin: true } } },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts']
  }
});
