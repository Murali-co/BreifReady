"use client";

import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, CheckCircle2, Info, X } from "lucide-react";
import { cn } from "@/lib/utils";

export type ToastTone = "success" | "warning" | "error" | "info";

export interface ToastItem {
  id: string;
  title: string;
  tone: ToastTone;
}

interface ToastViewportProps {
  toasts: readonly ToastItem[];
  onDismiss: (id: string) => void;
}

const TONE_STYLE: Record<ToastTone, string> = {
  success:
    "border-emerald-500/40 bg-emerald-950/90 text-emerald-100 shadow-emerald-950/40",
  warning:
    "border-amber-500/45 bg-amber-950/90 text-amber-100 shadow-amber-950/40",
  error:
    "border-rose-500/50 bg-rose-950/90 text-rose-100 shadow-rose-950/40",
  info:
    "border-indigo-500/45 bg-slate-900/95 text-slate-100 shadow-indigo-950/40",
};

function ToastIcon({ tone }: { tone: ToastTone }) {
  if (tone === "success") {
    return <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />;
  }
  if (tone === "warning" || tone === "error") {
    return (
      <AlertTriangle
        className={cn("h-4 w-4 shrink-0", tone === "error" ? "text-rose-400" : "text-amber-400")}
        aria-hidden="true"
      />
    );
  }
  return <Info className="h-4 w-4 text-indigo-400 shrink-0" aria-hidden="true" />;
}

export function ToastViewport({ toasts, onDismiss }: ToastViewportProps) {
  return (
    <div
      className="pointer-events-none fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm w-full px-4 sm:px-0"
      aria-label="Workspace notifications"
    >
      <AnimatePresence initial={false}>
        {toasts.map((t) => (
          <motion.div
            key={t.id}
            initial={{ opacity: 0, y: 12, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.96 }}
            transition={{ duration: 0.18 }}
            className={cn(
              "pointer-events-auto flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs font-medium shadow-xl backdrop-blur-md",
              TONE_STYLE[t.tone],
            )}
          >
            <div className="flex items-center gap-2 min-w-0">
              <ToastIcon tone={t.tone} />
              <span className="truncate">{t.title}</span>
            </div>
            <button
              type="button"
              onClick={() => onDismiss(t.id)}
              aria-label="Dismiss notification"
              className="rounded p-0.5 text-current/70 hover:text-current hover:bg-white/10 transition-colors"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}
