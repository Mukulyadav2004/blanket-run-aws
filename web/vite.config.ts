import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The API allows this origin only, so do not drift to another port.
  server: { port: 5173, strictPort: true },
  test: { include: ['src/**/*.test.ts'] },
})
