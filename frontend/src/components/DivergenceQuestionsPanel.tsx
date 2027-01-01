"use client";

import { useState } from "react";
import { Check, Copy, GitBranch, MessageCircleQuestion, Sparkles } from "lucide-react";
import type { ProjectWorkspaceResponse } from "@/lib/api";
import { formatDimensionLabel } from "@/lib/labels";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

interface ScenarioJson {
  tier?: string;
  summary?: string;
  core_features?: string[];
  permissions?: string[];
  complexity?: string;
  risk?: string;
}

interface DivergenceQuestionsPanelProps {
  workspace: ProjectWorkspaceResponse;
  selectedAnswers: Record<string, string>;
  onSelectAnswer: (questionId: string, option: string) => void;
  onCopyQuestions: () => Promise<void>;
  questionsCopied: boolean;
}

export function DivergenceQuestionsPanel({
  workspace,
  selectedAnswers,
  onSelectAnswer,
  onCopyQuestions,
  questionsCopied,
}: DivergenceQuestionsPanelProps) {
  const hypothesesByDecision = new Map<string, Record<string, ScenarioJson>>();
  for (const h of workspace.hypotheses) {
    const map = hypothesesByDecision.get(h.decision_key) ?? {};
    const sc = h.scenario as ScenarioJson;
    if (sc.tier) {
      map[sc.tier] = sc;
    }
    hypothesesByDecision.set(h.decision_key, map);
  }

  const decisionKeys = Array.from(hypothesesByDecision.keys());
  const [selectedDecision, setSelectedDecision] = useState<string>("");
  const activeDecisionKey =
    selectedDecision && hypothesesByDecision.has(selectedDecision)
      ? selectedDecision
      : (decisionKeys[0] ?? "");
  const activeTiers = activeDecisionKey ? hypothesesByDecision.get(activeDecisionKey) ?? {} : {};

  return (
    <div className="space-y-6">
      {/* Scope Options: 3 equal columns, one topic at a time, short bullet points */}
      <Card aria-labelledby="divergence-heading">
        <CardHeader>
          <CardTitle id="divergence-heading" className="text-[18px]">
            <GitBranch className="h-4 w-4 text-indigo-500" aria-hidden="true" />
            <span>Scope Divergence (Hypotheses Only)</span>
          </CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            {workspace.template_fallbacks?.includes("divergence") && (
              <Badge variant="unclear">Template Fallback</Badge>
            )}
            <Badge variant="indigo">Hypothetical Only • Never Copied to Baseline</Badge>
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          {decisionKeys.length === 0 ? (
            <p className="text-sm text-[var(--text-muted)]">
              No hypothetical scope options were needed for this message.
            </p>
          ) : (
            <>
              {decisionKeys.length > 1 && (
                <div
                  className="flex flex-wrap items-center gap-2"
                  role="group"
                  aria-label="Open scope topics"
                >
                  {decisionKeys.map((key) => {
                    const isSelected = key === activeDecisionKey;
                    return (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setSelectedDecision(key)}
                        className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                          isSelected
                            ? "border-indigo-600 bg-indigo-600 text-white"
                            : "border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 text-[var(--text-primary)] hover:bg-[var(--surface-hover)]"
                        }`}
                      >
                        {formatDimensionLabel(key)}
                      </button>
                    );
                  })}
                </div>
              )}

              <div className="flex items-center justify-between gap-2">
                <p className="text-sm font-semibold text-[var(--text-primary)]">
                  Topic: {formatDimensionLabel(activeDecisionKey)}
                </p>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {(["Minimal", "Intermediate", "Comprehensive"] as const).map((tierName, idx) => {
                  const sc = activeTiers[tierName];
                  const letter = idx === 0 ? "A" : idx === 1 ? "B" : "C";
                  const bullets = [
                    ...(sc?.core_features ?? []).slice(0, 3),
                    ...(sc?.permissions ?? []).slice(0, 2),
                  ];
                  return (
                    <div
                      key={tierName}
                      className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--surface-card)] p-4 space-y-2.5 flex flex-col justify-between"
                    >
                      <div className="space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold uppercase tracking-wide text-indigo-600 dark:text-indigo-300">
                            {tierName} ({letter})
                          </span>
                          {sc?.complexity && (
                            <Badge variant="neutral">{sc.complexity}</Badge>
                          )}
                        </div>
                        {sc ? (
                          <>
                            <p className="text-sm font-medium text-[var(--text-primary)]">
                              {sc.summary}
                            </p>
                            {bullets.length > 0 && (
                              <ul className="list-disc pl-4 space-y-1 text-xs text-[var(--text-muted)]">
                                {bullets.map((b) => (
                                  <li key={b}>{b}</li>
                                ))}
                              </ul>
                            )}
                          </>
                        ) : (
                          <p className="text-xs text-[var(--text-muted)]">
                            Excluded or not applicable for this option.
                          </p>
                        )}
                      </div>
                      {sc?.risk && (
                        <p className="text-xs text-amber-700 dark:text-amber-300 border-t border-[var(--border-subtle)] pt-2">
                          {sc.risk}
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* Ranked Client Questions: numbered cards with short tappable answers + 1 primary button */}
      <Card aria-labelledby="questions-heading">
        <CardHeader>
          <CardTitle id="questions-heading" className="text-[18px]">
            <MessageCircleQuestion className="h-4 w-4 text-indigo-500" aria-hidden="true" />
            <span>Ranked Client Questions ({workspace.questions.length} / 5 max)</span>
          </CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            {workspace.template_fallbacks?.includes("question_wording") && (
              <Badge variant="unclear">Template Fallback</Badge>
            )}
            <Button
              type="button"
              variant="primary"
              size="sm"
              onClick={() => void onCopyQuestions()}
            >
              {questionsCopied ? (
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>Copy Questions</span>
            </Button>
          </div>
        </CardHeader>

        <CardContent>
          {workspace.questions.length === 0 ? (
            <p className="text-sm text-[var(--text-muted)]">
              All top client clarification questions have been answered or resolved.
            </p>
          ) : (
            <ol className="space-y-3">
              {workspace.questions.map((q) => {
                const isTopImpact = q.rank === 1;
                const selectedOpt = selectedAnswers[q.id] ?? "";
                const dimRaw =
                  typeof q.ratings?.dimension === "string" ? q.ratings.dimension : "";
                return (
                  <li
                    key={q.id}
                    className={`rounded-xl border p-4 space-y-3 transition-colors ${
                      isTopImpact
                        ? "border-indigo-400/60 bg-indigo-500/5"
                        : "border-[var(--border-subtle)] bg-[var(--surface-card)]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-300">
                          #{q.rank}
                        </span>
                        {isTopImpact && (
                          <Badge variant="indigo">
                            <Sparkles className="h-3 w-3" aria-hidden="true" />
                            Highest Scope Impact
                          </Badge>
                        )}
                        {dimRaw && (
                          <span className="text-xs text-[var(--text-muted)]">
                            {formatDimensionLabel(dimRaw)}
                          </span>
                        )}
                      </div>
                      <span className="text-xs font-mono text-[var(--text-muted)]">
                        Score {q.score}
                      </span>
                    </div>

                    <p className="text-[15px] font-medium text-[var(--text-primary)]">{q.text}</p>

                    {(q.ratings?.input_type === "date" || q.ratings?.dimension === "timeline") && (
                      <div className="flex flex-wrap items-center gap-2">
                        <label
                          htmlFor={`div-date-${q.id}`}
                          className="text-xs font-medium text-[var(--text-muted)]"
                        >
                          Exact target date:
                        </label>
                        <input
                          id={`div-date-${q.id}`}
                          type="date"
                          aria-label={`Exact date for Q#${q.rank}`}
                          value={/^\d{4}-\d{2}-\d{2}$/.test(selectedOpt) ? selectedOpt : ""}
                          onChange={(e) => onSelectAnswer(q.id, e.target.value)}
                          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 px-2.5 py-1 text-xs text-[var(--text-primary)]"
                        />
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2" role="group" aria-label={`Answers for Q#${q.rank}`}>
                      {q.options.map((opt) => {
                        const isPicked = selectedOpt === opt;
                        return (
                          <button
                            key={opt}
                            type="button"
                            onClick={() => onSelectAnswer(q.id, isPicked ? "" : opt)}
                            className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                              isPicked
                                ? "border-indigo-600 bg-indigo-600 text-white"
                                : "border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 text-[var(--text-primary)] hover:bg-[var(--surface-hover)]"
                            }`}
                          >
                            {opt}
                          </button>
                        );
                      })}
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
