"use client";

import { useRef } from "react";
import {
  AlertTriangle,
  Check,
  FileText,
  GitBranch,
  Lock,
  MessageSquarePlus,
  SearchCheck,
  ShieldCheck,
} from "lucide-react";
import { cn } from "@/lib/utils";

export type WorkspaceTabId = "paste" | "audit" | "divergence" | "reply" | "approve";

interface WorkflowStepperProps {
  activeTab: WorkspaceTabId;
  onSelectTab: (tab: WorkspaceTabId) => void;
  hasWorkspace: boolean;
  claimsCount: number;
  questionsCount: number;
  messageCount: number;
  blockersCount: number;
  hasActiveConflict: boolean;
  hasProposedChange: boolean;
  latestVersionNumber: number | null;
}

interface StepDef {
  id: WorkspaceTabId;
  stepNumber: number;
  label: string;
  disabledReason: string;
  icon: React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
}

const STEPS: readonly StepDef[] = [
  {
    id: "paste",
    stepNumber: 1,
    label: "Paste",
    disabledReason: "",
    icon: FileText,
  },
  {
    id: "audit",
    stepNumber: 2,
    label: "Audit",
    disabledReason: "Analyze a client message first to view audited claims.",
    icon: SearchCheck,
  },
  {
    id: "divergence",
    stepNumber: 3,
    label: "Divergence & Questions",
    disabledReason: "Analyze a client message first to view scope options and questions.",
    icon: GitBranch,
  },
  {
    id: "reply",
    stepNumber: 4,
    label: "Reply / Simulate",
    disabledReason: "Analyze a client message first to reply or simulate answers.",
    icon: MessageSquarePlus,
  },
  {
    id: "approve",
    stepNumber: 5,
    label: "Approve",
    disabledReason: "Analyze a client message first before approving a baseline.",
    icon: ShieldCheck,
  },
];

export function WorkflowStepper({
  activeTab,
  onSelectTab,
  hasWorkspace,
  claimsCount,
  questionsCount,
  messageCount,
  blockersCount,
  hasActiveConflict,
  hasProposedChange,
  latestVersionNumber,
}: WorkflowStepperProps) {
  const tabRefs = useRef<Partial<Record<WorkspaceTabId, HTMLButtonElement | null>>>({});

  function isStepComplete(id: WorkspaceTabId): boolean {
    if (!hasWorkspace) return false;
    if (id === "paste") return true;
    if (id === "audit") return claimsCount > 0 && !hasActiveConflict;
    if (id === "divergence") {
      return questionsCount === 0 || (messageCount > 1 && !hasActiveConflict);
    }
    if (id === "reply") return messageCount > 1 && !hasActiveConflict;
    if (id === "approve") {
      return latestVersionNumber !== null && !hasActiveConflict && !hasProposedChange;
    }
    return false;
  }

  function getTabCountLabel(id: WorkspaceTabId): string | null {
    if (!hasWorkspace) return null;
    if (id === "audit") return `${claimsCount}`;
    if (id === "divergence") return `${questionsCount}`;
    if (id === "reply") return `M${messageCount}`;
    if (id === "approve") {
      if (latestVersionNumber !== null) return `v${latestVersionNumber}`;
      return blockersCount > 0 ? `${blockersCount} open` : "Ready";
    }
    return null;
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLButtonElement>, currentIndex: number) {
    const enabledSteps = STEPS.filter((s) => s.id === "paste" || hasWorkspace);
    const currentEnabledIdx = enabledSteps.findIndex((s) => s.id === STEPS[currentIndex]?.id);
    if (currentEnabledIdx === -1) return;

    let nextStep: StepDef | undefined;
    if (e.key === "ArrowRight") {
      nextStep = enabledSteps[(currentEnabledIdx + 1) % enabledSteps.length];
    } else if (e.key === "ArrowLeft") {
      nextStep =
        enabledSteps[(currentEnabledIdx - 1 + enabledSteps.length) % enabledSteps.length];
    } else if (e.key === "Home") {
      nextStep = enabledSteps[0];
    } else if (e.key === "End") {
      nextStep = enabledSteps[enabledSteps.length - 1];
    } else {
      return;
    }

    if (nextStep) {
      e.preventDefault();
      onSelectTab(nextStep.id);
      tabRefs.current[nextStep.id]?.focus();
    }
  }

  return (
    <div className="space-y-1.5">
      <div
        role="tablist"
        aria-label="BriefReady workflow steps"
        className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-2 shadow-[var(--shadow-card)] overflow-x-auto"
      >
        <div className="flex items-center gap-1.5 min-w-max sm:min-w-0 sm:grid sm:grid-cols-5">
          {STEPS.map((step, index) => {
            const isDisabled = step.id !== "paste" && !hasWorkspace;
            const isActive = activeTab === step.id;
            const isDone = isStepComplete(step.id);
            const showConflictWarning =
              hasWorkspace && hasActiveConflict && (step.id === "reply" || step.id === "audit");
            const countLabel = getTabCountLabel(step.id);
            const Icon = step.icon;

            return (
              <button
                key={step.id}
                ref={(el) => {
                  tabRefs.current[step.id] = el;
                }}
                type="button"
                role="tab"
                id={`tab-${step.id}`}
                aria-selected={isActive}
                aria-controls={`panel-${step.id}`}
                aria-disabled={isDisabled}
                disabled={isDisabled}
                tabIndex={isActive ? 0 : -1}
                title={isDisabled ? step.disabledReason : step.label}
                onClick={() => {
                  if (!isDisabled) onSelectTab(step.id);
                }}
                onKeyDown={(e) => handleKeyDown(e, index)}
                className={cn(
                  "group flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500",
                  isDisabled &&
                    "border-transparent text-[var(--text-muted)] opacity-50 cursor-not-allowed",
                  !isDisabled &&
                    isActive &&
                    "border-indigo-600 bg-indigo-600 text-white shadow-sm dark:border-indigo-500 dark:bg-indigo-600",
                  !isDisabled &&
                    !isActive &&
                    showConflictWarning &&
                    "border-rose-300 bg-rose-50 text-rose-900 hover:bg-rose-100 dark:border-rose-500/45 dark:bg-rose-950/35 dark:text-rose-200",
                  !isDisabled &&
                    !isActive &&
                    !showConflictWarning &&
                    isDone &&
                    "border-emerald-200 bg-emerald-50/80 text-emerald-900 hover:bg-emerald-100/80 dark:border-emerald-500/35 dark:bg-emerald-950/25 dark:text-emerald-200",
                  !isDisabled &&
                    !isActive &&
                    !showConflictWarning &&
                    !isDone &&
                    "border-[var(--border-subtle)] bg-[var(--surface-elevated)]/50 text-[var(--text-primary)] hover:bg-[var(--surface-hover)]",
                )}
              >
                <span className="flex items-center gap-1.5 min-w-0">
                  <span
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold",
                      isActive
                        ? "bg-indigo-900/80 text-white"
                        : showConflictWarning
                          ? "bg-rose-500 text-white"
                          : isDone
                            ? "bg-emerald-600 text-white"
                            : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200",
                    )}
                  >
                    {isDisabled ? (
                      <Lock className="h-3 w-3" aria-hidden="true" />
                    ) : showConflictWarning && !isActive ? (
                      <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                    ) : isDone ? (
                      <Check className="h-3 w-3" aria-hidden="true" />
                    ) : (
                      step.stepNumber
                    )}
                  </span>
                  <Icon className="h-3.5 w-3.5 shrink-0 hidden md:block" aria-hidden={true} />
                  <span className="truncate">{step.label}</span>
                </span>

                {countLabel !== null && (
                  <span
                    className={cn(
                      "shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold",
                      isActive
                        ? "bg-indigo-900/80 text-white"
                        : showConflictWarning
                          ? "bg-rose-200/80 text-rose-950 dark:bg-rose-900/70 dark:text-rose-100"
                          : "bg-slate-200/80 text-slate-700 dark:bg-slate-800 dark:text-slate-200",
                    )}
                  >
                    {countLabel}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {!hasWorkspace && (
        <p className="text-xs text-[var(--text-muted)] px-1">
          Steps 2–5 unlock automatically after you analyze a client message.
        </p>
      )}
    </div>
  );
}
