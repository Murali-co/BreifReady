import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { computeVerificationCoverage } from "./coverage.ts";

describe("computeVerificationCoverage", () => {
  it("computes coverage as checklist items with verified evidence divided by all checklist items", () => {
    const result = computeVerificationCoverage({
      confirmed: [{ evidences: [{ id: "e1" }] }, { evidences: [] }],
      exclusions: [{ evidences: [{ id: "e2" }] }],
      client_duties: [{ evidences: [{ id: "e3" }] }],
    });
    assert.deepEqual(result, {
      verifiedCount: 3,
      totalCount: 4,
      percentage: 75,
    });
  });

  it("returns 0% when there are no checklist items", () => {
    assert.deepEqual(
      computeVerificationCoverage({ confirmed: [], exclusions: [], client_duties: [] }),
      { verifiedCount: 0, totalCount: 0, percentage: 0 },
    );
  });
});
