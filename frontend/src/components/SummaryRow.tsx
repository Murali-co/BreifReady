"use client";

import { cn } from "@/lib/utils";

export interface SummaryStatItem {
  label: string;
  value: string | number;
  tone?: "neutral" | "confirmed" | "blue" | "unclear" | "conflict";
}

const TONE_CLASSES: Record<NonNullable<SummaryStatItem["tone"]>, string> = {
  neutral: "text-[var(--text-primary)]",
  confirmed: "text-emerald-700 dark:text-emerald-300",
  blue: "text-sky-700 dark:text-sky-300",
  unclear: "text-amber-700 dark:text-amber-300",
  conflict: "text-rose-700 dark:text-rose-300",
};

export function SummaryRow({ items }: { items: readonly SummaryStatItem[] }) {
  return (
    <div
      className="grid grid-cols-2 sm:grid-cols-4 gap-3"
      role="region"
      aria-label="Tab summary metrics"
    >
      {items.map((item) => (
        <div
          key={item.label}
          className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] px-4 py-3 shadow-[var(--shadow-card)]"
        >
          <p className="text-xs font-medium text-[var(--text-muted)]">{item.label}</p>
          <p
            className={cn(
              "mt-0.5 text-lg font-bold tracking-tight",
              TONE_CLASSES[item.tone ?? "neutral"],
            )}
          >
            {item.value}
          </p>
        </div>
      ))}
    </div>
  );
}
