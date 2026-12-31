"use client";

import { motion } from "framer-motion";
import {
  AlertTriangle,
  Check,
  FileText,
  GitBranch,
  MessageSquarePlus,
  SearchCheck,
  ShieldCheck,
} from "lucide-react";
import { cn } from "@/lib/utils";

interface WorkflowStepperProps {
  hasWorkspace: boolean;
  messageCount: number;
  hasQuestionsOrDivergence: boolean;
  hasActiveConflict: boolean;
  hasProposedChange: boolean;
  latestVersionNumber: number | null;
}

interface StepDef {
  id: string;
  stepNumber: number;
  label: string;
  targetId: string;
  icon: React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
}

const STEPS: readonly StepDef[] = [
  {
    id: "paste",
    stepNumber: 1,
    label: "Paste",
    targetId: "composer-heading",
    icon: FileText,
  },
  {
    id: "audit",
    stepNumber: 2,
    label: "Audit",
    targetId: "review-claims-heading",
    icon: SearchCheck,
  },
  {
    id: "divergence",
    stepNumber: 3,
    label: "Divergence & Questions",
    targetId: "divergence-heading",
    icon: GitBranch,
  },
  {
    id: "reply",
    stepNumber: 4,
    label: "Reply / Simulate",
    targetId: "reply-composer-heading",
    icon: MessageSquarePlus,
  },
  {
    id: "approve",
    stepNumber: 5,
    label: "Approve",
    targetId: "readiness-heading",
    icon: ShieldCheck,
  },
];

export function WorkflowStepper({
  hasWorkspace,
  messageCount,
  hasQuestionsOrDivergence,
  hasActiveConflict,
  hasProposedChange,
  latestVersionNumber,
}: WorkflowStepperProps) {
  function scrollToSection(targetId: string) {
    const el = document.getElementById(targetId);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function getStepStatus(id: string): "done" | "active" | "conflict" | "upcoming" {
    if (!hasWorkspace) {
      return id === "paste" ? "active" : "upcoming";
    }
    if (id === "paste") return "done";
    if (id === "audit") {
      return hasActiveConflict ? "conflict" : "done";
    }
    if (id === "divergence") {
      return hasQuestionsOrDivergence ? "done" : "upcoming";
    }
    if (id === "reply") {
      if (hasActiveConflict && !hasProposedChange) return "conflict";
      if (messageCount > 1 || hasProposedChange) return "done";
      return "active";
    }
    if (id === "approve") {
      if (latestVersionNumber !== null && !hasActiveConflict && !hasProposedChange) {
        return "done";
      }
      if (hasActiveConflict && !hasProposedChange) {
        return "conflict";
      }
      return "active";
    }
    return "upcoming";
  }

  return (
    <nav
      aria-label="BriefReady workflow steps"
      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)]/90 px-3 py-2.5 shadow-[var(--shadow-card)] backdrop-blur-md"
    >
      <ol className="flex flex-wrap items-center justify-between gap-2">
        {STEPS.map((step, index) => {
          const status = getStepStatus(step.id);
          const Icon = step.icon;
          return (
            <li key={step.id} className="flex items-center gap-2 min-w-0">
              <button
                type="button"
                onClick={() => scrollToSection(step.targetId)}
                disabled={!hasWorkspace && step.id !== "paste"}
                className={cn(
                  "flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-all duration-150 cursor-pointer disabled:cursor-default disabled:opacity-65",
                  status === "done" &&
                    "bg-emerald-500/12 text-emerald-800 border border-emerald-500/35 dark:text-emerald-300",
                  status === "active" &&
                    "bg-gradient-to-r from-indigo-500/20 to-violet-500/20 text-indigo-900 border border-indigo-500/50 shadow-sm shadow-indigo-500/15 dark:text-indigo-200",
                  status === "conflict" &&
                    "bg-rose-500/15 text-rose-900 border border-rose-500/50 dark:text-rose-200",
                  status === "upcoming" &&
                    "border border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)]",
                )}
              >
                <span
                  className={cn(
                    "flex h-5 w-5 items-center justify-center rounded-full text-[11px] font-bold shrink-0",
                    status === "done" && "bg-emerald-600 text-white",
                    status === "active" &&
                      "bg-gradient-to-br from-indigo-500 to-violet-500 text-white",
                    status === "conflict" && "bg-rose-600 text-white",
                    status === "upcoming" && "bg-[var(--surface-elevated)] text-[var(--text-muted)]",
                  )}
                >
                  {status === "done" ? (
                    <Check className="h-3 w-3" aria-hidden="true" />
                  ) : status === "conflict" ? (
                    <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  ) : (
                    step.stepNumber
                  )}
                </span>
                <Icon className="h-3.5 w-3.5 hidden sm:inline shrink-0" aria-hidden={true} />
                <span className="truncate">{step.label}</span>
              </button>

              {index < STEPS.length - 1 && (
                <motion.span
                  aria-hidden="true"
                  className="hidden lg:inline-block h-px w-4 bg-[var(--border-subtle)]"
                />
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
