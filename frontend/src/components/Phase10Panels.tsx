"use client";

import { useMemo, useState } from "react";
import type {
  ProjectWorkspaceResponse,
  SimulateResponse,
  VersionDiffResponse,
} from "@/lib/api";

interface Phase10PanelsProps {
  workspace: ProjectWorkspaceResponse;
  onSelectClaim: (claimId: string) => void;
  onSimulate: (
    decisionTiers: Record<string, string>,
    questionAnswers: Record<string, string>,
  ) => Promise<SimulateResponse>;
  onDiffVersions: (v1: number, v2: number) => Promise<VersionDiffResponse>;
  onAnnounce?: (msg: string) => void;
}

export function Phase10Panels({
  workspace,
  onSelectClaim,
  onSimulate,
  onDiffVersions,
  onAnnounce,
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

  // Readiness metrics: explicitly separate Verification Coverage vs Unresolved Uncertainty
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

  // Map evidence id -> message turn + full clause + offsets for conflict quotes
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
      onAnnounce?.(
        `Simulated preview ready: ${result.added_features.length} added features, highest complexity ${result.highest_complexity}.`,
      );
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
    } catch (err) {
      setDiffError(err instanceof Error ? err.message : "Version diff failed.");
    } finally {
      setDiffLoading(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* 1. Readiness Panel: Verification Coverage vs Unresolved Uncertainty */}
      <section
        aria-labelledby="readiness-heading"
        className="rounded-lg border p-4 space-y-4"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="readiness-heading" className="text-lg font-semibold">
            Readiness Assessment
          </h2>
          <span
            className="text-xs rounded border px-2 py-0.5"
            style={{ borderColor: "var(--border-subtle)", color: "var(--text-muted)" }}
          >
            Coverage shown separately from uncertainty
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div
            className="rounded border border-emerald-400 bg-emerald-50/70 p-3 space-y-2 dark:border-emerald-700 dark:bg-emerald-950/30"
            data-testid="readiness-coverage-card"
          >
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-emerald-950 dark:text-emerald-100">
                ✓ Verification Coverage
              </h3>
              <span className="text-sm font-bold text-emerald-900 dark:text-emerald-100">
                {verificationCoveragePct}% ({verifiedScopeItems.length}/{totalAuditedClaims})
              </span>
            </div>
            <div
              className="h-2 w-full rounded bg-emerald-200 dark:bg-emerald-900/60 overflow-hidden"
              role="progressbar"
              aria-label="Verification Coverage percentage"
              aria-valuenow={verificationCoveragePct}
              aria-valuemin={0}
              aria-valuemax={100}
            >
              <div
                className="h-full bg-emerald-700 dark:bg-emerald-400"
                style={{ width: `${verificationCoveragePct}%` }}
              />
            </div>
            <ul className="text-xs space-y-0.5 text-emerald-950 dark:text-emerald-100">
              <li>Confirmed Deliverables: {workspace.brief_summary.confirmed.length}</li>
              <li>Confirmed Exclusions: {workspace.brief_summary.exclusions.length}</li>
              <li>Client Duties: {workspace.brief_summary.client_duties.length}</li>
            </ul>
          </div>

          <div
            className="rounded border border-amber-400 bg-amber-50/70 p-3 space-y-2 dark:border-amber-700 dark:bg-amber-950/30"
            data-testid="readiness-uncertainty-card"
          >
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-amber-950 dark:text-amber-100">
                ⚠ Unresolved Uncertainty
              </h3>
              <span className="text-sm font-bold text-amber-900 dark:text-amber-100">
                {workspace.blockers_count} Open Blockers
              </span>
            </div>
            <ul className="text-xs space-y-0.5 text-amber-950 dark:text-amber-100">
              <li>Unclear Items: {unclearCount}</li>
              <li>Missing Topics: {missingCount}</li>
              <li>Active Conflicts: {openConflicts.length}</li>
              <li>Pending Proposed Changes: {pendingProposalsCount}</li>
            </ul>
          </div>
        </div>

        {workspace.date_review_flags.length > 0 && (
          <div className="rounded border border-sky-400 bg-sky-50/70 p-3 text-xs space-y-1 dark:border-sky-700 dark:bg-sky-950/30">
            <p className="font-semibold text-sky-950 dark:text-sky-100">
              Calendar / Date Checks
            </p>
            <ul className="space-y-1 text-sky-900 dark:text-sky-100">
              {workspace.date_review_flags.map((df, i) => (
                <li key={i}>
                  <strong>{df.date ?? "Date"}</strong>: {df.note ?? "Verify calendar date"}
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* 2. Source-Anchored Checklist */}
      <section
        aria-labelledby="checklist-heading"
        className="rounded-lg border p-4 space-y-3"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <h2 id="checklist-heading" className="text-lg font-semibold">
          Source-Anchored Checklist ({verifiedScopeItems.length})
        </h2>
        {verifiedScopeItems.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            No source-anchored verified items yet.
          </p>
        ) : (
          <ul className="space-y-2">
            {verifiedScopeItems.map((item) => {
              const firstEv = item.evidences[0];
              const isChecked = Boolean(checkedIds[item.id]);
              return (
                <li
                  key={item.id}
                  className="rounded border p-2.5 flex flex-wrap items-start justify-between gap-2 text-sm"
                  style={{ borderColor: "var(--border-subtle)" }}
                >
                  <div className="flex items-start gap-2.5">
                    <input
                      id={`chk-${item.id}`}
                      type="checkbox"
                      checked={isChecked}
                      onChange={() => toggleChecklistItem(item.id)}
                      className="mt-1 h-4 w-4 accent-emerald-700"
                    />
                    <div>
                      <label htmlFor={`chk-${item.id}`} className="font-medium cursor-pointer">
                        {item.claim_text}
                      </label>
                      <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                        [{item.dimension}] • {item.subtype ?? item.classification}
                      </p>
                    </div>
                  </div>
                  {firstEv && (
                    <button
                      type="button"
                      onClick={() => onSelectClaim(item.id)}
                      className="rounded border px-2 py-1 text-xs underline shrink-0"
                      style={{ borderColor: "var(--border-subtle)" }}
                    >
                      Source [{firstEv.start}:{firstEv.end}]
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {/* 3. To Be Confirmed List & Active Conflicts */}
      <section
        aria-labelledby="tbc-heading"
        className="rounded-lg border p-4 space-y-3"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <h2 id="tbc-heading" className="text-lg font-semibold">
          To Be Confirmed ({workspace.brief_summary.to_be_confirmed.length})
        </h2>

        {openConflicts.length > 0 && (
          <div className="rounded border border-red-400 bg-red-50/70 p-3 space-y-2 dark:border-red-700 dark:bg-red-950/30">
            <h3 className="text-sm font-semibold text-red-950 dark:text-red-100">
              ⚠ Active Contradictions Blocking Approval ({openConflicts.length})
            </h3>
            <ul className="space-y-2 text-xs text-red-950 dark:text-red-100">
              {openConflicts.map((cf) => {
                const evA = evidenceById.get(cf.evidence_a_id);
                const evB = evidenceById.get(cf.evidence_b_id);
                return (
                  <li key={cf.id} className="space-y-1 border-t pt-1.5 border-red-300 dark:border-red-800 first:border-t-0 first:pt-0">
                    <p>
                      <strong>Quote A:</strong> &ldquo;{evA?.clause ?? cf.evidence_a_id}&rdquo;
                    </p>
                    <p>
                      <strong>Quote B:</strong> &ldquo;{evB?.clause ?? cf.evidence_b_id}&rdquo;
                    </p>
                    {cf.resolution_note && <p>{cf.resolution_note}</p>}
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {workspace.brief_summary.to_be_confirmed.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            All extracted topics are confirmed or excluded.
          </p>
        ) : (
          <ul className="space-y-2">
            {workspace.brief_summary.to_be_confirmed.map((item) => (
              <li
                key={item.id}
                className="rounded border p-2.5 text-sm flex flex-wrap items-start justify-between gap-2"
                style={{ borderColor: "var(--border-subtle)" }}
              >
                <div className="space-y-0.5">
                  <p className="font-medium">
                    <span className="mr-1.5 font-semibold">
                      {item.classification === "Missing" ? "○ Missing:" : "? Unclear:"}
                    </span>
                    {item.claim_text}
                  </p>
                  <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                    [{item.dimension}] {item.reason ? `• ${item.reason}` : ""}
                  </p>
                </div>
                {item.evidences.length > 0 && (
                  <button
                    type="button"
                    onClick={() => onSelectClaim(item.id)}
                    className="rounded border px-2 py-1 text-xs underline shrink-0"
                    style={{ borderColor: "var(--border-subtle)" }}
                  >
                    Inspect quote
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* 4. Proposed Impact Preview (8-area breakdown before M4 approval) */}
      {workspace.proposed_changes.length > 0 && (
        <section
          aria-labelledby="impact-preview-heading"
          className="rounded-lg border p-4 space-y-3"
          style={{
            backgroundColor: "var(--surface-card)",
            borderColor: "var(--border-subtle)",
          }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="impact-preview-heading" className="text-lg font-semibold">
              8-Area Impact Preview ({workspace.proposed_changes.length})
            </h2>
            <span className="rounded border border-sky-400 bg-sky-100 px-2 py-0.5 text-xs font-semibold text-sky-900 dark:border-sky-700 dark:bg-sky-900/50 dark:text-sky-100">
              Proposed • Pending Human Approval
            </span>
          </div>

          {workspace.proposed_changes.map((prop) => (
            <div
              key={`${prop.old_claim_id}-${prop.status}`}
              className="rounded border p-3 space-y-3"
              style={{ borderColor: "var(--border-subtle)" }}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="rounded border border-amber-400 bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900 dark:border-amber-700 dark:bg-amber-900/50 dark:text-amber-100">
                  Status: {prop.status}
                </span>
              </div>
              <div className="text-xs space-y-1">
                <p>
                  <strong>Retires on approval:</strong> {prop.old_rule_text}
                </p>
                <p>
                  <strong>New rule:</strong> {prop.new_rule_text}
                </p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {prop.impact_preview.map((area) => (
                  <div
                    key={area.area}
                    className="rounded border p-2 text-xs space-y-0.5"
                    style={{ borderColor: "var(--border-subtle)" }}
                  >
                    <p className="font-semibold">{area.area}</p>
                    <p style={{ color: "var(--text-muted)" }}>{area.impact}</p>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </section>
      )}

      {/* 5. Deterministic Answer Simulator (Read-Only, 0 LLM Calls, 0 DB Writes) */}
      <section
        aria-labelledby="simulator-heading"
        className="rounded-lg border p-4 space-y-3"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="simulator-heading" className="text-lg font-semibold">
            Answer Simulator
          </h2>
          <span
            className="text-xs rounded border px-2 py-0.5"
            style={{ borderColor: "var(--border-subtle)", color: "var(--text-muted)" }}
          >
            Read-Only Preview • 0 LLM calls • No DB writes
          </span>
        </div>

        {decisionKeys.length === 0 && workspace.questions.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            Analyze a message with open decisions to simulate scope outcomes.
          </p>
        ) : (
          <div className="space-y-3">
            {decisionKeys.length > 0 && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {decisionKeys.map((decKey) => (
                  <div key={decKey}>
                    <label
                      htmlFor={`sim-tier-${decKey}`}
                      className="block text-xs font-medium mb-1"
                    >
                      Scenario Tier for <code>{decKey}</code>
                    </label>
                    <select
                      id={`sim-tier-${decKey}`}
                      value={simTiers[decKey] ?? ""}
                      onChange={(e) =>
                        setSimTiers((prev) => ({ ...prev, [decKey]: e.target.value }))
                      }
                      className="w-full rounded border px-2.5 py-1.5 text-xs bg-transparent"
                      style={{ borderColor: "var(--border-subtle)" }}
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
                      className="block text-xs font-medium mb-1"
                    >
                      Simulated answer: {q.text}
                    </label>
                    <select
                      id={`sim-q-${q.id}`}
                      value={simAnswers[q.id] ?? "Not sure"}
                      onChange={(e) =>
                        setSimAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                      }
                      className="w-full rounded border px-2.5 py-1.5 text-xs bg-transparent"
                      style={{ borderColor: "var(--border-subtle)" }}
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

            <button
              type="button"
              onClick={() => void handleRunSimulation()}
              disabled={simLoading}
              className="rounded bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
            >
              {simLoading ? "Simulating…" : "Run Simulation (Read-Only)"}
            </button>

            {simError && (
              <p role="alert" className="text-xs text-red-700 dark:text-red-300">
                {simError}
              </p>
            )}

            {simResult && (
              <div
                data-testid="simulation-result"
                className="rounded border border-sky-400 bg-sky-50/60 p-3 text-xs space-y-2 dark:border-sky-700 dark:bg-sky-950/30"
              >
                <p className="font-semibold text-sky-950 dark:text-sky-100">
                  {simResult.label}
                </p>
                <p>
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
              </div>
            )}
          </div>
        )}
      </section>

      {/* 6. Version History & Visual Diff */}
      <section
        aria-labelledby="versions-diff-heading"
        className="rounded-lg border p-4 space-y-3"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <h2 id="versions-diff-heading" className="text-lg font-semibold">
          Version History &amp; Visual Diff ({sortedVersions.length})
        </h2>

        {sortedVersions.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            No approved baseline versions yet.
          </p>
        ) : (
          <div className="space-y-3">
            <ul className="space-y-2">
              {sortedVersions.map((ver) => (
                <li
                  key={ver.id}
                  className="rounded border p-2.5 text-xs flex flex-wrap items-center justify-between gap-2"
                  style={{ borderColor: "var(--border-subtle)" }}
                >
                  <div>
                    <span className="font-bold">Baseline v{ver.number}</span> (Immutable) •
                    Approved by <strong>{ver.approved_by}</strong>
                  </div>
                  <span style={{ color: "var(--text-muted)" }}>
                    {new Date(ver.approved_at).toLocaleString()}
                  </span>
                </li>
              ))}
            </ul>

            {sortedVersions.length >= 2 && (
              <div className="space-y-3 border-t pt-3" style={{ borderColor: "var(--border-subtle)" }}>
                <div className="flex flex-wrap items-end gap-3">
                  <div>
                    <label htmlFor="diff-from-select" className="block text-xs font-medium mb-1">
                      Base Version
                    </label>
                    <select
                      id="diff-from-select"
                      value={effectiveFromVer}
                      onChange={(e) => setFromVer(Number(e.target.value))}
                      className="rounded border px-2.5 py-1 text-xs bg-transparent"
                      style={{ borderColor: "var(--border-subtle)" }}
                    >
                      {sortedVersions.map((v) => (
                        <option key={v.id} value={v.number}>
                          v{v.number}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="diff-to-select" className="block text-xs font-medium mb-1">
                      Compare Version
                    </label>
                    <select
                      id="diff-to-select"
                      value={effectiveToVer}
                      onChange={(e) => setToVer(Number(e.target.value))}
                      className="rounded border px-2.5 py-1 text-xs bg-transparent"
                      style={{ borderColor: "var(--border-subtle)" }}
                    >
                      {sortedVersions.map((v) => (
                        <option key={v.id} value={v.number}>
                          v{v.number}
                        </option>
                      ))}
                    </select>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleRunDiff()}
                    disabled={diffLoading}
                    className="rounded bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 dark:bg-slate-100 dark:text-slate-900 disabled:opacity-50"
                  >
                    {diffLoading ? "Comparing…" : "Compare Versions"}
                  </button>
                </div>

                {diffError && (
                  <p role="alert" className="text-xs text-red-700 dark:text-red-300">
                    {diffError}
                  </p>
                )}

                {diffResult && (
                  <div
                    data-testid="version-diff-output"
                    className="rounded border p-3 text-xs space-y-2"
                    style={{ borderColor: "var(--border-subtle)" }}
                  >
                    <p className="font-semibold">
                      Diff: v{diffResult.from_version} → v{diffResult.to_version}
                    </p>
                    {diffResult.added_claims.length > 0 && (
                      <div className="space-y-1">
                        <p className="font-semibold text-emerald-900 dark:text-emerald-200">
                          + Added ({diffResult.added_claims.length})
                        </p>
                        <ul className="space-y-1">
                          {diffResult.added_claims.map((c, idx) => (
                            <li
                              key={idx}
                              className="rounded border border-emerald-400 bg-emerald-50 px-2 py-1 text-emerald-950 dark:border-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-100"
                            >
                              + {String(c.claim_text ?? "")}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {diffResult.removed_claims.length > 0 && (
                      <div className="space-y-1">
                        <p className="font-semibold text-red-900 dark:text-red-200">
                          − Retired / Removed ({diffResult.removed_claims.length})
                        </p>
                        <ul className="space-y-1">
                          {diffResult.removed_claims.map((c, idx) => (
                            <li
                              key={idx}
                              className="rounded border border-red-400 bg-red-50 px-2 py-1 text-red-950 dark:border-red-700 dark:bg-red-950/40 dark:text-red-100"
                            >
                              − {String(c.claim_text ?? "")}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {diffResult.changed_claims.length > 0 && (
                      <div className="space-y-1">
                        <p className="font-semibold text-amber-900 dark:text-amber-200">
                          Δ Changed ({diffResult.changed_claims.length})
                        </p>
                        <ul className="space-y-1">
                          {diffResult.changed_claims.map((c, idx) => (
                            <li
                              key={idx}
                              className="rounded border border-amber-400 bg-amber-50 px-2 py-1 text-amber-950 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-100"
                            >
                              Δ {String(c.claim_text ?? JSON.stringify(c))}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
