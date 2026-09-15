import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// base: "/static/" so built asset URLs (e.g. /static/assets/index-xxx.js) match where
// FastAPI mounts this build's whole dist/ directory - keep this in exact sync with the
// StaticFiles mount path in app/main.py, or you get a blank page with 404s on the JS/CSS
// bundle. Deliberately NOT "/app/" - that path is a dynamic FastAPI route (the auth-gated
// dashboard page), and mixing a route and a StaticFiles mount at the same prefix is a
// needless footgun to avoid entirely rather than get right.
export default defineConfig({
  plugins: [react()],
  base: '/static/',
  server: {
    proxy: {
      // Local dev only: forward API calls to the FastAPI dev server so cookies and
      // same-origin behavior are real from the start, without needing the production
      // static-file-serving path to exist yet.
      '/api': 'http://localhost:8000',
      '/oauth': 'http://localhost:8000',
    },
  },
})
