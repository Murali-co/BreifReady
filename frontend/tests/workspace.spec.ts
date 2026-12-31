import { expect, test } from "@playwright/test";

const GOLDEN_M1 =
  "We need a modern online store with a simple admin dashboard and hosted checkout, built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP.";

test("paste M1, inspect highlights, copy questions, approve, 360px layout, and keyboard flow", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");

  // 1. First-use consent notice blocks input until accepted
  await expect(page.getByRole("heading", { name: /Data Consent/i })).toBeVisible();
  await page.getByRole("button", { name: /Accept & Continue/i }).click();
  await expect(page.getByRole("heading", { name: /Data Consent/i })).toBeHidden();

  // 2. Client-side PII redaction check
  const messageBox = page.getByLabel(/Paste Client Message/i);
  const namesBox = page.getByLabel(/Names to Redact Locally/i);
  await namesBox.fill("Priya Sharma");
  await messageBox.fill("Priya Sharma (priya@acme.io, +91 98765 43210): " + GOLDEN_M1);
  await page.getByRole("button", { name: /Redact PII Locally/i }).click();
  const redactedVal = await messageBox.inputValue();
  expect(redactedVal).toContain("[REDACTED_NAME]");
  expect(redactedVal).toContain("[REDACTED_EMAIL]");
  expect(redactedVal).toContain("[REDACTED_PHONE]");

  // 3. Paste exact Golden M1 and analyze
  await messageBox.fill(GOLDEN_M1);
  await page.getByRole("button", { name: /Analyze Client Message/i }).click();

  await expect(page.getByTestId("hold-estimate-badge")).toContainText("Hold Estimate");
  await expect(page.getByRole("heading", { name: /Audited Claims/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Blocked Suggestions/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Scope Divergence/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Ranked Client Questions/i })).toBeVisible();

  // 4. Click "Locate evidence" on a claim -> lights up exact span in left pane
  const locateButtons = page.getByRole("button", { name: "Locate evidence" });
  await locateButtons.first().click();
  await expect(page.locator('[data-active="true"]').first()).toBeVisible();

  // 5. Copy Questions button
  await page.getByRole("button", { name: "Copy Questions" }).click();
  await expect(page.getByText(/Copied Questions to clipboard|Prepared Questions/i)).toBeVisible();

  // 6. Keyboard-only open & Escape close, then approve via keyboard/click
  const approveBtn = page.getByRole("button", { name: "Approve Baseline" });
  await approveBtn.focus();
  await page.keyboard.press("Enter");
  const dialogHeading = page.getByRole("heading", { name: /Approve Immutable Baseline/i });
  await expect(dialogHeading).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialogHeading).toBeHidden();

  await approveBtn.click();
  await expect(dialogHeading).toBeVisible();
  await page.getByRole("button", { name: /Confirm Baseline Approval/i }).click();
  await expect(page.getByText(/Baseline v1 Approved/i)).toBeVisible();

  // 7. 360px mobile viewport layout check (no horizontal overflow)
  await page.setViewportSize({ width: 360, height: 800 });
  const hasOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(hasOverflow).toBe(false);
  await expect(page.getByTestId("hold-estimate-badge")).toBeVisible();
});
