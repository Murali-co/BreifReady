import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatDimensionLabel } from "./labels.ts";

describe("formatDimensionLabel", () => {
  it("maps canonical dimension keys to readable labels", () => {
    assert.equal(formatDimensionLabel("goals_product"), "Project Goals");
    assert.equal(formatDimensionLabel("authentication_access"), "Authentication & Access");
    assert.equal(formatDimensionLabel("timeline"), "Timeline & Launch Date");
  });

  it("formats clarify_ and custom decision keys into title case", () => {
    assert.equal(formatDimensionLabel("clarify_design_style"), "Design & Visual Style");
    assert.equal(formatDimensionLabel("admin_dashboard_scope"), "Admin Dashboard Scope");
  });
});
