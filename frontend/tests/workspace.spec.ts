import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const GOLDEN_M1 =
  "We need a modern online store with a simple admin dashboard and hosted checkout, built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP.";
const GOLDEN_M2 =
  "View only for paid orders. No refunds in the dashboard. Use Stripe Checkout. Launch by 8 May 2027.";
const GOLDEN_M3 = "Actually, let’s let managers refund paid orders from the dashboard.";
const GOLDEN_M4 =
  "Replace the earlier rule. Managers can issue full refunds. Everyone else can only view.";

const SCREENSHOT_DIR =
  "/home/murali/.gemini/antigravity/brain/10aadc24-471e-4d84-99c4-33b2ea4822d4/scratch";

test("5-tab M1-M4 workflow, keyboard tabs, state preservation, light+dark screenshots, 360px, axe", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");

  // Default theme is light
  await expect(page.locator("html")).toHaveClass(/light/);

  // Top bar left has only BriefReady (no Draft badge or project title)
  const header = page.locator("header");
  await expect(header).toContainText("BriefReady");
  await expect(header).not.toContainText("Draft");
  await expect(header).not.toContainText("Client Scoping Project");

  // Tabs 2-5 are disabled before Analyze
  const pasteTab = page.getByRole("tab", { name: /Paste/i });
  const auditTab = page.getByRole("tab", { name: /Audit/i });
  const divTab = page.getByRole("tab", { name: /Divergence & Questions/i });
  const replyTab = page.getByRole("tab", { name: /Reply \/ Simulate/i });
  const approveTab = page.getByRole("tab", { name: /Approve/i });

  await expect(pasteTab).toHaveAttribute("aria-selected", "true");
  await expect(auditTab).toBeDisabled();
  await expect(divTab).toBeDisabled();
  await expect(replyTab).toBeDisabled();
  await expect(approveTab).toBeDisabled();

  // Project Title starts empty with placeholder "e.g. Spice Garden website"
  const titleBox = page.getByLabel(/Project Title/i);
  await expect(titleBox).toHaveValue("");
  await expect(titleBox).toHaveAttribute("placeholder", "e.g. Spice Garden website");

  // 1. Accept consent notice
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

  // Light screenshot: Tab 1 (Paste)
  await messageBox.fill(GOLDEN_M1);
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab1-paste-light.png`, fullPage: true });

  // 3. Analyze -> opens Audit tab automatically
  await page.getByRole("button", { name: /Analyze Client Message/i }).click();
  await expect(auditTab).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("hold-estimate-badge")).toContainText("Hold Estimate");
  await expect(page.getByRole("heading", { name: /Audited Claims/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Blocked Suggestions/i })).toBeVisible();

  // Highlight evidence in Audit
  await page.getByRole("button", { name: "Locate evidence" }).first().click();
  await expect(page.locator('[data-active="true"]').first()).toBeVisible();
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab2-audit-light.png`, fullPage: true });

  // 4. Keyboard navigation: ArrowRight from Audit -> Divergence & Questions
  await auditTab.focus();
  await page.keyboard.press("ArrowRight");
  await expect(divTab).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: /Scope Divergence/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Ranked Client Questions/i })).toBeVisible();
  await page.getByRole("button", { name: "Copy Questions" }).click();
  await expect(page.getByText(/Copied Questions to clipboard|Prepared Questions/i)).toBeVisible();
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab3-divergence-light.png`, fullPage: true });

  // 5. Reply / Simulate tab: simulator answers unselected by default; switching tabs keeps typed draft
  await replyTab.click();
  await expect(replyTab).toHaveAttribute("aria-selected", "true");
  const simSelects = page.locator('select[id^="sim-tier-"]');
  if ((await simSelects.count()) > 0) {
    await simSelects.first().selectOption("Comprehensive");
  }
  const simQSelects = page.locator('select[id^="sim-q-"]');
  if ((await simQSelects.count()) > 0) {
    await expect(simQSelects.first()).toHaveValue("");
  }
  await page.getByRole("button", { name: /Run Simulation/i }).click();
  await expect(page.getByTestId("simulation-result")).toContainText(/Simulated Preview/i);

  const replyBox = page.getByLabel(/Follow-up Message/i);
  await replyBox.fill(GOLDEN_M2);

  // Switch to Approve and back to Reply -> typed replyDraft and simResult are preserved!
  await approveTab.click();
  await expect(approveTab).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("readiness-coverage-card")).toContainText("Verification Coverage");
  await expect(page.getByTestId("readiness-uncertainty-card")).toContainText("Unresolved Uncertainty");

  // "Source" button from Approve jumps to Audit and highlights text
  await page.getByRole("button", { name: "Source" }).first().click();
  await expect(auditTab).toHaveAttribute("aria-selected", "true");
  await expect(page.locator('[data-active="true"]').first()).toBeVisible();

  await replyTab.click();
  await expect(replyBox).toHaveValue(GOLDEN_M2);
  await expect(page.getByTestId("simulation-result")).toBeVisible();
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab4-reply-light.png`, fullPage: true });

  // Axe scan #1 (light mode)
  const axeLight = await new AxeBuilder({ page }).analyze();
  expect(
    axeLight.violations.filter((v) => v.impact === "serious" || v.impact === "critical"),
  ).toEqual([]);

  // 6. Submit M2 -> Approve v1
  await page.getByRole("button", { name: /Submit Follow-up Reply/i }).click();
  await expect(page.getByText(/Follow-up M2 reconciled/i)).toBeVisible();

  await approveTab.click();
  await page.getByRole("button", { name: "Copy Brief" }).click();
  await expect(page.getByText(/Copied Brief to clipboard|Prepared Brief/i)).toBeVisible();
  await page.getByRole("button", { name: "Copy Checklist" }).click();
  await expect(page.getByText(/Copied Checklist to clipboard|Prepared Checklist/i)).toBeVisible();

  const approveBtn = page.getByRole("button", { name: /Approve Baseline/i });
  await approveBtn.focus();
  await page.keyboard.press("Enter");
  const dialogHeading = page.getByRole("heading", { name: /Approve Immutable Baseline/i });
  await expect(dialogHeading).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialogHeading).toBeHidden();

  await approveBtn.click();
  await page.getByLabel(/I have reviewed all .* flagged items/i).check();
  await page.getByLabel(/I have read and verified the latest client reply/i).check();
  await page.getByRole("button", { name: /Confirm Baseline Approval/i }).click();
  await expect(page.getByText(/Baseline v1 approved/i).first()).toBeVisible();

  // 7. Submit M3 conflict -> Inspect quote jumps to Audit; M4 resolution -> Approve v2 + Diff
  await replyTab.click();
  await replyBox.fill(GOLDEN_M3);
  await page.getByRole("button", { name: /Submit Follow-up Reply/i }).click();
  await expect(page.getByTestId("hold-estimate-badge")).toContainText("Conflict");
  await expect(page.getByText(/Active Contradictions Blocking Approval/i)).toBeVisible();

  await page.getByRole("button", { name: "Inspect quote" }).first().click();
  await expect(auditTab).toHaveAttribute("aria-selected", "true");

  await replyTab.click();
  await replyBox.fill(GOLDEN_M4);
  await page.getByRole("button", { name: /Submit Follow-up Reply/i }).click();
  await expect(page.getByRole("heading", { name: /8-Area Impact Preview/i })).toBeVisible();
  await expect(page.getByText(/Awaiting your approval/i)).toBeVisible();

  await approveTab.click();
  // Version v2 is NOT saved until Approve is clicked (only v1 exists)
  await expect(
    page.getByRole("heading", { name: /Version History & Visual Diff \(1\)/i }),
  ).toBeVisible();
  await approveBtn.click();
  await page.getByLabel(/I have reviewed all .* flagged items/i).check();
  await page.getByLabel(/I have read and verified the latest client reply/i).check();
  await expect(page.getByLabel(/Apply .* Proposed change resolution/i)).toBeChecked();
  await page.getByRole("button", { name: /Confirm Baseline Approval/i }).click();
  await expect(page.getByText(/Baseline v2 approved/i).first()).toBeVisible();
  await expect(
    page.getByRole("heading", { name: /Version History & Visual Diff \(2\)/i }),
  ).toBeVisible();

  await page.getByRole("button", { name: "Compare Versions" }).click();
  const diffOut = page.getByTestId("version-diff-output");
  await expect(diffOut).toContainText("Diff: v1 → v2");
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab5-approve-light.png`, fullPage: true });

  // 8. Toggle to Dark Mode, capture all 5 tab screenshots + run axe scan
  await page.getByRole("button", { name: /Switch to dark mode/i }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);

  await pasteTab.click();
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab1-paste-dark.png`, fullPage: true });
  await auditTab.click();
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab2-audit-dark.png`, fullPage: true });
  await divTab.click();
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab3-divergence-dark.png`, fullPage: true });
  await replyTab.click();
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab4-reply-dark.png`, fullPage: true });
  await approveTab.click();
  await page.screenshot({ path: `${SCREENSHOT_DIR}/tab5-approve-dark.png`, fullPage: true });

  const axeDark = await new AxeBuilder({ page }).analyze();
  expect(
    axeDark.violations.filter((v) => v.impact === "serious" || v.impact === "critical"),
  ).toEqual([]);

  // 9. 360px mobile viewport layout check (no horizontal overflow)
  await page.setViewportSize({ width: 360, height: 800 });
  const hasOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(hasOverflow).toBe(false);
});

test("back-to-back Analyze Client Message creates isolated projects and blank title saves as Untitled project", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: /Accept & Continue/i }).click();

  const titleBox = page.getByLabel(/Project Title/i);
  const messageBox = page.getByLabel(/Paste Client Message/i);
  const pasteTab = page.getByRole("tab", { name: /Paste/i });

  // Client 1 with blank title -> saves as "Untitled project"
  await expect(titleBox).toHaveValue("");
  await messageBox.fill(GOLDEN_M1);
  await page.getByRole("button", { name: /Analyze Client Message/i }).click();
  await expect(page.getByText(/Show paid orders/i).first()).toBeVisible();

  await pasteTab.click();
  await expect(page.getByText("Untitled project").first()).toBeVisible();

  // Client 2 -> starts a fresh isolated project
  await titleBox.fill("Client Beta Checkout");
  await messageBox.fill(GOLDEN_M2);
  await page.getByRole("button", { name: /Analyze Client Message/i }).click();
  await expect(page.getByText(/Use Stripe Checkout/i).first()).toBeVisible();
  await expect(page.getByText(/Show paid orders/i)).toHaveCount(0);
});
