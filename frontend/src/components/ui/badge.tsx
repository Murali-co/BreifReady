import * as React from "react";
import { cn } from "@/lib/utils";

export type BadgeVariant =
  | "neutral"
  | "indigo"
  | "confirmed"
  | "outlineConfirmed"
  | "unclear"
  | "missing"
  | "conflict";

const BADGE_CLASSES: Record<BadgeVariant, string> = {
  neutral:
    "bg-slate-200/80 text-slate-800 border-slate-300 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-700",
  indigo:
    "bg-indigo-100 text-indigo-900 border-indigo-300 dark:bg-indigo-950/70 dark:text-indigo-200 dark:border-indigo-500/40",
  confirmed:
    "bg-emerald-100 text-emerald-900 border-emerald-300 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-500/40",
  outlineConfirmed:
    "bg-emerald-50/70 text-emerald-900 border-emerald-500/70 dark:bg-emerald-950/20 dark:text-emerald-300 dark:border-emerald-500/50",
  unclear:
    "bg-amber-100 text-amber-900 border-amber-300 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-500/45",
  missing:
    "bg-rose-100 text-rose-900 border-rose-300 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-500/45",
  conflict:
    "bg-rose-100 text-rose-950 border-rose-400 dark:bg-rose-950/75 dark:text-rose-200 dark:border-rose-500/60",
};

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
}

export function Badge({ variant = "neutral", className, ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium tracking-tight transition-colors",
        BADGE_CLASSES[variant],
        className,
      )}
      {...props}
    />
  );
}
