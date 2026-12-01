import { expect, test, type Request } from "@playwright/test";

import { loginAsHrAdmin, open } from "./helpers/auth";

/**
 * Guardrail from hang diagnosis: a single page open must not fire the same
 * API path repeatedly (refetch storms). Allowlist intentionally excludes
 * Next.js internals and static assets.
 */
function apiPath(url: string): string | null {
  try {
    const u = new URL(url);
    if (!u.pathname.startsWith("/api/")) return null;
    return `${u.pathname}`;
  } catch {
    return null;
  }
}

test.describe("duplicate request guardrail", () => {
  test("dashboard does not repeat the same API path more than twice", async ({ page }) => {
    await loginAsHrAdmin(page);

    const hits = new Map<string, number>();
    const onReq = (req: Request) => {
      if (req.resourceType() !== "fetch" && req.resourceType() !== "xhr") return;
      const path = apiPath(req.url());
      if (!path) return;
      hits.set(path, (hits.get(path) ?? 0) + 1);
    };
    page.on("request", onReq);

    await open(page, "/dashboard");
    await page.waitForTimeout(1500);
    page.off("request", onReq);

    const offenders = [...hits.entries()].filter(([, n]) => n > 2);
    expect(offenders, `duplicate API paths: ${JSON.stringify(offenders)}`).toEqual([]);
  });
});
