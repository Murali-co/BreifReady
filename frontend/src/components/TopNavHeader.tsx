"use client";

import { useRef } from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  CheckCircle2,
  Moon,
  Settings2,
  ShieldCheck,
  Sparkles,
  Sun,
  User,
  X,
} from "lucide-react";
import { useTheme } from "@/components/ThemeProvider";
import { BackendStatus } from "@/components/BackendStatus";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface TopNavHeaderProps {
  projectTitle: string;
  latestVersionNumber: number | null;
  hasWorkspace: boolean;
  holdEstimate: boolean;
  blockersCount: number;
  activeConflictsCount: number;
  hasProposedChange: boolean;
  runMode?: string | null;
  isVerifiedLive?: boolean;
  dimensions: readonly string[];
  approverLabel: string;
}

export function TopNavHeader({
  projectTitle,
  latestVersionNumber,
  hasWorkspace,
  holdEstimate,
  blockersCount,
  activeConflictsCount,
  hasProposedChange,
  runMode,
  isVerifiedLive,
  dimensions,
  approverLabel,
}: TopNavHeaderProps) {
  const { theme, toggleTheme } = useTheme();
  const settingsDialogRef = useRef<HTMLDialogElement | null>(null);

  function openSettings() {
    const dlg = settingsDialogRef.current;
    if (dlg && !dlg.open) {
      dlg.showModal();
    }
  }

  return (
    <>
      <header className="sticky top-0 z-40 border-b border-[var(--border-subtle)] bg-[var(--surface-bg)]/85 backdrop-blur-xl transition-colors">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 h-14 flex items-center justify-between gap-3">
          {/* Left: Gradient Brand Logo + Project & Version */}
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex items-center gap-2 shrink-0">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-sm shadow-indigo-500/35">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              </div>
              <span className="font-bold tracking-tight text-base bg-gradient-to-r from-indigo-600 via-violet-600 to-indigo-500 dark:from-indigo-300 dark:via-violet-300 dark:to-white bg-clip-text text-transparent">
                BriefReady
              </span>
            </div>

            <span
              className="hidden sm:inline-block h-4 w-px bg-[var(--border-subtle)]"
              aria-hidden="true"
            />

            <div className="hidden sm:flex items-center gap-2 min-w-0">
              <span className="truncate max-w-[200px] text-xs font-medium text-[var(--text-primary)]">
                {projectTitle}
              </span>
              {latestVersionNumber !== null ? (
                <Badge variant="confirmed">
                  <Sparkles className="h-3 w-3" aria-hidden="true" />
                  v{latestVersionNumber}
                </Badge>
              ) : (
                <Badge variant="neutral">Draft</Badge>
              )}
            </div>
          </div>

          {/* Right: Animated Status Pill + Theme Toggle + Settings/User */}
          <div className="flex items-center gap-2 shrink-0">
            {hasWorkspace && (
              <motion.span
                key={`${holdEstimate}-${blockersCount}-${activeConflictsCount}-${latestVersionNumber ?? "draft"}`}
                initial={{ scale: 0.92, opacity: 0.7 }}
                animate={{ scale: 1, opacity: 1 }}
                transition={{ duration: 0.2 }}
                data-testid="hold-estimate-badge"
              >
                {activeConflictsCount > 0 && !hasProposedChange ? (
                  <Badge variant="conflict" className="py-1 px-3 font-semibold">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>Hold Estimate • {blockersCount} Blockers (Conflict)</span>
                  </Badge>
                ) : holdEstimate || blockersCount > 0 ? (
                  <Badge variant="unclear" className="py-1 px-3 font-semibold">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>Hold Estimate • {blockersCount} Blockers</span>
                  </Badge>
                ) : latestVersionNumber !== null && !hasProposedChange ? (
                  <Badge variant="confirmed" className="py-1 px-3 font-semibold">
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>✓ Baseline v{latestVersionNumber} Approved</span>
                  </Badge>
                ) : (
                  <Badge variant="indigo" className="py-1 px-3 font-semibold">
                    <Sparkles className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>Hold Estimate • Awaiting Approval</span>
                  </Badge>
                )}
              </motion.span>
            )}

            <Button
              variant="outline"
              size="sm"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
              className="h-8 w-8 p-0"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4 text-amber-300" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4 text-indigo-600" aria-hidden="true" />
              )}
            </Button>

            <Button
              variant="outline"
              size="sm"
              onClick={openSettings}
              aria-label="System settings and API health"
              className="h-8 px-2.5 gap-1.5"
            >
              <Settings2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden md:inline text-xs">System</span>
            </Button>
          </div>
        </div>
      </header>

      {/* Native <dialog> Settings, API Health & 13 Dimensions Drawer */}
      <dialog
        ref={settingsDialogRef}
        aria-labelledby="settings-modal-title"
        className="m-auto w-full max-w-xl rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-0 text-[var(--text-primary)] shadow-2xl backdrop-blur-xl"
      >
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-4">
          <div className="flex items-center gap-2">
            <Settings2 className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            <h2 id="settings-modal-title" className="text-base font-semibold">
              Workspace Settings &amp; System Diagnostics
            </h2>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => settingsDialogRef.current?.close()}
            aria-label="Close settings"
            className="h-7 w-7 p-0"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </Button>
        </div>

        <div className="p-5 space-y-5 max-h-[75vh] overflow-y-auto">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 p-3.5">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-full bg-indigo-500/20 text-indigo-400">
                <User className="h-4 w-4" aria-hidden="true" />
              </div>
              <div>
                <p className="text-xs font-semibold">{approverLabel}</p>
                <p className="text-[11px] text-[var(--text-muted)]">
                  Pipeline Mode: {isVerifiedLive ? "Live Verified" : `${runMode ?? "replay"} mode`}
                </p>
              </div>
            </div>
            <Button variant="outline" size="sm" onClick={toggleTheme}>
              {theme === "dark" ? "Light Theme" : "Dark Theme"}
            </Button>
          </div>

          <BackendStatus />

          <div className="space-y-2.5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              13 Canonical Scoping Dimensions ({dimensions.length})
            </h3>
            <ol className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs">
              {dimensions.map((dimension, i) => (
                <li
                  key={dimension}
                  className="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] px-2.5 py-1.5"
                >
                  <span className="font-mono text-[11px] text-indigo-400">
                    {String(i + 1).padStart(2, "0")}
                  </span>
                  <code className="text-xs truncate">{dimension}</code>
                </li>
              ))}
            </ol>
          </div>
        </div>
      </dialog>
    </>
  );
}
