import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const GOLDEN_M1 =
  "We need a modern online store with a simple admin dashboard and hosted checkout, built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP.";
const GOLDEN_M2 =
  "View only for paid orders. No refunds in the dashboard. Use Stripe Checkout. Launch by 8 May 2027.";
const GOLDEN_M3 = "Actually, let’s let managers refund paid orders from the dashboard.";
const GOLDEN_M4 =
  "Replace the earlier rule. Managers can issue full refunds. Everyone else can only view.";

test("full M1-M4 workflow, simulator, checklist, diff, keyboard, 360px layout, and axe a11y scan", async ({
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
  await expect(page.getByTestId("readiness-coverage-card")).toContainText("Verification Coverage");
  await expect(page.getByTestId("readiness-uncertainty-card")).toContainText("Unresolved Uncertainty");
  await expect(page.getByRole("heading", { name: /Source-Anchored Checklist/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: /To Be Confirmed/i })).toBeVisible();

  // 4. Workflow stepper + Click "Locate evidence" -> lights up exact span in left pane
  await expect(page.getByRole("navigation", { name: "BriefReady workflow steps" })).toBeVisible();
  await page.getByRole("button", { name: "Locate evidence" }).first().click();
  await expect(page.locator('[data-active="true"]').first()).toBeVisible();

  // 5. Copy Brief / Copy Checklist / Copy Questions buttons
  await page.getByRole("button", { name: "Copy Brief" }).click();
  await expect(page.getByText(/Copied Brief to clipboard|Prepared Brief/i)).toBeVisible();
  await page.getByRole("button", { name: "Copy Checklist" }).click();
  await expect(page.getByText(/Copied Checklist to clipboard|Prepared Checklist/i)).toBeVisible();
  await page.getByRole("button", { name: "Copy Questions" }).click();
  await expect(page.getByText(/Copied Questions to clipboard|Prepared Questions/i)).toBeVisible();

  // 6. Run read-only Answer Simulator before any reply
  const simSelects = page.locator('select[id^="sim-tier-"]');
  if ((await simSelects.count()) > 0) {
    await simSelects.first().selectOption("Comprehensive");
  }
  await page.getByRole("button", { name: /Run Simulation/i }).click();
  await expect(page.getByTestId("simulation-result")).toContainText(/Simulated Preview/i);

  // Axe accessibility scan #1 after M1 + simulation
  const axeM1 = await new AxeBuilder({ page }).analyze();
  const seriousM1 = axeM1.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(seriousM1).toEqual([]);

  // 7. Keyboard-only open & Escape close check on approval modal
  const approveBtn = page.getByRole("button", { name: "Approve Baseline" });
  await approveBtn.focus();
  await page.keyboard.press("Enter");
  const dialogHeading = page.getByRole("heading", { name: /Approve Immutable Baseline/i });
  await expect(dialogHeading).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialogHeading).toBeHidden();

  // 8. Submit M2 reply -> Stripe Checkout + 8 May 2027 -> Approve v1
  const replyBox = page.getByLabel(/Follow-up Message/i);
  await replyBox.fill(GOLDEN_M2);
  await page.getByRole("button", { name: /Submit Follow-up Reply/i }).click();
  await expect(page.getByText(/Follow-up M2 reconciled/i)).toBeVisible();
  await expect(page.getByText(/Use Stripe Checkout/i).first()).toBeVisible();
  await expect(page.getByText(/8 May 2027/i).first()).toBeVisible();

  await approveBtn.click();
  await expect(dialogHeading).toBeVisible();
  await page.getByRole("button", { name: /Confirm Baseline Approval/i }).click();
  await expect(page.getByText(/Baseline v1 Approved/i)).toBeVisible();

  // 9. Submit M3 reply -> flags active contradiction and blocks approval
  await replyBox.fill(GOLDEN_M3);
  await page.getByRole("button", { name: /Submit Follow-up Reply/i }).click();
  await expect(page.getByText(/Follow-up M3 reconciled/i)).toBeVisible();
  await expect(page.getByTestId("hold-estimate-badge")).toContainText("Conflict");
  await expect(page.getByText(/Active Contradictions Blocking Approval/i)).toBeVisible();
  await expect(approveBtn).toBeDisabled();

  // 10. Submit M4 reply -> generates 8-area Proposed impact preview -> approve v2
  await replyBox.fill(GOLDEN_M4);
  await page.getByRole("button", { name: /Submit Follow-up Reply/i }).click();
  await expect(page.getByText(/Follow-up M4 reconciled/i)).toBeVisible();
  const impactHeading = page.getByRole("heading", { name: /8-Area Impact Preview/i });
  await expect(impactHeading).toBeVisible();
  await expect(page.getByText(/Proposed • Pending Human Approval/i)).toBeVisible();
  await expect(page.getByText("Existing Project Scope")).toBeVisible();

  await expect(approveBtn).toBeEnabled();
  await approveBtn.click();
  await expect(dialogHeading).toBeVisible();
  await expect(page.getByLabel(/Apply .* Proposed change resolution/i)).toBeChecked();
  await page.getByRole("button", { name: /Confirm Baseline Approval/i }).click();
  await expect(page.getByText(/Baseline v2 Approved/i)).toBeVisible();

  // 11. Version History & Visual Diff (v1 -> v2)
  await expect(page.getByRole("heading", { name: /Version History & Visual Diff/i })).toBeVisible();
  await page.getByRole("button", { name: "Compare Versions" }).click();
  const diffOut = page.getByTestId("version-diff-output");
  await expect(diffOut).toContainText("Diff: v1 → v2");
  await expect(diffOut).toContainText("+ Added");
  await expect(diffOut).toContainText("− Retired / Removed");

  // Axe accessibility scan #2 after M4 + v2 + visual diff (dark mode default)
  const axeM4Dark = await new AxeBuilder({ page }).analyze();
  const seriousM4Dark = axeM4Dark.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(seriousM4Dark).toEqual([]);

  // Toggle to light theme and run axe accessibility scan #3
  await page.getByRole("button", { name: /Switch to light mode/i }).click();
  await expect(page.locator("html")).toHaveClass(/light/);
  const axeM4Light = await new AxeBuilder({ page }).analyze();
  const seriousM4Light = axeM4Light.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(seriousM4Light).toEqual([]);

  // 12. 360px mobile viewport layout check (no horizontal overflow)
  await page.setViewportSize({ width: 360, height: 800 });
  const hasOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(hasOverflow).toBe(false);
  await expect(page.getByTestId("hold-estimate-badge")).toBeVisible();
});
