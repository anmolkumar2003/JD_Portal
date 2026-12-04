import { expect, test, type Locator, type Page } from "@playwright/test";

import { loginAsHrAdmin, open } from "./helpers/auth";

/**
 * Quick Add chatbot on Add candidate: open FAB → paste → Extract → pick job → Add.
 * Replaces the old QuickFillCard e2e (card UI was removed from the page).
 */

const ANDROID_JOB = "Senior Android Developer";

const toast = (page: Page, text: string | RegExp): Locator =>
  page.locator("[data-sonner-toast]").filter({ hasText: text }).first();

const tid = (page: Page, id: string): Locator => page.getByTestId(id);

test.beforeEach(async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept().catch(() => undefined));
  await loginAsHrAdmin(page);
});

test.describe("Quick Add chatbot", () => {
  test("extracts pasted text and creates a candidate", async ({ page }) => {
    const stamp = Date.now();
    const email = `qf.${stamp}@example.com`;
    const phone = `+91 90000 5${String(stamp).slice(-4)}`;

    await open(page, "/candidates/new");
    await tid(page, "quick-fill-fab").click();
    await expect(tid(page, "quick-fill-chatbot")).toBeVisible();

    const panel = tid(page, "quick-fill-chatbot");
    await panel
      .getByRole("textbox")
      .fill(
        `Rahul Sharma, Pune, 5 years, current 8 LPA, expected 12 LPA, 30 days notice, ${email}, ${phone}`,
      );

    const parsed = page.waitForResponse(
      (r) => r.url().includes("/candidates/quick-parse") && r.request().method() === "POST",
    );
    await tid(page, "quick-fill-chat-extract").click();
    expect((await parsed).ok()).toBe(true);

    await expect(panel.getByLabel("First name")).toHaveValue("Rahul");
    await expect(panel.getByLabel("Email")).toHaveValue(email);

    await tid(page, "quick-fill-chat-job").selectOption({ label: ANDROID_JOB });
    await tid(page, "quick-fill-chat-add").click();

    await expect(toast(page, "Candidate added")).toBeVisible({ timeout: 30_000 });
    await page.waitForURL(/\/candidates\/?(\?|$)/, { timeout: 20_000 });
    await expect(page.getByText("Rahul Sharma").first()).toBeVisible({ timeout: 20_000 });
  });

  test("extract stays disabled when the box is empty", async ({ page }) => {
    await open(page, "/candidates/new");
    await tid(page, "quick-fill-fab").click();
    await expect(tid(page, "quick-fill-chat-extract")).toBeDisabled();
  });
});
