import { readFileSync } from "node:fs"
import { join } from "node:path"
import { expect, test } from "@playwright/test"

test("create the administrator, resume setup, stream test media and export diagnostics", async ({ page }) => {
  await page.goto("/")
  await page.getByLabel("Device setup code").fill(readFileSync(join(process.env.PISTREAM_E2E_DATA!, "setup-code"), "utf8").trim())
  await page.getByLabel("Username").fill("admin")
  await page.getByLabel("Password", { exact: true }).fill("test-only-passphrase")
  await page.getByRole("button", { name: "Create administrator" }).click()
  await page.getByLabel("Device name").fill("Living room")
  await page.getByRole("button", { name: "Continue" }).click()
  await expect(page.getByRole("heading", { name: "Choose an operating mode" })).toBeVisible()
  await page.reload()
  await expect(page.getByRole("heading", { name: "Choose an operating mode" })).toBeVisible()
  for (const heading of ["Check your hardware", "Set up your network", "Choose the HDMI source"]) {
    await page.getByRole("button", { name: "Continue" }).click()
    await expect(page.getByRole("heading", { name: heading })).toBeVisible()
  }
  await page.getByLabel("Video source").selectOption("test")
  await page.getByRole("button", { name: "Continue" }).click()
  await page.getByLabel("Quality preset").selectOption("Low bandwidth")
  await page.getByRole("button", { name: "Continue" }).click()
  await page.getByRole("button", { name: "Run test" }).click()
  await expect(page.getByText("Streaming", { exact: true })).toBeVisible({ timeout: 25000 })
  await page.getByRole("button", { name: "Stop test" }).click()
  await page.getByRole("button", { name: "Continue" }).click()
  await page.getByRole("button", { name: "Open dashboard" }).click()
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible()
  await page.getByRole("button", { name: "Diagnostics" }).click()
  const downloaded = page.waitForEvent("download")
  await page.getByRole("button", { name: "Export diagnostics" }).click()
  expect((await downloaded).suggestedFilename()).toBe("pistream-diagnostics.json")
})
