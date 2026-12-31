"use client";

import { useState } from "react";
import type {
  ClaimPatchRequest,
  ClaimWithEvidence,
  ProjectWorkspaceResponse,
  SimulateResponse,
  VersionDiffResponse,
} from "@/lib/api";
import { Phase10Panels } from "@/components/Phase10Panels";

interface ReviewWorkspacePaneProps {
  workspace: ProjectWorkspaceResponse;
  activeClaimId: string | null;
  onSelectClaim: (claimId: string) => void;
  onEditClaim: (claimId: string, payload: ClaimPatchRequest) => Promise<void>;
  onSimulate: (
    decisionTiers: Record<string, string>,
    questionAnswers: Record<string, string>,
  ) => Promise<SimulateResponse>;
  onDiffVersions: (v1: number, v2: number) => Promise<VersionDiffResponse>;
  onAnnounce?: (msg: string) => void;
}

interface ClaimGroup {
  key: string;
  title: string;
  icon: string;
  badgeClass: string;
  items: ClaimWithEvidence[];
}

function buildClaimGroups(claims: readonly ClaimWithEvidence[]): ClaimGroup[] {
  const verified = claims.filter((c) => c.status === "verified");
  return [
    {
      key: "confirmed",
      title: "Confirmed",
      icon: "✓",
      badgeClass:
        "bg-emerald-100 text-emerald-900 border-emerald-300 dark:bg-emerald-900/50 dark:text-emerald-100 dark:border-emerald-700",
      items: verified.filter((c) => c.classification === "Confirmed" && !c.subtype),
    },
    {
      key: "exclusion",
      title: "Confirmed • Exclusion",
      icon: "⊘",
      badgeClass:
        "bg-sky-100 text-sky-900 border-sky-300 dark:bg-sky-900/50 dark:text-sky-100 dark:border-sky-700",
      items: verified.filter((c) => c.subtype === "Confirmed • Exclusion"),
    },
    {
      key: "client_duty",
      title: "Confirmed • Client Duty",
      icon: "👤",
      badgeClass:
        "bg-sky-100 text-sky-900 border-sky-300 dark:bg-sky-900/50 dark:text-sky-100 dark:border-sky-700",
      items: verified.filter((c) => c.subtype === "Confirmed • Client Duty"),
    },
    {
      key: "conflict",
      title: "Unclear • Conflict Flagged",
      icon: "⚠",
      badgeClass:
        "bg-red-100 text-red-900 border-red-300 dark:bg-red-900/50 dark:text-red-100 dark:border-red-700",
      items: verified.filter((c) => c.subtype === "Unclear • Conflict Flagged"),
    },
    {
      key: "unclear",
      title: "Unclear",
      icon: "?",
      badgeClass:
        "bg-amber-100 text-amber-900 border-amber-300 dark:bg-amber-900/50 dark:text-amber-100 dark:border-amber-700",
      items: verified.filter(
        (c) => c.classification === "Unclear" && c.subtype !== "Unclear • Conflict Flagged",
      ),
    },
    {
      key: "missing",
      title: "Missing",
      icon: "○",
      badgeClass:
        "bg-slate-200 text-slate-900 border-slate-300 dark:bg-slate-700 dark:text-slate-100 dark:border-slate-600",
      items: verified.filter((c) => c.classification === "Missing"),
    },
  ];
}

interface ScenarioJson {
  tier?: string;
  summary?: string;
  core_features?: string[];
  permissions?: string[];
  complexity?: string;
  risk?: string;
}

export function ReviewWorkspacePane({
  workspace,
  activeClaimId,
  onSelectClaim,
  onEditClaim,
  onSimulate,
  onDiffVersions,
  onAnnounce,
}: ReviewWorkspacePaneProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [editQuote, setEditQuote] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  const groups = buildClaimGroups(workspace.claims);

  // Group hypotheses by decision_key (kept strictly separate from brief/checklist)
  const hypothesesByDecision = new Map<string, Record<string, ScenarioJson>>();
  for (const h of workspace.hypotheses) {
    const map = hypothesesByDecision.get(h.decision_key) ?? {};
    const sc = h.scenario as ScenarioJson;
    if (sc.tier) {
      map[sc.tier] = sc;
    }
    hypothesesByDecision.set(h.decision_key, map);
  }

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
    <div className="space-y-6">
      {/* Grouped Claims */}
      <section
        aria-labelledby="review-claims-heading"
        className="rounded-lg border p-4 space-y-4"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <h2 id="review-claims-heading" className="text-lg font-semibold">
          Audited Claims ({workspace.claims.length})
        </h2>

        <div className="space-y-4">
          {groups.map(
            (group) =>
              group.items.length > 0 && (
                <div key={group.key} className="space-y-2">
                  <h3 className="text-sm font-semibold flex items-center gap-2">
                    <span className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs ${group.badgeClass}`}>
                      <span aria-hidden="true">{group.icon}</span>
                      <span>{group.title}</span>
                    </span>
                    <span className="text-xs" style={{ color: "var(--text-muted)" }}>
                      ({group.items.length})
                    </span>
                  </h3>

                  <ul className="space-y-2">
                    {group.items.map((claim) => {
                      const isActive = activeClaimId === claim.id;
                      const isEditing = editingId === claim.id;
                      const hasEvidence = claim.evidences.length > 0;

                      return (
                        <li
                          key={claim.id}
                          className={`rounded border p-3 space-y-2 ${
                            isActive ? "ring-2 ring-sky-600 dark:ring-sky-400" : ""
                          }`}
                          style={{ borderColor: "var(--border-subtle)" }}
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="space-y-1 min-w-0 flex-1">
                              <p className="text-sm font-medium break-words">
                                {claim.claim_text}
                              </p>
                              <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                                <code>{claim.dimension}</code>
                                {claim.reason ? ` — ${claim.reason}` : ""}
                              </p>
                            </div>
                            <div className="flex flex-wrap gap-2">
                              {hasEvidence && (
                                <button
                                  type="button"
                                  onClick={() => onSelectClaim(claim.id)}
                                  className="rounded border px-2.5 py-1 text-xs font-medium hover:opacity-85"
                                  style={{ borderColor: "var(--border-subtle)" }}
                                >
                                  Locate evidence
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => startEdit(claim)}
                                className="rounded border px-2.5 py-1 text-xs font-medium hover:opacity-85"
                                style={{ borderColor: "var(--border-subtle)" }}
                              >
                                Edit
                              </button>
                            </div>
                          </div>

                          {isEditing && (
                            <form
                              onSubmit={(e) => {
                                e.preventDefault();
                                void submitEdit(claim);
                              }}
                              className="space-y-2 border-t pt-2"
                              style={{ borderColor: "var(--border-subtle)" }}
                            >
                              <div>
                                <label
                                  htmlFor={`edit-text-${claim.id}`}
                                  className="block text-xs font-medium mb-1"
                                >
                                  Claim wording (re-runs Verification Gate)
                                </label>
                                <input
                                  id={`edit-text-${claim.id}`}
                                  type="text"
                                  value={editText}
                                  onChange={(e) => setEditText(e.target.value)}
                                  required
                                  className="w-full rounded border px-2 py-1 text-sm bg-transparent"
                                  style={{ borderColor: "var(--border-subtle)" }}
                                />
                              </div>
                              <div>
                                <label
                                  htmlFor={`edit-quote-${claim.id}`}
                                  className="block text-xs font-medium mb-1"
                                >
                                  Verbatim quote anchor (optional)
                                </label>
                                <input
                                  id={`edit-quote-${claim.id}`}
                                  type="text"
                                  value={editQuote}
                                  onChange={(e) => setEditQuote(e.target.value)}
                                  className="w-full rounded border px-2 py-1 text-sm bg-transparent"
                                  style={{ borderColor: "var(--border-subtle)" }}
                                />
                              </div>
                              <div className="flex gap-2">
                                <button
                                  type="submit"
                                  disabled={savingEdit}
                                  className="rounded bg-sky-700 px-3 py-1 text-xs font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
                                >
                                  {savingEdit ? "Verifying…" : "Save & Re-verify"}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setEditingId(null)}
                                  className="rounded border px-3 py-1 text-xs"
                                  style={{ borderColor: "var(--border-subtle)" }}
                                >
                                  Cancel
                                </button>
                              </div>
                            </form>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ),
          )}
        </div>
      </section>

      {/* Blocked Suggestions */}
      <section
        aria-labelledby="blocked-suggestions-heading"
        className="rounded-lg border p-4 space-y-2"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <h2 id="blocked-suggestions-heading" className="text-lg font-semibold">
          Blocked Suggestions ({workspace.blocked_suggestions.length})
        </h2>
        {workspace.blocked_suggestions.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            No rejected claims logged in this run.
          </p>
        ) : (
          <ul className="space-y-2">
            {workspace.blocked_suggestions.map((b) => (
              <li
                key={b.id}
                className="rounded border border-red-300 bg-red-50/70 p-3 text-sm dark:border-red-800 dark:bg-red-950/30"
              >
                <p className="font-medium text-red-950 dark:text-red-100">
                  ✕ Blocked: {b.claim_text}
                </p>
                <p className="text-xs text-red-800 dark:text-red-200">{b.reason}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Divergence Table (Hypotheses) */}
      <section
        aria-labelledby="divergence-heading"
        className="rounded-lg border p-4 space-y-3"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="divergence-heading" className="text-lg font-semibold">
            Scope Divergence (Hypotheses Only)
          </h2>
          <span
            className="text-xs rounded border px-2 py-0.5"
            style={{ borderColor: "var(--border-subtle)", color: "var(--text-muted)" }}
          >
            Never copied to brief or baseline
          </span>
        </div>

        {hypothesesByDecision.size === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            No divergence scenarios generated yet.
          </p>
        ) : (
          <div
            tabIndex={0}
            role="region"
            aria-labelledby="divergence-table-caption"
            className="table-wrapper"
          >
            <table className="w-full text-left text-xs border-collapse">
              <caption id="divergence-table-caption" className="sr-only">
                Minimal, Intermediate, and Comprehensive scope interpretations per open decision
              </caption>
              <thead>
                <tr className="border-b" style={{ borderColor: "var(--border-subtle)" }}>
                  <th scope="col" className="p-2 font-semibold">
                    Decision
                  </th>
                  <th scope="col" className="p-2 font-semibold">
                    Minimal (A)
                  </th>
                  <th scope="col" className="p-2 font-semibold">
                    Intermediate (B)
                  </th>
                  <th scope="col" className="p-2 font-semibold">
                    Comprehensive (C)
                  </th>
                </tr>
              </thead>
              <tbody>
                {Array.from(hypothesesByDecision.entries()).map(([decisionKey, tiers]) => (
                  <tr
                    key={decisionKey}
                    className="border-b align-top"
                    style={{ borderColor: "var(--border-subtle)" }}
                  >
                    <th scope="row" className="p-2 font-semibold">
                      <code>{decisionKey}</code>
                    </th>
                    {(["Minimal", "Intermediate", "Comprehensive"] as const).map((tierName) => {
                      const sc = tiers[tierName];
                      return (
                        <td key={tierName} className="p-2 space-y-1">
                          {sc ? (
                            <>
                              <p className="font-medium">{sc.summary}</p>
                              <p style={{ color: "var(--text-muted)" }}>
                                Complexity: <strong>{sc.complexity}</strong>
                              </p>
                              {sc.risk && (
                                <p style={{ color: "var(--text-muted)" }}>{sc.risk}</p>
                              )}
                            </>
                          ) : (
                            <span style={{ color: "var(--text-muted)" }}>—</span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Ranked Questions (Max 5) */}
      <section
        aria-labelledby="questions-heading"
        className="rounded-lg border p-4 space-y-3"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <h2 id="questions-heading" className="text-lg font-semibold">
          Ranked Client Questions ({workspace.questions.length} / 5 max)
        </h2>
        {workspace.questions.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            No open client questions.
          </p>
        ) : (
          <ol className="space-y-3">
            {workspace.questions.map((q) => (
              <li
                key={q.id}
                className="rounded border p-3 space-y-2"
                style={{ borderColor: "var(--border-subtle)" }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold">
                    Rank #{q.rank} • Priority {q.score.toFixed(2)}
                  </span>
                  <span
                    className="text-xs rounded border px-2 py-0.5"
                    style={{ borderColor: "var(--border-subtle)", color: "var(--text-muted)" }}
                  >
                    {q.status}
                  </span>
                </div>
                <p className="text-sm font-medium">{q.text}</p>
                <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                  Options: {q.options.join(" | ")}
                </p>
              </li>
            ))}
          </ol>
        )}
      </section>

      <Phase10Panels
        workspace={workspace}
        onSelectClaim={onSelectClaim}
        onSimulate={onSimulate}
        onDiffVersions={onDiffVersions}
        onAnnounce={onAnnounce}
      />
    </div>
  );
}
