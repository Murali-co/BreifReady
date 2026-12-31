import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { redactSensitiveText } from "./redact.ts";

describe("redactSensitiveText", () => {
  it("redacts emails, phone numbers, and user-picked names while preserving dates", () => {
    const raw =
      "Contact Priya Sharma at priya@acme.io or +91 98765 43210. Launch by 2027-05-08.";
    const res = redactSensitiveText(raw, "Priya Sharma, Acme");
    assert.equal(res.emailsReplaced, 1);
    assert.equal(res.phonesReplaced, 1);
    assert.equal(res.namesReplaced, 1);
    assert.ok(res.redactedText.includes("[REDACTED_NAME]"));
    assert.ok(res.redactedText.includes("[REDACTED_EMAIL]"));
    assert.ok(res.redactedText.includes("[REDACTED_PHONE]"));
    assert.ok(res.redactedText.includes("2027-05-08"));
  });
});
