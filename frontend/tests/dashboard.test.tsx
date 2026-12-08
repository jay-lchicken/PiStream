import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { Button } from "../src/components/ui/button"
import { metric, stateLabels, uptime } from "../src/presentation"

describe("dashboard presentation", () => {
  it("keeps zero as a measured value and labels missing metrics", () => {
    expect(metric(0, " fps")).toBe("0 fps")
    expect(metric(null, "%")).toBe("Unavailable")
    expect(uptime(90000)).toBe("1d 1h")
    expect(stateLabels.WAITING_FOR_INPUT).toBe("Waiting for input")
  })

  it("renders accessible disabled controls with the right variant", () => {
    const html = renderToStaticMarkup(<Button variant="outline" disabled>Start stream</Button>)
    expect(html).toContain('type="button"')
    expect(html).toContain("button-outline")
    expect(html).toContain('disabled=""')
    expect(html).toContain("Start stream")
  })
})
