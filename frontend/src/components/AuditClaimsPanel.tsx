"use client";

import { useState } from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  ChevronDown,
  CircleDashed,
  Crosshair,
  HelpCircle,
  Pencil,
  ShieldAlert,
  UserCheck,
} from "lucide-react";
import type {
  ClaimPatchRequest,
  ClaimWithEvidence,
  ProjectWorkspaceResponse,
} from "@/lib/api";
import { formatDimensionLabel } from "@/lib/labels";
import { Badge, type BadgeVariant } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

interface AuditClaimsPanelProps {
  workspace: ProjectWorkspaceResponse;
  activeClaimId: string | null;
  onSelectClaim: (claimId: string) => void;
  onEditClaim: (claimId: string, payload: ClaimPatchRequest) => Promise<void>;
  onAnnounce: (msg: string) => void;
}

interface ClaimGroup {
  key: string;
  title: string;
  variant: BadgeVariant;
  items: ClaimWithEvidence[];
}

function GroupIcon({ groupKey }: { groupKey: string }) {
  switch (groupKey) {
    case "confirmed":
      return <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />;
    case "exclusion":
      return <Ban className="h-3.5 w-3.5" aria-hidden="true" />;
    case "client_duty":
      return <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />;
    case "conflict":
      return <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />;
    case "unclear":
      return <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" />;
    default:
      return <CircleDashed className="h-3.5 w-3.5" aria-hidden="true" />;
  }
}

function buildClaimGroups(claims: readonly ClaimWithEvidence[]): ClaimGroup[] {
  const verified = claims.filter((c) => c.status === "verified");
  return [
    {
      key: "conflict",
      title: "Conflict Flagged",
      variant: "conflict",
      items: verified.filter((c) => c.subtype === "Unclear • Conflict Flagged"),
    },
    {
      key: "confirmed",
      title: "Confirmed",
      variant: "confirmed",
      items: verified.filter((c) => c.classification === "Confirmed" && !c.subtype),
    },
    {
      key: "exclusion",
      title: "Exclusion",
      variant: "outlineConfirmed",
      items: verified.filter((c) => c.subtype === "Confirmed • Exclusion"),
    },
    {
      key: "client_duty",
      title: "Client Duty",
      variant: "outlineConfirmed",
      items: verified.filter((c) => c.subtype === "Confirmed • Client Duty"),
    },
    {
      key: "unclear",
      title: "Unclear",
      variant: "unclear",
      items: verified.filter(
        (c) => c.classification === "Unclear" && c.subtype !== "Unclear • Conflict Flagged",
      ),
    },
    {
      key: "missing",
      title: "Missing",
      variant: "missing",
      items: verified.filter((c) => c.classification === "Missing"),
    },
  ];
}

export function AuditClaimsPanel({
  workspace,
  activeClaimId,
  onSelectClaim,
  onEditClaim,
  onAnnounce,
}: AuditClaimsPanelProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [editQuote, setEditQuote] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  const groups = buildClaimGroups(workspace.claims);

  function startEdit(claim: ClaimWithEvidence) {
    setEditingId(claim.id);
    setEditText(claim.claim_text);
    setEditQuote(claim.evidences[0]?.full_clause ?? "");
  }

  async function submitEdit(claim: ClaimWithEvidence) {
    setSavingEdit(true);
    try {
      await onEditClaim(claim.id, {
        claim_text: editText.trim(),
        quote: editQuote.trim() || undefined,
        occurrence: 1,
        dimension: claim.dimension,
        owner: claim.subtype === "Confirmed • Client Duty" ? "client" : "builder",
        proposed_classification: claim.classification,
      });
      setEditingId(null);
    } finally {
      setSavingEdit(false);
    }
  }

  return (
    <div className="space-y-5">
      <Card aria-labelledby="review-claims-heading">
        <CardHeader>
          <CardTitle id="review-claims-heading" className="text-[18px]">
            <CheckCircle2 className="h-4 w-4 text-emerald-500" aria-hidden="true" />
            <span>Audited Claims ({workspace.claims.length})</span>
          </CardTitle>
          {workspace.claims.some((c) => (c.reason ?? "").startsWith("Unverified:")) ? (
            <Badge variant="unclear">Unverified (NLI Disabled)</Badge>
          ) : (
            <Badge variant="neutral">Verified Gate Output</Badge>
          )}
        </CardHeader>

        <CardContent className="space-y-3">
          {groups.map((group) => {
            if (group.items.length === 0) return null;
            return (
              <details
                key={group.key}
                open
                className="group/details rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)]"
              >
                <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-3.5 py-2.5 text-sm font-semibold select-none hover:bg-[var(--surface-hover)] rounded-xl">
                  <span className="flex items-center gap-2">
                    <Badge variant={group.variant}>
                      <GroupIcon groupKey={group.key} />
                      {group.title}
                    </Badge>
                    <span className="text-xs font-mono text-[var(--text-muted)]">
                      {group.items.length}
                    </span>
                  </span>
                  <ChevronDown
                    className="h-4 w-4 text-[var(--text-muted)] transition-transform group-open/details:rotate-180"
                    aria-hidden="true"
                  />
                </summary>

                <ul className="divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)]">
                  {group.items.map((claim) => {
                    const isActive = claim.id === activeClaimId;
                    const firstEv = claim.evidences[0];
                    const isEditing = editingId === claim.id;
                    return (
                      <li
                        key={claim.id}
                        className={`px-3.5 py-3 transition-colors ${
                          isActive ? "bg-indigo-500/8" : "hover:bg-[var(--surface-hover)]"
                        }`}
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="space-y-1 min-w-0 flex-1">
                            <p className="text-[15px] font-medium break-words text-[var(--text-primary)]">
                              {claim.claim_text}
                            </p>
                            <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
                              <span className="rounded bg-[var(--surface-elevated)] px-2 py-0.5 text-[11px] font-medium">
                                {formatDimensionLabel(claim.dimension)}
                              </span>
                              {firstEv && (
                                <span
                                  className="font-mono text-[11px]"
                                  title={`UTF-32 offset [${firstEv.start}:${firstEv.end}]`}
                                >
                                  @{firstEv.start}–{firstEv.end}
                                </span>
                              )}
                              <span>{claim.reason}</span>
                            </div>
                          </div>

                          <div className="flex items-center gap-1.5 shrink-0">
                            {firstEv && (
                              <Button
                                type="button"
                                variant={isActive ? "primary" : "outline"}
                                size="sm"
                                onClick={() => {
                                  onSelectClaim(claim.id);
                                  onAnnounce(
                                    `Highlighted source span ${firstEv.start} to ${firstEv.end}`,
                                  );
                                }}
                              >
                                <Crosshair className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>Locate evidence</span>
                              </Button>
                            )}
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => startEdit(claim)}
                            >
                              <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Edit</span>
                            </Button>
                          </div>
                        </div>

                        {isEditing && (
                          <div className="mt-3 space-y-2.5 border-t border-[var(--border-subtle)] pt-3">
                            <label className="block text-xs font-medium text-[var(--text-muted)]">
                              Claim Text (re-runs Verification Gate)
                              <input
                                type="text"
                                value={editText}
                                onChange={(e) => setEditText(e.target.value)}
                                className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)] px-3 py-1.5 text-sm text-[var(--text-primary)]"
                              />
                            </label>
                            <label className="block text-xs font-medium text-[var(--text-muted)]">
                              Supporting Quote
                              <input
                                type="text"
                                value={editQuote}
                                onChange={(e) => setEditQuote(e.target.value)}
                                className="mt-1 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)] px-3 py-1.5 text-sm text-[var(--text-primary)]"
                              />
                            </label>
                            <div className="flex gap-2">
                              <Button
                                type="button"
                                variant="primary"
                                size="sm"
                                onClick={() => void submitEdit(claim)}
                                disabled={savingEdit || !editText.trim()}
                              >
                                {savingEdit ? "Verifying…" : "Save & Re-verify"}
                              </Button>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                onClick={() => setEditingId(null)}
                              >
                                Cancel
                              </Button>
                            </div>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </details>
            );
          })}
        </CardContent>
      </Card>

      <Card aria-labelledby="blocked-heading">
        <CardHeader>
          <CardTitle id="blocked-heading" className="text-[18px]">
            <ShieldAlert className="h-4 w-4 text-rose-500" aria-hidden="true" />
            <span>Blocked Suggestions ({workspace.blocked_suggestions.length})</span>
          </CardTitle>
          <Badge variant="conflict">Rejected by Gate</Badge>
        </CardHeader>
        <CardContent>
          {workspace.blocked_suggestions.length === 0 ? (
            <p className="text-sm text-[var(--text-muted)]">
              No ungrounded or overreaching LLM suggestions were blocked.
            </p>
          ) : (
            <ul className="divide-y divide-[var(--border-subtle)]">
              {workspace.blocked_suggestions.map((b) => (
                <li key={b.id} className="py-2.5 first:pt-0 last:pb-0 text-sm">
                  <p className="font-medium text-rose-900 dark:text-rose-200">{b.claim_text}</p>
                  <p className="text-xs text-[var(--text-muted)] mt-0.5">{b.reason}</p>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
