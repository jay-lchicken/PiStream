import { defineConfig } from "vite"
import tailwind from "@tailwindcss/vite"

export default defineConfig({
  plugins: [tailwind()],
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api": "http://127.0.0.1:8080",
      "/ws": { target: "ws://127.0.0.1:8080", ws: true },
    },
  },
})
