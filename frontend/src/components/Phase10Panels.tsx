"use client";

import { useMemo, useState } from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Crosshair,
  FlaskConical,
  GitCompare,
  History,
  Layers,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import type {
  ProjectWorkspaceResponse,
  SimulateResponse,
  VersionDiffResponse,
} from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { ToastTone } from "@/components/ui/toast";

interface Phase10PanelsProps {
  workspace: ProjectWorkspaceResponse;
  onSelectClaim: (claimId: string) => void;
  onSimulate: (
    decisionTiers: Record<string, string>,
    questionAnswers: Record<string, string>,
  ) => Promise<SimulateResponse>;
  onDiffVersions: (v1: number, v2: number) => Promise<VersionDiffResponse>;
  onOpenApprovalModal: () => void;
  canApprove: boolean;
  nextVersionNumber: number;
  onCopyBrief: () => Promise<void>;
  onCopyChecklist: () => Promise<void>;
  onAnnounce?: (msg: string) => void;
  onToast?: (title: string, tone?: ToastTone) => void;
}

export function Phase10Panels({
  workspace,
  onSelectClaim,
  onSimulate,
  onDiffVersions,
  onOpenApprovalModal,
  canApprove,
  nextVersionNumber,
  onCopyBrief,
  onCopyChecklist,
  onAnnounce,
  onToast,
}: Phase10PanelsProps) {
  const [checkedIds, setCheckedIds] = useState<Record<string, boolean>>({});

  // Simulator state
  const decisionKeys = useMemo(() => {
    const keys = new Set<string>();
    for (const h of workspace.hypotheses) {
      keys.add(h.decision_key);
    }
    return Array.from(keys);
  }, [workspace.hypotheses]);

  const [simTiers, setSimTiers] = useState<Record<string, string>>({});
  const [simAnswers, setSimAnswers] = useState<Record<string, string>>({});
  const [simLoading, setSimLoading] = useState(false);
  const [simResult, setSimResult] = useState<SimulateResponse | null>(null);
  const [simError, setSimError] = useState<string | null>(null);

  // Version Diff state
  const sortedVersions = useMemo(
    () => [...workspace.versions].sort((a, b) => a.number - b.number),
    [workspace.versions],
  );
  const [fromVer, setFromVer] = useState<number | null>(null);
  const [toVer, setToVer] = useState<number | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffResult, setDiffResult] = useState<VersionDiffResponse | null>(null);
  const [diffError, setDiffError] = useState<string | null>(null);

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
  const totalAuditedClaims =
    verifiedScopeItems.length + workspace.brief_summary.to_be_confirmed.length;
  const verificationCoveragePct =
    totalAuditedClaims > 0
      ? Math.round((verifiedScopeItems.length / totalAuditedClaims) * 100)
      : 0;
  const openConflicts = workspace.conflicts.filter((c) => c.status === "open");
  const unclearCount = workspace.brief_summary.to_be_confirmed.filter(
    (c) => c.classification === "Unclear",
  ).length;
  const missingCount = workspace.brief_summary.to_be_confirmed.filter(
    (c) => c.classification === "Missing",
  ).length;
  const pendingProposalsCount = workspace.proposed_changes.filter(
    (p) => p.status.toLowerCase() === "proposed",
  ).length;

  const evidenceById = useMemo(() => {
    const map = new Map<
      string,
      { claimId: string; start: number; end: number; clause: string }
    >();
    for (const c of workspace.claims) {
      for (const ev of c.evidences) {
        map.set(ev.id, {
          claimId: c.id,
          start: ev.start,
          end: ev.end,
          clause: ev.full_clause,
        });
      }
    }
    return map;
  }, [workspace.claims]);

  function toggleChecklistItem(id: string) {
    setCheckedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  async function handleRunSimulation() {
    setSimError(null);
    setSimLoading(true);
    try {
      const tiersPayload: Record<string, string> = {};
      for (const key of decisionKeys) {
        if (simTiers[key]) {
          tiersPayload[key] = simTiers[key];
        }
      }
      const result = await onSimulate(tiersPayload, simAnswers);
      setSimResult(result);
      const summaryMsg = `Simulated preview ready: ${result.added_features.length} added features, highest complexity ${result.highest_complexity}.`;
      onAnnounce?.(summaryMsg);
      onToast?.("Simulated scope preview updated (read-only)", "info");
    } catch (err) {
      setSimError(err instanceof Error ? err.message : "Simulation failed.");
    } finally {
      setSimLoading(false);
    }
  }

  async function handleRunDiff() {
    setDiffError(null);
    setDiffLoading(true);
    try {
      const diff = await onDiffVersions(effectiveFromVer, effectiveToVer);
      setDiffResult(diff);
      onAnnounce?.(
        `Loaded diff v${diff.from_version} to v${diff.to_version}: ${diff.added_claims.length} added, ${diff.removed_claims.length} removed, ${diff.changed_claims.length} changed.`,
      );
      onToast?.(`Compared v${diff.from_version} → v${diff.to_version}`, "info");
    } catch (err) {
      setDiffError(err instanceof Error ? err.message : "Version diff failed.");
    } finally {
      setDiffLoading(false);
    }
  }

  return (
    <div className="space-y-5">
      {/* 5A. Readiness Assessment + Primary Approve & Export Actions */}
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.22, delay: 0.16 }}
      >
        <Card aria-labelledby="readiness-heading">
          <CardHeader>
            <CardTitle id="readiness-heading">
              <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              <span>Readiness Assessment</span>
            </CardTitle>
            <Badge variant="neutral">Coverage shown separately from uncertainty</Badge>
          </CardHeader>

          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div
                className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-4 space-y-2.5"
                data-testid="readiness-coverage-card"
              >
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold text-emerald-950 dark:text-emerald-200 flex items-center gap-1.5">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" aria-hidden="true" />
                    <span>Verification Coverage</span>
                  </h3>
                  <span className="font-mono text-sm font-bold text-emerald-900 dark:text-emerald-200">
                    {verificationCoveragePct}% ({verifiedScopeItems.length}/{totalAuditedClaims})
                  </span>
                </div>
                <div
                  className="h-2 w-full rounded-full bg-emerald-950/15 dark:bg-emerald-950/60 overflow-hidden"
                  role="progressbar"
                  aria-label="Verification Coverage percentage"
                  aria-valuenow={verificationCoveragePct}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-emerald-400 transition-all duration-300"
                    style={{ width: `${verificationCoveragePct}%` }}
                  />
                </div>
                <ul className="text-xs space-y-1 text-emerald-900 dark:text-emerald-200/90">
                  <li>Confirmed Deliverables: {workspace.brief_summary.confirmed.length}</li>
                  <li>Confirmed Exclusions: {workspace.brief_summary.exclusions.length}</li>
                  <li>Client Duties: {workspace.brief_summary.client_duties.length}</li>
                </ul>
              </div>

              <div
                className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-4 space-y-2.5"
                data-testid="readiness-uncertainty-card"
              >
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold text-amber-950 dark:text-amber-200 flex items-center gap-1.5">
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-500" aria-hidden="true" />
                    <span>Unresolved Uncertainty</span>
                  </h3>
                  <span className="font-mono text-sm font-bold text-amber-900 dark:text-amber-200">
                    {workspace.blockers_count} Open Blockers
                  </span>
                </div>
                <ul className="text-xs space-y-1 text-amber-900 dark:text-amber-200/90">
                  <li>Unclear Items: {unclearCount}</li>
                  <li>Missing Topics: {missingCount}</li>
                  <li>Active Conflicts: {openConflicts.length}</li>
                  <li>Pending Proposed Changes: {pendingProposalsCount}</li>
                </ul>
              </div>
            </div>

            {workspace.date_review_flags.length > 0 && (
              <div className="rounded-xl border border-indigo-500/35 bg-indigo-500/10 p-3.5 text-xs space-y-1.5">
                <p className="font-semibold text-indigo-950 dark:text-indigo-200 flex items-center gap-1.5">
                  <CalendarClock className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
                  <span>Calendar / Date Checks</span>
                </p>
                <ul className="space-y-1 text-indigo-900 dark:text-indigo-200/90">
                  {workspace.date_review_flags.map((df, i) => (
                    <li key={i}>
                      <strong>{df.date ?? "Date"}</strong>: {df.note ?? "Verify calendar date"}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Primary Approve + Secondary Copy Brief / Copy Checklist */}
            <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-[var(--border-subtle)]">
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" size="sm" onClick={() => void onCopyBrief()}>
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Copy Brief</span>
                </Button>
                <Button variant="outline" size="sm" onClick={() => void onCopyChecklist()}>
                  <ClipboardCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Copy Checklist</span>
                </Button>
              </div>

              <Button
                variant="emerald"
                size="md"
                onClick={onOpenApprovalModal}
                disabled={!canApprove}
              >
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                <span>Approve Baseline v{nextVersionNumber}</span>
              </Button>
            </div>
          </CardContent>
        </Card>
      </motion.div>

      {/* 5B. Source-Anchored Checklist */}
      <Card aria-labelledby="checklist-heading">
        <CardHeader>
          <CardTitle id="checklist-heading">
            <ClipboardCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            <span>Source-Anchored Checklist ({verifiedScopeItems.length})</span>
          </CardTitle>
          <Badge variant="confirmed">Verified Evidence Anchors</Badge>
        </CardHeader>
        <CardContent>
          {verifiedScopeItems.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">
              No source-anchored verified deliverables yet.
            </p>
          ) : (
            <ul className="space-y-2">
              {verifiedScopeItems.map((item) => {
                const firstEv = item.evidences[0];
                const isChecked = Boolean(checkedIds[item.id]);
                return (
                  <li
                    key={item.id}
                    className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/35 p-3 flex flex-wrap items-start justify-between gap-2.5 text-sm transition-colors hover:border-indigo-400/40"
                  >
                    <div className="flex items-start gap-2.5 min-w-0 flex-1">
                      <input
                        id={`chk-${item.id}`}
                        type="checkbox"
                        checked={isChecked}
                        onChange={() => toggleChecklistItem(item.id)}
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
                          <code>{item.dimension}</code> • {item.subtype ?? item.classification}
                        </p>
                      </div>
                    </div>
                    {firstEv && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => onSelectClaim(item.id)}
                        className="font-mono text-[11px] shrink-0"
                      >
                        <Crosshair className="h-3 w-3" aria-hidden="true" />
                        <span>
                          Source [{firstEv.start}:{firstEv.end}]
                        </span>
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* 5C. To Be Confirmed Blockers & Dual-Quote Contradictions */}
      <Card aria-labelledby="tbc-heading">
        <CardHeader>
          <CardTitle id="tbc-heading">
            <AlertTriangle className="h-4 w-4 text-amber-400" aria-hidden="true" />
            <span>To Be Confirmed ({workspace.brief_summary.to_be_confirmed.length})</span>
          </CardTitle>
          <Badge variant="unclear">Open Blockers</Badge>
        </CardHeader>
        <CardContent className="space-y-3.5">
          {openConflicts.length > 0 && (
            <div className="rounded-xl border border-rose-500/45 bg-rose-500/10 p-4 space-y-3">
              <h3 className="text-xs font-semibold text-rose-950 dark:text-rose-200 flex items-center gap-1.5">
                <AlertTriangle className="h-4 w-4 text-rose-500" aria-hidden="true" />
                <span>Active Contradictions Blocking Approval ({openConflicts.length})</span>
              </h3>
              <ul className="space-y-3 text-xs text-rose-950 dark:text-rose-100">
                {openConflicts.map((cf) => {
                  const evA = evidenceById.get(cf.evidence_a_id);
                  const evB = evidenceById.get(cf.evidence_b_id);
                  return (
                    <li
                      key={cf.id}
                      className="space-y-2 border-t border-rose-500/30 pt-2.5 first:border-t-0 first:pt-0"
                    >
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <div className="rounded-lg border border-rose-500/35 bg-[var(--surface-card)] p-2.5">
                          <span className="font-mono text-[10px] uppercase tracking-wider text-rose-500 font-semibold block mb-1">
                            Quote A (Earlier Rule)
                          </span>
                          <p className="italic">&ldquo;{evA?.clause ?? cf.evidence_a_id}&rdquo;</p>
                        </div>
                        <div className="rounded-lg border border-rose-500/35 bg-[var(--surface-card)] p-2.5">
                          <span className="font-mono text-[10px] uppercase tracking-wider text-rose-500 font-semibold block mb-1">
                            Quote B (New Rule)
                          </span>
                          <p className="italic">&ldquo;{evB?.clause ?? cf.evidence_b_id}&rdquo;</p>
                        </div>
                      </div>
                      {cf.resolution_note && (
                        <p className="text-[11px] text-rose-800 dark:text-rose-200">
                          {cf.resolution_note}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          {workspace.brief_summary.to_be_confirmed.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">
              All extracted topics are confirmed or explicitly excluded.
            </p>
          ) : (
            <ul className="space-y-2">
              {workspace.brief_summary.to_be_confirmed.map((item) => (
                <li
                  key={item.id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/35 p-3 text-sm flex flex-wrap items-start justify-between gap-2.5"
                >
                  <div className="space-y-1 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant={item.classification === "Missing" ? "missing" : "unclear"}>
                        {item.classification === "Missing" ? "○ Missing" : "? Unclear"}
                      </Badge>
                      <span className="font-medium text-[var(--text-primary)]">
                        {item.claim_text}
                      </span>
                    </div>
                    <p className="text-xs text-[var(--text-muted)]">
                      <code>{item.dimension}</code>
                      {item.reason ? ` • ${item.reason}` : ""}
                    </p>
                  </div>
                  {item.evidences.length > 0 && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => onSelectClaim(item.id)}
                      className="shrink-0"
                    >
                      <Crosshair className="h-3 w-3" aria-hidden="true" />
                      <span>Inspect quote</span>
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* 6A. 8-Area Scope Change Impact Preview */}
      {workspace.proposed_changes.length > 0 && (
        <Card aria-labelledby="impact-preview-heading">
          <CardHeader>
            <CardTitle id="impact-preview-heading">
              <Layers className="h-4 w-4 text-indigo-400" aria-hidden="true" />
              <span>8-Area Impact Preview ({workspace.proposed_changes.length})</span>
            </CardTitle>
            <Badge variant="indigo">
              <Sparkles className="h-3 w-3" aria-hidden="true" />
              Proposed • Pending Human Approval
            </Badge>
          </CardHeader>

          <CardContent className="space-y-4">
            {workspace.proposed_changes.map((prop) => (
              <div
                key={`${prop.old_claim_id}-${prop.status}`}
                className="rounded-xl border border-indigo-500/35 bg-indigo-500/5 p-4 space-y-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Badge variant="unclear">Status: {prop.status}</Badge>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                  <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5">
                    <span className="font-semibold text-rose-500 block mb-0.5">
                      Retires on approval
                    </span>
                    <p>{prop.old_rule_text}</p>
                  </div>
                  <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5">
                    <span className="font-semibold text-emerald-500 block mb-0.5">New rule</span>
                    <p>{prop.new_rule_text}</p>
                  </div>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  {prop.impact_preview.map((area) => (
                    <div
                      key={area.area}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-3 text-xs space-y-1 transition-colors hover:border-indigo-400/45"
                    >
                      <p className="font-semibold text-[var(--text-primary)]">{area.area}</p>
                      <p className="text-[var(--text-muted)] leading-relaxed">{area.impact}</p>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {/* 6B. Deterministic Answer Simulator */}
      <Card aria-labelledby="simulator-heading">
        <CardHeader>
          <CardTitle id="simulator-heading">
            <FlaskConical className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            <span>Answer Simulator</span>
          </CardTitle>
          <Badge variant="neutral">Read-Only Preview • 0 LLM calls • No DB writes</Badge>
        </CardHeader>

        <CardContent>
          {decisionKeys.length === 0 && workspace.questions.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">
              Analyze a message with open decisions to simulate scope outcomes without saving.
            </p>
          ) : (
            <div className="space-y-4">
              {decisionKeys.length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {decisionKeys.map((decKey) => (
                    <div key={decKey}>
                      <label
                        htmlFor={`sim-tier-${decKey}`}
                        className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                      >
                        Scenario Tier for <code>{decKey}</code>
                      </label>
                      <select
                        id={`sim-tier-${decKey}`}
                        value={simTiers[decKey] ?? ""}
                        onChange={(e) =>
                          setSimTiers((prev) => ({ ...prev, [decKey]: e.target.value }))
                        }
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 px-3 py-2 text-xs text-[var(--text-primary)]"
                      >
                        <option value="">Unselected (keep open)</option>
                        <option value="Minimal">Minimal (A)</option>
                        <option value="Intermediate">Intermediate (B)</option>
                        <option value="Comprehensive">Comprehensive (C)</option>
                      </select>
                    </div>
                  ))}
                </div>
              )}

              {workspace.questions.length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {workspace.questions.map((q) => (
                    <div key={q.id}>
                      <label
                        htmlFor={`sim-q-${q.id}`}
                        className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                      >
                        Simulated answer: {q.text}
                      </label>
                      <select
                        id={`sim-q-${q.id}`}
                        value={simAnswers[q.id] ?? "Not sure"}
                        onChange={(e) =>
                          setSimAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                        }
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 px-3 py-2 text-xs text-[var(--text-primary)]"
                      >
                        {q.options.map((opt) => (
                          <option key={opt} value={opt}>
                            {opt}
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}
                </div>
              )}

              <Button
                variant="primary"
                size="sm"
                onClick={() => void handleRunSimulation()}
                disabled={simLoading}
              >
                <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{simLoading ? "Simulating…" : "Run Simulation (Read-Only)"}</span>
              </Button>

              {simError && (
                <p role="alert" className="text-xs text-rose-500">
                  {simError}
                </p>
              )}

              {simResult && (
                <motion.div
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  data-testid="simulation-result"
                  className="rounded-xl border border-indigo-500/40 bg-indigo-500/10 p-3.5 text-xs space-y-2"
                >
                  <p className="font-semibold text-indigo-950 dark:text-indigo-200">
                    {simResult.label}
                  </p>
                  <p className="text-[var(--text-primary)]">
                    Highest Complexity: <strong>{simResult.highest_complexity}</strong> • Remaining
                    Open Questions: <strong>{simResult.remaining_open_questions}</strong>
                  </p>
                  {simResult.added_features.length > 0 && (
                    <p>
                      <strong>Added Features:</strong> {simResult.added_features.join(", ")}
                    </p>
                  )}
                  {simResult.added_permissions.length > 0 && (
                    <p>
                      <strong>Permissions:</strong> {simResult.added_permissions.join(", ")}
                    </p>
                  )}
                  {simResult.added_dependencies.length > 0 && (
                    <p>
                      <strong>Dependencies:</strong> {simResult.added_dependencies.join(", ")}
                    </p>
                  )}
                </motion.div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 6C. Version Timeline & Visual Diff */}
      <Card aria-labelledby="versions-diff-heading">
        <CardHeader>
          <CardTitle id="versions-diff-heading">
            <History className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            <span>Version History &amp; Visual Diff ({sortedVersions.length})</span>
          </CardTitle>
          <Badge variant="neutral">Immutable Snapshots</Badge>
        </CardHeader>

        <CardContent>
          {sortedVersions.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">
              No immutable baselines approved yet. Resolve blockers or inspect uncertainty before
              approving v1.
            </p>
          ) : (
            <div className="space-y-4">
              {/* Visual Version Timeline */}
              <ol className="flex flex-wrap items-center gap-2">
                {sortedVersions.map((ver, index) => (
                  <li key={ver.id} className="flex items-center gap-2">
                    <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 text-xs">
                      <div className="flex items-center gap-2 font-semibold text-emerald-950 dark:text-emerald-200">
                        <span>Baseline v{ver.number}</span>
                        <Badge variant="confirmed" className="text-[10px] py-0 px-1.5">
                          Read-only
                        </Badge>
                      </div>
                      <p className="text-[11px] text-[var(--text-muted)] mt-0.5">
                        {ver.approved_by} • {new Date(ver.approved_at).toLocaleString()}
                      </p>
                    </div>
                    {index < sortedVersions.length - 1 && (
                      <ArrowRight
                        className="h-4 w-4 text-indigo-400 shrink-0"
                        aria-hidden="true"
                      />
                    )}
                  </li>
                ))}
              </ol>

              {sortedVersions.length >= 2 && (
                <div className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                  <div className="flex flex-wrap items-end gap-3">
                    <div>
                      <label
                        htmlFor="diff-from-select"
                        className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                      >
                        Base Version
                      </label>
                      <select
                        id="diff-from-select"
                        value={effectiveFromVer}
                        onChange={(e) => setFromVer(Number(e.target.value))}
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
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
                        htmlFor="diff-to-select"
                        className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                      >
                        Compare Version
                      </label>
                      <select
                        id="diff-to-select"
                        value={effectiveToVer}
                        onChange={(e) => setToVer(Number(e.target.value))}
                        className="rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
                      >
                        {sortedVersions.map((v) => (
                          <option key={v.id} value={v.number}>
                            v{v.number}
                          </option>
                        ))}
                      </select>
                    </div>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => void handleRunDiff()}
                      disabled={diffLoading}
                    >
                      <GitCompare className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{diffLoading ? "Comparing…" : "Compare Versions"}</span>
                    </Button>
                  </div>

                  {diffError && (
                    <p role="alert" className="text-xs text-rose-500">
                      {diffError}
                    </p>
                  )}

                  {diffResult && (
                    <motion.div
                      initial={{ opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      data-testid="version-diff-output"
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/40 p-3.5 text-xs space-y-2.5"
                    >
                      <p className="font-semibold text-[var(--text-primary)]">
                        Diff: v{diffResult.from_version} → v{diffResult.to_version}
                      </p>
                      {diffResult.added_claims.length > 0 && (
                        <div className="space-y-1">
                          <p className="font-semibold text-emerald-700 dark:text-emerald-300">
                            + Added ({diffResult.added_claims.length})
                          </p>
                          <ul className="space-y-1">
                            {diffResult.added_claims.map((c, idx) => (
                              <li
                                key={idx}
                                className="rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1.5 text-emerald-950 dark:text-emerald-100"
                              >
                                + {String(c.claim_text ?? "")}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {diffResult.removed_claims.length > 0 && (
                        <div className="space-y-1">
                          <p className="font-semibold text-rose-700 dark:text-rose-300">
                            − Retired / Removed ({diffResult.removed_claims.length})
                          </p>
                          <ul className="space-y-1">
                            {diffResult.removed_claims.map((c, idx) => (
                              <li
                                key={idx}
                                className="rounded-lg border border-rose-500/35 bg-rose-500/10 px-2.5 py-1.5 text-rose-950 dark:text-rose-100"
                              >
                                − {String(c.claim_text ?? "")}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {diffResult.changed_claims.length > 0 && (
                        <div className="space-y-1">
                          <p className="font-semibold text-amber-700 dark:text-amber-300">
                            Δ Changed ({diffResult.changed_claims.length})
                          </p>
                          <ul className="space-y-1">
                            {diffResult.changed_claims.map((c, idx) => (
                              <li
                                key={idx}
                                className="rounded-lg border border-amber-500/35 bg-amber-500/10 px-2.5 py-1.5 text-amber-950 dark:text-amber-100"
                              >
                                Δ {String(c.claim_text ?? JSON.stringify(c))}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </motion.div>
                  )}
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
