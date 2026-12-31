"use client";

import { useEffect } from "react";
import { motion } from "framer-motion";
import { Lock, MessageSquareText } from "lucide-react";
import type { ClaimWithEvidence, ProjectWorkspaceResponse } from "@/lib/api";
import {
  segmentOverlappingHighlights,
  type HighlightSpanInput,
} from "@/lib/codepoints";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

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
    "bg-emerald-500/18 text-emerald-950 border-b-2 border-emerald-500/60 dark:bg-emerald-500/18 dark:text-emerald-100 dark:border-emerald-400/70";
  if (hasConflict) {
    tone =
      "bg-rose-500/20 text-rose-950 border-b-2 border-rose-500/70 dark:bg-rose-500/22 dark:text-rose-100 dark:border-rose-400/80";
  } else if (hasUnclear) {
    tone =
      "bg-amber-500/20 text-amber-950 border-b-2 border-amber-500/70 dark:bg-amber-500/20 dark:text-amber-100 dark:border-amber-400/80";
  } else if (hasBlueSubtype) {
    tone =
      "bg-emerald-500/10 text-emerald-950 border border-emerald-500/60 dark:bg-emerald-950/40 dark:text-emerald-200 dark:border-emerald-400/65";
  }

  const overlapClass =
    covering.length > 1
      ? "underline decoration-2 decoration-dotted decoration-indigo-500 underline-offset-4"
      : "";
  const activeClass = isActive
    ? "ring-2 ring-indigo-500 dark:ring-indigo-400 shadow-[0_0_18px_rgba(99,102,241,0.38)] underline decoration-2 decoration-indigo-500 dark:decoration-indigo-300 underline-offset-4 font-semibold scale-[1.01]"
    : "hover:brightness-110";

  return `inline rounded px-1 py-0.5 text-left transition-all duration-200 cursor-pointer ${tone} ${overlapClass} ${activeClass}`.trim();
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
    <Card
      aria-labelledby="immutable-messages-heading"
      className="lg:sticky lg:top-20 lg:max-h-[calc(100vh-6.5rem)] flex flex-col"
    >
      <CardHeader>
        <CardTitle id="immutable-messages-heading">
          <MessageSquareText className="h-4 w-4 text-indigo-400" aria-hidden="true" />
          <span>Immutable Client Messages</span>
        </CardTitle>
        <Badge variant="neutral" className="font-mono text-[11px]">
          <Lock className="h-3 w-3" aria-hidden="true" />
          Read-only • Code-point spans
        </Badge>
      </CardHeader>

      <CardContent className="space-y-4 overflow-y-auto">
        <div
          aria-label="Highlight color legend"
          className="flex flex-wrap gap-1.5 text-[11px]"
        >
          <Badge variant="confirmed">✓ Confirmed</Badge>
          <Badge variant="outlineConfirmed">⊘ Exclusion / Client Duty</Badge>
          <Badge variant="unclear">? Unclear</Badge>
          <Badge variant="missing">○ Missing</Badge>
          <Badge variant="conflict">⚠ Conflict</Badge>
        </div>

        {messages.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-subtle)] p-6 text-center space-y-2">
            <MessageSquareText
              className="h-6 w-6 mx-auto text-[var(--text-muted)]"
              aria-hidden="true"
            />
            <p className="text-sm font-medium text-[var(--text-primary)]">
              No immutable client turns yet
            </p>
            <p className="text-xs text-[var(--text-muted)]">
              Analyze a client message to lock an immutable transcript with code-point evidence
              highlights.
            </p>
          </div>
        ) : (
          <ol className="space-y-3.5">
            {messages.map((msg, idx) => {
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
                <motion.li
                  key={msg.id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.2, delay: idx * 0.04 }}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 p-3.5 space-y-2.5 transition-colors hover:border-indigo-500/35"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Badge
                        variant={msg.sender === "client" ? "indigo" : "neutral"}
                        className="font-mono text-[11px] font-semibold"
                      >
                        M{msg.turn_number}
                      </Badge>
                      <span className="text-xs font-medium capitalize text-[var(--text-primary)]">
                        {msg.sender}
                      </span>
                    </div>
                    <span className="font-mono text-[11px] text-[var(--text-muted)]">
                      {msg.char_length} chars
                    </span>
                  </div>

                  <p className="text-sm leading-7 whitespace-pre-wrap break-words text-[var(--text-primary)]">
                    {segments.map((seg) => {
                      if (seg.covering.length === 0) {
                        return (
                          <span key={`${msg.id}-${seg.start}-${seg.end}`}>{seg.text}</span>
                        );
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
                </motion.li>
              );
            })}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}
