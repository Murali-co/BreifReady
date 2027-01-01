"use client";

import { useMemo, useState } from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  CircleDashed,
  Crosshair,
  GitBranch,
  HelpCircle,
  Layers,
  MessageCircleQuestion,
  Pencil,
  ShieldAlert,
  Sparkles,
  UserCheck,
} from "lucide-react";
import type {
  ClaimPatchRequest,
  ClaimWithEvidence,
  ProjectWorkspaceResponse,
  SimulateResponse,
  VersionDiffResponse,
} from "@/lib/api";
import { Phase10Panels } from "@/components/Phase10Panels";
import { formatDimensionLabel } from "@/lib/labels";
import { Badge, type BadgeVariant } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { ToastTone } from "@/components/ui/toast";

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
  onToast?: (title: string, tone?: ToastTone) => void;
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
      key: "confirmed",
      title: "Confirmed",
      variant: "confirmed",
      items: verified.filter((c) => c.classification === "Confirmed" && !c.subtype),
    },
    {
      key: "exclusion",
      title: "Confirmed • Exclusion",
      variant: "outlineConfirmed",
      items: verified.filter((c) => c.subtype === "Confirmed • Exclusion"),
    },
    {
      key: "client_duty",
      title: "Confirmed • Client Duty",
      variant: "outlineConfirmed",
      items: verified.filter((c) => c.subtype === "Confirmed • Client Duty"),
    },
    {
      key: "conflict",
      title: "Unclear • Conflict Flagged",
      variant: "conflict",
      items: verified.filter((c) => c.subtype === "Unclear • Conflict Flagged"),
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
  onToast,
}: ReviewWorkspacePaneProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [editQuote, setEditQuote] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  const groups = buildClaimGroups(workspace.claims);
  const openConflicts = workspace.conflicts.filter((c) => c.status === "open");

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
    <div className="space-y-5">
      {/* Priority Top Banner 1: Active Contradictions Blocking Approval (M3 / M4) */}
      {openConflicts.length > 0 && (
        <motion.section
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          aria-labelledby="active-conflict-heading"
          className="rounded-xl border-2 border-rose-500/60 bg-rose-500/12 p-4 space-y-3 shadow-lg shadow-rose-950/20"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2
              id="active-conflict-heading"
              className="text-sm font-bold text-rose-950 dark:text-rose-200 flex items-center gap-2"
            >
              <AlertTriangle className="h-4 w-4 text-rose-500 shrink-0" aria-hidden="true" />
              <span>Active Contradictions Blocking Approval ({openConflicts.length})</span>
            </h2>
            <Badge variant="conflict">Unclear • Conflict Flagged</Badge>
          </div>

          <ul className="space-y-3 text-xs text-rose-950 dark:text-rose-100">
            {openConflicts.map((cf) => {
              const evA = evidenceById.get(cf.evidence_a_id);
              const evB = evidenceById.get(cf.evidence_b_id);
              return (
                <li
                  key={cf.id}
                  className="space-y-2.5 border-t border-rose-500/30 pt-2.5 first:border-t-0 first:pt-0"
                >
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    <div className="rounded-xl border border-rose-500/40 bg-[var(--surface-card)] p-3 space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[10px] uppercase tracking-wider text-rose-500 font-semibold">
                          Quote A (Earlier Rule)
                        </span>
                        {evA && (
                          <button
                            type="button"
                            onClick={() => onSelectClaim(evA.claimId)}
                            className="font-mono text-[10px] underline text-rose-500 hover:text-rose-400 cursor-pointer"
                          >
                            Highlight [{evA.start}:{evA.end}]
                          </button>
                        )}
                      </div>
                      <p className="italic">&ldquo;{evA?.clause ?? cf.evidence_a_id}&rdquo;</p>
                    </div>

                    <div className="rounded-xl border border-rose-500/40 bg-[var(--surface-card)] p-3 space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[10px] uppercase tracking-wider text-rose-500 font-semibold">
                          Quote B (New Rule)
                        </span>
                        {evB && (
                          <button
                            type="button"
                            onClick={() => onSelectClaim(evB.claimId)}
                            className="font-mono text-[10px] underline text-rose-500 hover:text-rose-400 cursor-pointer"
                          >
                            Highlight [{evB.start}:{evB.end}]
                          </button>
                        )}
                      </div>
                      <p className="italic">&ldquo;{evB?.clause ?? cf.evidence_b_id}&rdquo;</p>
                    </div>
                  </div>
                  {cf.resolution_note && (
                    <p className="text-[11px] text-rose-900 dark:text-rose-200">
                      {cf.resolution_note}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        </motion.section>
      )}

      {/* Priority Top Banner 2: 8-Area Scope Change Impact Preview (M4) */}
      {workspace.proposed_changes.length > 0 && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.22 }}
        >
          <Card aria-labelledby="impact-preview-heading" className="border-indigo-500/45">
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
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="unclear">Status: {prop.status}</Badge>
                      {prop.source === "live" ? (
                        <Badge variant="confirmed">Gemini Live</Badge>
                      ) : (
                        <Badge variant="unclear">Template Fallback</Badge>
                      )}
                    </div>
                    <span className="text-[11px] text-[var(--text-muted)]">
                      Approve baseline to retire only the replaced rule
                    </span>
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
        </motion.div>
      )}

      {/* 1. Extracted Review / Audited Claims */}
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.22 }}
      >
        <Card aria-labelledby="review-claims-heading">
          <CardHeader>
            <CardTitle id="review-claims-heading">
              <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              <span>Audited Claims ({workspace.claims.length})</span>
            </CardTitle>
            <Badge variant="neutral">Verified Gate Output</Badge>
          </CardHeader>

          <CardContent className="space-y-5">
            {groups.map(
              (group) =>
                group.items.length > 0 && (
                  <div key={group.key} className="space-y-2.5">
                    <h3 className="flex items-center gap-2 text-xs font-semibold">
                      <Badge variant={group.variant}>
                        <GroupIcon groupKey={group.key} />
                        <span>{group.title}</span>
                      </Badge>
                      <span className="font-mono text-[11px] text-[var(--text-muted)]">
                        {group.items.length}
                      </span>
                    </h3>

                    <ul className="space-y-2">
                      {group.items.map((claim) => {
                        const isActive = activeClaimId === claim.id;
                        const isEditing = editingId === claim.id;
                        const firstEv = claim.evidences[0];

                        return (
                          <li
                            key={claim.id}
                            className={`group rounded-xl border p-3.5 space-y-2.5 transition-all duration-150 ${
                              isActive
                                ? "border-indigo-500/70 bg-indigo-500/10 ring-2 ring-indigo-500/40"
                                : "border-[var(--border-subtle)] bg-[var(--surface-elevated)]/40 hover:border-indigo-400/45 hover:bg-[var(--surface-elevated)]/70"
                            }`}
                          >
                            <div className="flex flex-wrap items-start justify-between gap-2.5">
                              <div className="space-y-1 min-w-0 flex-1">
                                <p className="text-sm font-medium break-words text-[var(--text-primary)]">
                                  {claim.claim_text}
                                </p>
                                <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
                                  <span className="rounded bg-[var(--surface-elevated)] px-1.5 py-0.5 text-[11px] font-medium">
                                    {formatDimensionLabel(claim.dimension)}
                                  </span>
                                  {firstEv && (
                                    <span
                                      className="font-mono text-[11px] rounded border border-[var(--border-subtle)] px-1.5 py-0.5 opacity-60 group-hover:opacity-100 group-focus-within:opacity-100 transition-opacity"
                                      title={`UTF-32 offset [${firstEv.start}:${firstEv.end}]`}
                                    >
                                      @{firstEv.start}–{firstEv.end}
                                    </span>
                                  )}
                                  {claim.reason && (
                                    <span className="text-[11px]">{claim.reason}</span>
                                  )}
                                </div>
                              </div>

                              <div className="flex flex-wrap gap-1.5 shrink-0">
                                {firstEv && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => onSelectClaim(claim.id)}
                                  >
                                    <Crosshair className="h-3 w-3" aria-hidden="true" />
                                    <span>Locate evidence</span>
                                  </Button>
                                )}
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => startEdit(claim)}
                                >
                                  <Pencil className="h-3 w-3" aria-hidden="true" />
                                  <span>Edit</span>
                                </Button>
                              </div>
                            </div>

                            {isEditing && (
                              <form
                                onSubmit={(e) => {
                                  e.preventDefault();
                                  void submitEdit(claim);
                                }}
                                className="space-y-2.5 border-t border-[var(--border-subtle)] pt-3"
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
                                    className="w-full rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-sm bg-transparent"
                                  />
                                </div>
                                <div>
                                  <label
                                    htmlFor={`edit-quote-${claim.id}`}
                                    className="block text-xs font-medium mb-1"
                                  >
                                    Verbatim supporting quote
                                  </label>
                                  <input
                                    id={`edit-quote-${claim.id}`}
                                    type="text"
                                    value={editQuote}
                                    onChange={(e) => setEditQuote(e.target.value)}
                                    className="w-full rounded-lg border border-[var(--border-subtle)] px-3 py-1.5 text-sm bg-transparent"
                                  />
                                </div>
                                <div className="flex gap-2">
                                  <Button type="submit" variant="primary" size="sm" disabled={savingEdit}>
                                    {savingEdit ? "Verifying…" : "Save & Re-verify"}
                                  </Button>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => setEditingId(null)}
                                  >
                                    Cancel
                                  </Button>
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
          </CardContent>
        </Card>
      </motion.div>

      {/* 2. Blocked Suggestions */}
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.22, delay: 0.05 }}
      >
        <Card aria-labelledby="blocked-suggestions-heading">
          <CardHeader>
            <CardTitle id="blocked-suggestions-heading">
              <ShieldAlert className="h-4 w-4 text-rose-400" aria-hidden="true" />
              <span>Blocked Suggestions ({workspace.blocked_suggestions.length})</span>
            </CardTitle>
            <Badge variant="missing">Verification Gate Rejections</Badge>
          </CardHeader>
          <CardContent>
            {workspace.blocked_suggestions.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">
                No unsupported or ungrounded suggestions were blocked in this run.
              </p>
            ) : (
              <ul className="space-y-2">
                {workspace.blocked_suggestions.map((b) => (
                  <li
                    key={b.id}
                    className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-sm space-y-1"
                  >
                    <p className="font-medium text-rose-950 dark:text-rose-200 flex items-center gap-1.5">
                      <span aria-hidden="true">✕</span>
                      <span>Blocked: {b.claim_text}</span>
                    </p>
                    <p className="text-xs text-rose-800 dark:text-rose-300">{b.reason}</p>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </motion.div>

      {/* 3. Scope Divergence (Hypothetical Only) */}
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.22, delay: 0.1 }}
      >
        <Card aria-labelledby="divergence-heading">
          <CardHeader>
            <CardTitle id="divergence-heading">
              <GitBranch className="h-4 w-4 text-indigo-400" aria-hidden="true" />
              <span>Scope Divergence (Hypotheses Only)</span>
            </CardTitle>
            <div className="flex flex-wrap items-center gap-2">
              {workspace.template_fallbacks?.includes("divergence") && (
                <Badge variant="unclear">Template Fallback</Badge>
              )}
              <Badge variant="indigo">Hypothetical Only • Never Copied to Baseline</Badge>
            </div>
          </CardHeader>
          <CardContent>
            {hypothesesByDecision.size === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">
                No hypothetical divergence scenarios generated yet.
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
                    <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                      <th scope="col" className="p-2.5 font-semibold">
                        Decision
                      </th>
                      <th scope="col" className="p-2.5 font-semibold">
                        Minimal (A)
                      </th>
                      <th scope="col" className="p-2.5 font-semibold">
                        Intermediate (B)
                      </th>
                      <th scope="col" className="p-2.5 font-semibold">
                        Comprehensive (C)
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {Array.from(hypothesesByDecision.entries()).map(([decisionKey, tiers]) => (
                      <tr
                        key={decisionKey}
                        className="border-b border-[var(--border-subtle)] align-top last:border-b-0"
                      >
                        <th scope="row" className="p-2.5 font-semibold">
                          <span className="rounded bg-[var(--surface-elevated)] px-2 py-0.5 text-xs font-medium text-[var(--text-primary)]">
                            {formatDimensionLabel(decisionKey)}
                          </span>
                        </th>
                        {(["Minimal", "Intermediate", "Comprehensive"] as const).map((tierName) => {
                          const sc = tiers[tierName];
                          return (
                            <td key={tierName} className="p-2.5 space-y-1.5">
                              {sc ? (
                                <div className="rounded-lg border border-dashed border-[var(--border-subtle)] bg-[var(--surface-elevated)]/35 p-2.5 space-y-1">
                                  <p className="font-medium text-[var(--text-primary)]">
                                    {sc.summary}
                                  </p>
                                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-[var(--text-muted)]">
                                    <span>Complexity:</span>
                                    <Badge variant="neutral" className="py-0 px-1.5 text-[10px]">
                                      {sc.complexity}
                                    </Badge>
                                  </div>
                                  {sc.risk && (
                                    <p className="text-[11px] text-[var(--text-muted)]">{sc.risk}</p>
                                  )}
                                </div>
                              ) : (
                                <span className="text-[var(--text-muted)]">—</span>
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
          </CardContent>
        </Card>
      </motion.div>

      {/* 4. Intelligent Questions Panel (≤ 5 ranked questions) */}
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.22, delay: 0.12 }}
      >
        <Card aria-labelledby="questions-heading">
          <CardHeader>
            <CardTitle id="questions-heading">
              <MessageCircleQuestion className="h-4 w-4 text-indigo-400" aria-hidden="true" />
              <span>Ranked Client Questions ({workspace.questions.length} / 5 max)</span>
            </CardTitle>
            <div className="flex flex-wrap items-center gap-2">
              {workspace.template_fallbacks?.includes("question_wording") && (
                <Badge variant="unclear">Template Fallback</Badge>
              )}
              <Badge variant="neutral">Prioritized by Impact</Badge>
            </div>
          </CardHeader>

          <CardContent>
            {workspace.questions.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">
                All top client clarification questions have been answered or resolved.
              </p>
            ) : (
              <ol className="space-y-3">
                {workspace.questions.map((q) => {
                  const isTopImpact = q.rank === 1;
                  return (
                    <li
                      key={q.id}
                      className={`rounded-xl border p-3.5 space-y-2.5 transition-colors ${
                        isTopImpact
                          ? "border-indigo-500/45 bg-indigo-500/8"
                          : "border-[var(--border-subtle)] bg-[var(--surface-elevated)]/35"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-xs font-bold text-indigo-500 dark:text-indigo-300">
                            #{q.rank}
                          </span>
                          <span className="text-xs text-[var(--text-muted)]">
                            Score {q.score.toFixed(2)}
                          </span>
                          {isTopImpact && (
                            <Badge variant="indigo">
                              <Sparkles className="h-3 w-3" aria-hidden="true" />
                              Highest Scope Impact
                            </Badge>
                          )}
                        </div>
                        <Badge variant={q.status === "open" ? "unclear" : "confirmed"}>
                          {q.status}
                        </Badge>
                      </div>

                      <p className="text-sm font-medium text-[var(--text-primary)]">{q.text}</p>

                      <div className="flex flex-wrap gap-1.5">
                        {q.options.map((opt) => (
                          <span
                            key={opt}
                            className="inline-flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-card)] px-2.5 py-1 text-xs text-[var(--text-muted)]"
                          >
                            {opt}
                          </span>
                        ))}
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </CardContent>
        </Card>
      </motion.div>

      {/* 5 & 6. Readiness, Checklist, To Be Confirmed, Simulator, Version Timeline & Diff */}
      <Phase10Panels
        workspace={workspace}
        onSelectClaim={onSelectClaim}
        onSimulate={onSimulate}
        onDiffVersions={onDiffVersions}
        onAnnounce={onAnnounce}
        onToast={onToast}
      />
    </div>
  );
}
