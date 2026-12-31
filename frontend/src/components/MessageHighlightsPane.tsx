"use client";

import { useEffect } from "react";
import type { ClaimWithEvidence, ProjectWorkspaceResponse } from "@/lib/api";
import {
  segmentOverlappingHighlights,
  type HighlightSpanInput,
} from "@/lib/codepoints";

interface MessageHighlightsPaneProps {
  messages: ProjectWorkspaceResponse["messages"];
  claims: readonly ClaimWithEvidence[];
  activeClaimId: string | null;
  onSelectClaim: (claimId: string) => void;
}

function getHighlightClasses(
  covering: readonly HighlightSpanInput[],
  isActive: boolean,
): string {
  const hasConflict = covering.some((c) => c.subtype === "Unclear • Conflict Flagged");
  const hasUnclear = covering.some((c) => c.classification === "Unclear");
  const hasBlueSubtype = covering.some(
    (c) =>
      c.subtype === "Confirmed • Exclusion" || c.subtype === "Confirmed • Client Duty",
  );

  let tone =
    "bg-emerald-200/80 text-emerald-950 dark:bg-emerald-900/60 dark:text-emerald-100";
  if (hasConflict) {
    tone = "bg-red-200/85 text-red-950 dark:bg-red-900/65 dark:text-red-100";
  } else if (hasUnclear) {
    tone = "bg-amber-200/85 text-amber-950 dark:bg-amber-900/60 dark:text-amber-100";
  } else if (hasBlueSubtype) {
    tone = "bg-sky-200/85 text-sky-950 dark:bg-sky-900/60 dark:text-sky-100";
  }

  const overlapClass =
    covering.length > 1
      ? "underline decoration-2 decoration-dotted underline-offset-2"
      : "";
  const activeClass = isActive
    ? "ring-2 ring-offset-1 ring-slate-900 dark:ring-white font-semibold"
    : "";

  return `inline rounded px-0.5 text-left transition ${tone} ${overlapClass} ${activeClass}`.trim();
}

export function MessageHighlightsPane({
  messages,
  claims,
  activeClaimId,
  onSelectClaim,
}: MessageHighlightsPaneProps) {
  useEffect(() => {
    if (!activeClaimId) return;
    const target = document.querySelector<HTMLElement>(
      `[data-claim-ids~="${activeClaimId}"]`,
    );
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [activeClaimId]);

  return (
    <section
      aria-labelledby="immutable-messages-heading"
      className="rounded-lg border p-4 space-y-4"
      style={{
        backgroundColor: "var(--surface-card)",
        borderColor: "var(--border-subtle)",
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="immutable-messages-heading" className="text-lg font-semibold">
          Immutable Client Messages
        </h2>
        <span
          className="text-xs rounded border px-2 py-0.5"
          style={{ borderColor: "var(--border-subtle)", color: "var(--text-muted)" }}
        >
          Read-only • Code-point spans
        </span>
      </div>

      <div aria-label="Highlight color legend" className="flex flex-wrap gap-2 text-xs">
        <span className="inline-flex items-center gap-1 rounded bg-emerald-100 px-2 py-0.5 text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-100">
          ✓ Confirmed
        </span>
        <span className="inline-flex items-center gap-1 rounded bg-sky-100 px-2 py-0.5 text-sky-900 dark:bg-sky-900/50 dark:text-sky-100">
          ⓘ Exclusion / Client Duty
        </span>
        <span className="inline-flex items-center gap-1 rounded bg-amber-100 px-2 py-0.5 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100">
          ? Unclear
        </span>
        <span className="inline-flex items-center gap-1 rounded bg-slate-200 px-2 py-0.5 text-slate-900 dark:bg-slate-700 dark:text-slate-100">
          ○ Missing
        </span>
        <span className="inline-flex items-center gap-1 rounded bg-red-100 px-2 py-0.5 text-red-900 dark:bg-red-900/50 dark:text-red-100">
          ⚠ Conflict / Hold
        </span>
      </div>

      {messages.length === 0 ? (
        <p className="text-sm" style={{ color: "var(--text-muted)" }}>
          No messages submitted yet. Paste a client message above to audit scope.
        </p>
      ) : (
        <ol className="space-y-4">
          {messages.map((msg) => {
            const spans: HighlightSpanInput[] = [];
            for (const claim of claims) {
              for (const ev of claim.evidences) {
                if (ev.message_id === msg.id) {
                  spans.push({
                    claimId: claim.id,
                    classification: claim.classification,
                    subtype: claim.subtype ?? null,
                    label: claim.claim_text,
                    start: ev.start,
                    end: ev.end,
                  });
                }
              }
            }
            const segments = segmentOverlappingHighlights(msg.raw_text, spans);

            return (
              <li
                key={msg.id}
                className="rounded border p-3 space-y-2"
                style={{ borderColor: "var(--border-subtle)" }}
              >
                <div className="flex items-center justify-between text-xs" style={{ color: "var(--text-muted)" }}>
                  <span className="font-semibold">
                    M{msg.turn_number} ({msg.sender})
                  </span>
                  <span>{msg.char_length} chars</span>
                </div>
                <p className="text-sm leading-relaxed whitespace-pre-wrap break-words">
                  {segments.map((seg) => {
                    if (seg.covering.length === 0) {
                      return <span key={`${msg.id}-${seg.start}-${seg.end}`}>{seg.text}</span>;
                    }
                    const isActive =
                      activeClaimId !== null &&
                      seg.covering.some((c) => c.claimId === activeClaimId);
                    const primary = seg.covering[0]!;
                    const claimIdsAttr = seg.covering.map((c) => c.claimId).join(" ");
                    const ariaText = seg.covering
                      .map((c) => `${c.subtype ?? c.classification}: ${c.label}`)
                      .join("; ");

                    return (
                      <button
                        key={`${msg.id}-${seg.start}-${seg.end}`}
                        type="button"
                        data-claim-ids={claimIdsAttr}
                        data-active={isActive ? "true" : "false"}
                        aria-label={`${seg.text} — Evidence [${seg.start}:${seg.end}] — ${ariaText}`}
                        onClick={() => onSelectClaim(primary.claimId)}
                        className={getHighlightClasses(seg.covering, isActive)}
                      >
                        <mark className="bg-transparent text-inherit">{seg.text}</mark>
                      </button>
                    );
                  })}
                </p>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
