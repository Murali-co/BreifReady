"use client";

import { useMemo, useState } from "react";
import {
  AlertTriangle,
  Crosshair,
  FlaskConical,
  Layers,
  Send,
  Sparkles,
} from "lucide-react";
import type { ProjectWorkspaceResponse, SimulateResponse } from "@/lib/api";
import { formatDimensionLabel } from "@/lib/labels";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { ToastTone } from "@/components/ui/toast";

interface ReplySimulatePanelProps {
  workspace: ProjectWorkspaceResponse;
  replyDraft: string;
  onReplyDraftChange: (v: string) => void;
  replySender: "client" | "freelancer";
  onReplySenderChange: (v: "client" | "freelancer") => void;
  replyAnswers: Record<string, string>;
  onReplyAnswerChange: (questionId: string, answer: string) => void;
  replySubmitting: boolean;
  onReplySubmit: (e: React.FormEvent<HTMLFormElement>) => Promise<void>;
  simTiers: Record<string, string>;
  onSimTierChange: (decisionKey: string, tier: string) => void;
  simAnswers: Record<string, string>;
  onSimAnswerChange: (questionId: string, answer: string) => void;
  simResult: SimulateResponse | null;
  simError: string | null;
  onRunSimulate: (
    tiers: Record<string, string>,
    answers: Record<string, string>,
  ) => Promise<void>;
  onInspectClaim: (claimId: string) => void;
  onToast: (title: string, tone?: ToastTone) => void;
}

export function ReplySimulatePanel({
  workspace,
  replyDraft,
  onReplyDraftChange,
  replySender,
  onReplySenderChange,
  replyAnswers,
  onReplyAnswerChange,
  replySubmitting,
  onReplySubmit,
  simTiers,
  onSimTierChange,
  simAnswers,
  onSimAnswerChange,
  simResult,
  simError,
  onRunSimulate,
  onInspectClaim,
  onToast,
}: ReplySimulatePanelProps) {
  const [simLoading, setSimLoading] = useState(false);

  const openConflicts = workspace.conflicts.filter((c) => c.status === "open");
  const nextTurnNumber = workspace.messages.length + 1;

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

  const decisionKeys = useMemo(() => {
    const keys = new Set<string>();
    for (const h of workspace.hypotheses) {
      keys.add(h.decision_key);
    }
    return Array.from(keys);
  }, [workspace.hypotheses]);

  async function handleSimulateClick() {
    setSimLoading(true);
    try {
      await onRunSimulate(simTiers, simAnswers);
      onToast("Simulation preview updated (0 LLM calls)", "info");
    } finally {
      setSimLoading(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* 1. Active Contradictions with both quotes & Inspect quote links */}
      {openConflicts.length > 0 && (
        <Card
          aria-labelledby="active-conflict-heading"
          className="border-2 border-rose-500/60 bg-rose-500/5"
        >
          <CardHeader>
            <CardTitle id="active-conflict-heading" className="text-[18px] text-rose-900 dark:text-rose-200">
              <AlertTriangle className="h-4 w-4 text-rose-500 shrink-0" aria-hidden="true" />
              <span>Active Contradictions Blocking Approval ({openConflicts.length})</span>
            </CardTitle>
            <Badge variant="conflict">Unclear • Conflict Flagged</Badge>
          </CardHeader>
          <CardContent>
            <ul className="space-y-4">
              {openConflicts.map((cf) => {
                const evA = evidenceById.get(cf.evidence_a_id);
                const evB = evidenceById.get(cf.evidence_b_id);
                return (
                  <li key={cf.id} className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
                    <div className="rounded-xl border border-rose-400/50 bg-[var(--surface-card)] p-3.5 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] uppercase tracking-wider text-rose-600 dark:text-rose-300 font-semibold">
                          Quote A (Earlier Rule)
                        </span>
                        {evA && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => onInspectClaim(evA.claimId)}
                          >
                            <Crosshair className="h-3 w-3" aria-hidden="true" />
                            <span>Inspect quote</span>
                          </Button>
                        )}
                      </div>
                      <p className="text-[var(--text-primary)]">
                        {evA?.clause ?? "Earlier evidence"}
                      </p>
                    </div>

                    <div className="rounded-xl border border-rose-400/50 bg-[var(--surface-card)] p-3.5 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] uppercase tracking-wider text-rose-600 dark:text-rose-300 font-semibold">
                          Quote B (New Reply)
                        </span>
                        {evB && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => onInspectClaim(evB.claimId)}
                          >
                            <Crosshair className="h-3 w-3" aria-hidden="true" />
                            <span>Inspect quote</span>
                          </Button>
                        )}
                      </div>
                      <p className="text-[var(--text-primary)]">
                        {evB?.clause ?? "Latest reply evidence"}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        </Card>
      )}

      {/* 2. 8-Area Change-Impact Preview */}
      {workspace.proposed_changes.length > 0 && (
        <Card aria-labelledby="impact-preview-heading" className="border-indigo-500/45">
          <CardHeader>
            <CardTitle id="impact-preview-heading" className="text-[18px]">
              <Layers className="h-4 w-4 text-indigo-500" aria-hidden="true" />
              <span>8-Area Impact Preview ({workspace.proposed_changes.length})</span>
            </CardTitle>
            <Badge variant="indigo">
              <Sparkles className="h-3 w-3" aria-hidden="true" />
              Awaiting your approval
            </Badge>
          </CardHeader>

          <CardContent className="space-y-4">
            {workspace.proposed_changes.map((prop) => (
              <div
                key={`${prop.old_claim_id}-${prop.status}`}
                className="space-y-3.5 border-t border-[var(--border-subtle)] pt-3 first:border-t-0 first:pt-0"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="unclear">Status: {prop.status}</Badge>
                    {prop.source === "live" ? (
                      <Badge variant="confirmed">Gemini Live</Badge>
                    ) : (
                      <Badge variant="unclear">Template Fallback</Badge>
                    )}
                  </div>
                  <span className="text-xs text-[var(--text-muted)]">
                    Approve baseline in Step 5 to retire only the replaced rule
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
                  <div className="rounded-lg border border-rose-400/40 bg-rose-500/8 p-3">
                    <span className="text-xs font-semibold text-rose-700 dark:text-rose-300 block mb-1">
                      Retires on approval
                    </span>
                    <p>{prop.old_rule_text}</p>
                  </div>
                  <div className="rounded-lg border border-emerald-400/40 bg-emerald-500/8 p-3">
                    <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-300 block mb-1">
                      New rule
                    </span>
                    <p>{prop.new_rule_text}</p>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {prop.impact_preview.map((area) => (
                    <div
                      key={area.area}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/40 p-3 text-sm space-y-1"
                    >
                      <p className="font-semibold text-[var(--text-primary)]">{area.area}</p>
                      <p className="text-xs text-[var(--text-muted)] leading-relaxed">
                        {area.impact}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {/* 3. Follow-up Reply Composer (1 primary button on tab) */}
      <Card aria-labelledby="reply-composer-heading">
        <CardHeader>
          <CardTitle id="reply-composer-heading" className="text-[18px]">
            <Send className="h-4 w-4 text-indigo-500" aria-hidden="true" />
            <span>Post Follow-up Reply (Turn M{nextTurnNumber})</span>
          </CardTitle>
          <Badge variant="neutral">Immutable messages preserved • Baseline never overwritten</Badge>
        </CardHeader>

        <CardContent>
          <form onSubmit={(e) => void onReplySubmit(e)} className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-4 gap-3.5">
              <div className="sm:col-span-3">
                <label
                  htmlFor="reply-message"
                  className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                >
                  Follow-up Message
                </label>
                <textarea
                  id="reply-message"
                  rows={3}
                  maxLength={8000}
                  value={replyDraft}
                  onChange={(e) => onReplyDraftChange(e.target.value)}
                  placeholder="Paste client reply M2, M3, M4… to detect resolutions or contradictions"
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 p-3 text-[15px] text-[var(--text-primary)]"
                />
              </div>
              <div>
                <label
                  htmlFor="reply-sender"
                  className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                >
                  Sender
                </label>
                <select
                  id="reply-sender"
                  value={replySender}
                  onChange={(e) =>
                    onReplySenderChange(e.target.value === "freelancer" ? "freelancer" : "client")
                  }
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-sm text-[var(--text-primary)]"
                >
                  <option value="client">Client</option>
                  <option value="freelancer">Freelancer</option>
                </select>
              </div>
            </div>

            {workspace.questions.length > 0 && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {workspace.questions.map((q) => {
                  const isDateQ =
                    q.ratings?.input_type === "date" || q.ratings?.dimension === "timeline";
                  const curVal = replyAnswers[q.id] ?? "";
                  return (
                    <div key={q.id} className="space-y-1.5">
                      <label
                        htmlFor={`reply-q-${q.id}`}
                        className="block text-xs font-medium text-[var(--text-muted)]"
                      >
                        Answer Q#{q.rank}: {q.text}
                      </label>
                      {isDateQ && (
                        <input
                          id={`reply-date-${q.id}`}
                          type="date"
                          aria-label={`Exact date for Q#${q.rank}`}
                          value={/^\d{4}-\d{2}-\d{2}$/.test(curVal) ? curVal : ""}
                          onChange={(e) => onReplyAnswerChange(q.id, e.target.value)}
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-1.5 text-sm text-[var(--text-primary)]"
                        />
                      )}
                      <select
                        id={`reply-q-${q.id}`}
                        value={curVal}
                        onChange={(e) => onReplyAnswerChange(q.id, e.target.value)}
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-sm text-[var(--text-primary)]"
                      >
                        <option value="">No explicit selection</option>
                        {q.options.map((opt) => (
                          <option key={opt} value={opt}>
                            {opt}
                          </option>
                        ))}
                      </select>
                    </div>
                  );
                })}
              </div>
            )}

            <Button type="submit" variant="primary" disabled={replySubmitting}>
              <Send className="h-4 w-4" aria-hidden="true" />
              <span>{replySubmitting ? "Reconciling Reply…" : "Submit Follow-up Reply"}</span>
            </Button>
          </form>
        </CardContent>
      </Card>

      {/* 4. Answer Simulator (Read-Only Preview, unselected by default) */}
      <Card aria-labelledby="simulator-heading">
        <CardHeader>
          <CardTitle id="simulator-heading" className="text-[18px]">
            <FlaskConical className="h-4 w-4 text-indigo-500" aria-hidden="true" />
            <span>Answer Simulator</span>
          </CardTitle>
          <Badge variant="neutral">Read-Only Preview • 0 LLM calls • No DB writes</Badge>
        </CardHeader>

        <CardContent className="space-y-4">
          {decisionKeys.length === 0 && workspace.questions.length === 0 ? (
            <p className="text-sm text-[var(--text-muted)]">
              No open decisions or questions remain to simulate.
            </p>
          ) : (
            <>
              {decisionKeys.length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {decisionKeys.map((decKey) => (
                    <div key={decKey}>
                      <label
                        htmlFor={`sim-tier-${decKey}`}
                        className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                      >
                        Scenario Tier for{" "}
                        <span className="font-semibold text-[var(--text-primary)]">
                          {formatDimensionLabel(decKey)}
                        </span>
                      </label>
                      <select
                        id={`sim-tier-${decKey}`}
                        value={simTiers[decKey] ?? ""}
                        onChange={(e) => onSimTierChange(decKey, e.target.value)}
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-sm text-[var(--text-primary)]"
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
                        value={simAnswers[q.id] ?? ""}
                        onChange={(e) => onSimAnswerChange(q.id, e.target.value)}
                        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-sm text-[var(--text-primary)]"
                      >
                        <option value="">Unselected (keep open)</option>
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
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void handleSimulateClick()}
                disabled={simLoading}
              >
                <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{simLoading ? "Simulating…" : "Run Simulation (No Save)"}</span>
              </Button>

              {simError && (
                <p role="alert" className="text-xs text-rose-600 dark:text-rose-300">
                  {simError}
                </p>
              )}

              {simResult && (
                <div
                  className="rounded-xl border border-indigo-400/45 bg-indigo-500/8 p-4 space-y-2.5 text-sm"
                  data-testid="simulation-result"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-indigo-900 dark:text-indigo-200">
                      Simulated Preview (Read-Only • Not Saved)
                    </span>
                    <Badge variant="indigo">0 LLM calls</Badge>
                  </div>
                  <p className="text-xs text-[var(--text-muted)]">
                    Highest Complexity: <strong>{simResult.highest_complexity}</strong> • Remaining
                    Open Questions: <strong>{simResult.unresolved_question_ids.length}</strong>
                  </p>
                  {simResult.added_features.length > 0 && (
                    <p className="text-xs">
                      <strong>Projected Features:</strong> {simResult.added_features.join(", ")}
                    </p>
                  )}
                  {simResult.added_permissions.length > 0 && (
                    <p className="text-xs">
                      <strong>Projected Permissions:</strong>{" "}
                      {simResult.added_permissions.join(", ")}
                    </p>
                  )}
                  {simResult.added_dependencies.length > 0 && (
                    <p className="text-xs">
                      <strong>External Dependencies:</strong>{" "}
                      {simResult.added_dependencies.join(", ")}
                    </p>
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
