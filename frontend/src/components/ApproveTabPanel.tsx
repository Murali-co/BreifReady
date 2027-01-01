"use client";

import { useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Crosshair,
  GitCompare,
  History,
  ShieldCheck,
} from "lucide-react";
import type { ProjectWorkspaceResponse, VersionDiffResponse } from "@/lib/api";
import { computeVerificationCoverage } from "@/lib/coverage";
import { formatDimensionLabel } from "@/lib/labels";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

interface ApproveTabPanelProps {
  workspace: ProjectWorkspaceResponse;
  checkedIds: Record<string, boolean>;
  onToggleChecked: (id: string) => void;
  fromVer: number | null;
  onFromVerChange: (v: number) => void;
  toVer: number | null;
  onToVerChange: (v: number) => void;
  diffResult: VersionDiffResponse | null;
  diffError: string | null;
  onRunDiff: (v1: number, v2: number) => Promise<void>;
  onInspectClaim: (claimId: string) => void;
  onCopyBrief: () => Promise<void>;
  onCopyChecklist: () => Promise<void>;
  canApprove: boolean;
  nextVersionNumber: number;
  onOpenApproveModal: () => void;
}

export function ApproveTabPanel({
  workspace,
  checkedIds,
  onToggleChecked,
  fromVer,
  onFromVerChange,
  toVer,
  onToVerChange,
  diffResult,
  diffError,
  onRunDiff,
  onInspectClaim,
  onCopyBrief,
  onCopyChecklist,
  canApprove,
  nextVersionNumber,
  onOpenApproveModal,
}: ApproveTabPanelProps) {
  const [diffLoading, setDiffLoading] = useState(false);

  const sortedVersions = useMemo(
    () => [...workspace.versions].sort((a, b) => a.number - b.number),
    [workspace.versions],
  );

  const effectiveFromVer =
    fromVer ?? (sortedVersions.length >= 1 ? sortedVersions[0]!.number : 1);
  const effectiveToVer =
    toVer ??
    (sortedVersions.length >= 2
      ? sortedVersions[sortedVersions.length - 1]!.number
      : effectiveFromVer);

  const verifiedScopeItems = useMemo(
    () => [
      ...workspace.brief_summary.confirmed,
      ...workspace.brief_summary.exclusions,
      ...workspace.brief_summary.client_duties,
    ],
    [workspace.brief_summary],
  );
  const coverage = useMemo(
    () => computeVerificationCoverage(workspace.brief_summary),
    [workspace.brief_summary],
  );

  const openConflicts = workspace.conflicts.filter((c) => c.status === "open");
  const unclearCount = workspace.brief_summary.to_be_confirmed.filter(
    (c) => c.classification === "Unclear" && c.subtype !== "Unclear • Conflict Flagged",
  ).length;
  const missingCount = workspace.brief_summary.to_be_confirmed.filter(
    (c) => c.classification === "Missing",
  ).length;
  const pendingProposalsCount = workspace.proposed_changes.filter(
    (p) => p.status.toLowerCase() === "proposed",
  ).length;

  async function handleCompare() {
    if (sortedVersions.length < 2) return;
    setDiffLoading(true);
    try {
      await onRunDiff(effectiveFromVer, effectiveToVer);
    } finally {
      setDiffLoading(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Primary Action Toolbar: Copy Brief / Copy Checklist / 1 Primary Approve Button */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] px-4 py-3 shadow-[var(--shadow-card)]">
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" size="sm" onClick={() => void onCopyBrief()}>
            <Copy className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Copy Brief</span>
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void onCopyChecklist()}
          >
            <ClipboardCheck className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Copy Checklist</span>
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {openConflicts.length > 0 && pendingProposalsCount === 0 && (
            <Badge variant="conflict">Blocked by active conflict</Badge>
          )}
          <Button
            type="button"
            variant="primary"
            size="md"
            onClick={onOpenApproveModal}
            disabled={!canApprove}
          >
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            <span>Approve Baseline v{nextVersionNumber}</span>
          </Button>
        </div>
      </div>

      {/* Readiness Assessment */}
      <Card aria-labelledby="readiness-heading">
        <CardHeader>
          <CardTitle id="readiness-heading" className="text-[18px]">
            <ShieldCheck className="h-4 w-4 text-emerald-500" aria-hidden="true" />
            <span>Readiness Assessment</span>
          </CardTitle>
          <Badge variant="neutral">Coverage shown separately from uncertainty</Badge>
        </CardHeader>

        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div
              className="rounded-xl border border-emerald-400/45 bg-emerald-500/8 p-4 space-y-2.5"
              data-testid="readiness-coverage-card"
            >
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-emerald-900 dark:text-emerald-200 flex items-center gap-1.5">
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" aria-hidden="true" />
                  <span>Verification Coverage</span>
                </h3>
                <span className="font-mono text-sm font-bold text-emerald-900 dark:text-emerald-200">
                  {coverage.percentage}% ({coverage.verifiedCount}/{coverage.totalCount})
                </span>
              </div>
              <div
                className="h-2 w-full rounded-full bg-emerald-950/15 dark:bg-emerald-950/60 overflow-hidden"
                role="progressbar"
                aria-label="Verification Coverage percentage"
                aria-valuenow={coverage.percentage}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <div
                  className="h-full rounded-full bg-emerald-500 transition-all duration-300"
                  style={{ width: `${coverage.percentage}%` }}
                />
              </div>
              <ul className="text-xs space-y-1 text-emerald-900 dark:text-emerald-200/90">
                <li>Confirmed Deliverables: {workspace.brief_summary.confirmed.length}</li>
                <li>Confirmed Exclusions: {workspace.brief_summary.exclusions.length}</li>
                <li>Client Duties: {workspace.brief_summary.client_duties.length}</li>
              </ul>
            </div>

            <div
              className="rounded-xl border border-amber-400/45 bg-amber-500/8 p-4 space-y-2.5"
              data-testid="readiness-uncertainty-card"
            >
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-amber-900 dark:text-amber-200 flex items-center gap-1.5">
                  <AlertTriangle className="h-3.5 w-3.5 text-amber-500" aria-hidden="true" />
                  <span>Unresolved Uncertainty</span>
                </h3>
                <span className="font-mono text-sm font-bold text-amber-900 dark:text-amber-200">
                  {workspace.blockers_count} Open Blockers
                </span>
              </div>
              <ul className="text-xs space-y-1 text-amber-900 dark:text-amber-200/90">
                <li>Open Conflicts: {openConflicts.length}</li>
                <li>Unclear Items: {unclearCount}</li>
                <li>Missing Dimensions: {missingCount}</li>
                <li>Pending Proposed Changes: {pendingProposalsCount}</li>
              </ul>
              {workspace.date_review_flags.length > 0 && (
                <p className="text-xs text-amber-800 dark:text-amber-200 flex items-center gap-1.5 pt-1">
                  <CalendarClock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>
                    Explicit dates flagged:{" "}
                    {workspace.date_review_flags.map((d) => d.date).join(", ")}
                  </span>
                </p>
              )}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Source-Anchored Checklist */}
      <Card aria-labelledby="checklist-heading">
        <CardHeader>
          <CardTitle id="checklist-heading" className="text-[18px]">
            <ClipboardCheck className="h-4 w-4 text-emerald-500" aria-hidden="true" />
            <span>Source-Anchored Checklist ({verifiedScopeItems.length})</span>
          </CardTitle>
          <Badge variant="confirmed">Verified Evidence Anchors</Badge>
        </CardHeader>
        <CardContent>
          {verifiedScopeItems.length === 0 ? (
            <p className="text-sm text-[var(--text-muted)]">
              No source-anchored verified deliverables yet.
            </p>
          ) : (
            <ul className="divide-y divide-[var(--border-subtle)]">
              {verifiedScopeItems.map((item) => {
                const firstEv = item.evidences[0];
                const isChecked = Boolean(checkedIds[item.id]);
                return (
                  <li
                    key={item.id}
                    className="py-3 first:pt-0 last:pb-0 flex flex-wrap items-start justify-between gap-2.5 text-sm"
                  >
                    <div className="flex items-start gap-2.5 min-w-0 flex-1">
                      <input
                        id={`chk-${item.id}`}
                        type="checkbox"
                        checked={isChecked}
                        onChange={() => onToggleChecked(item.id)}
                        className="mt-1 h-4 w-4 rounded accent-indigo-600 cursor-pointer"
                      />
                      <div className="min-w-0">
                        <label
                          htmlFor={`chk-${item.id}`}
                          className={`font-medium cursor-pointer block ${
                            isChecked ? "line-through text-[var(--text-muted)]" : ""
                          }`}
                        >
                          {item.claim_text}
                        </label>
                        <p className="text-xs text-[var(--text-muted)] mt-0.5">
                          <span className="font-medium text-[var(--text-primary)]">
                            {formatDimensionLabel(item.dimension)}
                          </span>{" "}
                          • {item.subtype ?? item.classification}
                        </p>
                      </div>
                    </div>
                    {firstEv && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => onInspectClaim(item.id)}
                      >
                        <Crosshair className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Source</span>
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* To Be Confirmed Blockers List */}
      <Card aria-labelledby="tbc-heading">
        <CardHeader>
          <CardTitle id="tbc-heading" className="text-[18px]">
            <AlertTriangle className="h-4 w-4 text-amber-500" aria-hidden="true" />
            <span>To Be Confirmed ({workspace.brief_summary.to_be_confirmed.length})</span>
          </CardTitle>
          <Badge variant="unclear">Open Blockers</Badge>
        </CardHeader>
        <CardContent>
          {workspace.brief_summary.to_be_confirmed.length === 0 ? (
            <p className="text-sm text-[var(--text-muted)]">
              No unresolved Missing or Unclear items remain.
            </p>
          ) : (
            <ul className="divide-y divide-[var(--border-subtle)]">
              {workspace.brief_summary.to_be_confirmed.map((item) => {
                const firstEv = item.evidences[0];
                return (
                  <li
                    key={item.id}
                    className="py-3 first:pt-0 last:pb-0 flex flex-wrap items-start justify-between gap-2 text-sm"
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge
                          variant={
                            item.subtype === "Unclear • Conflict Flagged"
                              ? "conflict"
                              : item.classification === "Missing"
                                ? "missing"
                                : "unclear"
                          }
                        >
                          {item.subtype ?? item.classification}
                        </Badge>
                        <span className="text-xs text-[var(--text-muted)] font-medium">
                          {formatDimensionLabel(item.dimension)}
                        </span>
                      </div>
                      <p className="font-medium text-[var(--text-primary)]">{item.claim_text}</p>
                    </div>
                    {firstEv && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => onInspectClaim(item.id)}
                      >
                        <Crosshair className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Source</span>
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* Version History & Visual Diff */}
      <Card aria-labelledby="versions-heading">
        <CardHeader>
          <CardTitle id="versions-heading" className="text-[18px]">
            <History className="h-4 w-4 text-indigo-500" aria-hidden="true" />
            <span>Version History &amp; Visual Diff ({sortedVersions.length})</span>
          </CardTitle>
          <Badge variant="neutral">Immutable Baselines</Badge>
        </CardHeader>

        <CardContent className="space-y-4">
          {sortedVersions.length === 0 ? (
            <p className="text-sm text-[var(--text-muted)]">
              No baseline approved yet. Approve v1 above once conflicts are resolved.
            </p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                {sortedVersions.map((v, i) => (
                  <div key={v.id} className="flex items-center gap-2">
                    <div className="rounded-xl border border-emerald-400/45 bg-emerald-500/8 px-3 py-2 text-xs">
                      <span className="font-bold text-emerald-800 dark:text-emerald-200">
                        v{v.number}
                      </span>{" "}
                      <span className="text-[var(--text-muted)]">({v.approved_by})</span>
                    </div>
                    {i < sortedVersions.length - 1 && (
                      <ArrowRight className="h-3.5 w-3.5 text-[var(--text-muted)]" aria-hidden="true" />
                    )}
                  </div>
                ))}
              </div>

              {sortedVersions.length >= 2 && (
                <div className="space-y-3 border-t border-[var(--border-subtle)] pt-3">
                  <div className="flex flex-wrap items-end gap-3">
                    <div>
                      <label
                        htmlFor="diff-v1"
                        className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                      >
                        Base Version
                      </label>
                      <select
                        id="diff-v1"
                        value={effectiveFromVer}
                        onChange={(e) => onFromVerChange(Number(e.target.value))}
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-1.5 text-sm text-[var(--text-primary)]"
                      >
                        {sortedVersions.map((v) => (
                          <option key={v.id} value={v.number}>
                            v{v.number}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label
                        htmlFor="diff-v2"
                        className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                      >
                        Compare Version
                      </label>
                      <select
                        id="diff-v2"
                        value={effectiveToVer}
                        onChange={(e) => onToVerChange(Number(e.target.value))}
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-1.5 text-sm text-[var(--text-primary)]"
                      >
                        {sortedVersions.map((v) => (
                          <option key={v.id} value={v.number}>
                            v{v.number}
                          </option>
                        ))}
                      </select>
                    </div>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => void handleCompare()}
                      disabled={diffLoading}
                    >
                      <GitCompare className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{diffLoading ? "Comparing…" : "Compare Versions"}</span>
                    </Button>
                  </div>

                  {diffError && (
                    <p role="alert" className="text-xs text-rose-600 dark:text-rose-300">
                      {diffError}
                    </p>
                  )}

                  {diffResult && (
                    <div
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/40 p-4 space-y-2.5 text-xs"
                      data-testid="version-diff-output"
                    >
                      <p className="font-semibold text-[var(--text-primary)]">
                        Diff: v{diffResult.from_version} → v{diffResult.to_version}
                      </p>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div className="rounded-lg border border-emerald-400/40 bg-emerald-500/8 p-3 space-y-1">
                          <p className="font-semibold text-emerald-700 dark:text-emerald-300">
                            + Added ({diffResult.added_claims.length})
                          </p>
                          <ul className="space-y-1">
                            {diffResult.added_claims.map((c, idx) => (
                              <li key={idx}>+ {String(c.claim_text ?? "")}</li>
                            ))}
                          </ul>
                        </div>
                        <div className="rounded-lg border border-rose-400/40 bg-rose-500/8 p-3 space-y-1">
                          <p className="font-semibold text-rose-700 dark:text-rose-300">
                            − Retired / Removed ({diffResult.removed_claims.length})
                          </p>
                          <ul className="space-y-1">
                            {diffResult.removed_claims.map((c, idx) => (
                              <li key={idx}>− {String(c.claim_text ?? "")}</li>
                            ))}
                          </ul>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
