import { defineConfig } from "@playwright/test"
import { mkdtempSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

const data = process.env.PISTREAM_E2E_DATA ??= mkdtempSync(join(tmpdir(), "pistream-e2e-"))

export default defineConfig({
  testDir: "./tests",
  testMatch: "**/*.spec.ts",
  use: { baseURL: "http://127.0.0.1:8765" },
  webServer: {
    command: `"${process.env.PISTREAM_PYTHON || "python3"}" -m pistream --port 8765`,
    env: { PYTHONPATH: "../backend", PISTREAM_DATA: data, PISTREAM_STATIC: "./dist", PISTREAM_DEMO: "1" },
    url: "http://127.0.0.1:8765/api/v1/health",
    reuseExistingServer: false,
  },
})
