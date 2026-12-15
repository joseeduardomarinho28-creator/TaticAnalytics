import { defineConfig } from 'vite'

export default defineConfig({
  server: {
    host: '127.0.0.1',
    port: 14730,
    strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:18780' },
    fs: { allow: ['.', '../frontend/src/main/resources'] },
  },
})
