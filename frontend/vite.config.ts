import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  base: './',
  build: { outDir: '../web', emptyOutDir: true },
  server: { port: 29914, proxy: { '/admin/api': 'http://127.0.0.1:29407' } },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts'],
  },
})
