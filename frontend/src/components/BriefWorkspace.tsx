"use client";

import { useCallback, useRef, useState, useSyncExternalStore } from "react";
import { MotionConfig } from "framer-motion";
import {
  AlertTriangle,
  Eraser,
  FileText,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiClientError,
  approveBaseline,
  analyzeProject,
  createProject,
  diffVersions,
  getProject,
  getQuestionsText,
  patchClaim,
  replyToProject,
  retryProject,
  simulateAnswers,
  type ClaimPatchRequest,
  type ProjectWorkspaceResponse,
  type SimulateResponse,
  type VersionDiffResponse,
} from "@/lib/api";
import { computeVerificationCoverage } from "@/lib/coverage";
import { redactSensitiveText } from "@/lib/redact";
import { ApproveTabPanel } from "@/components/ApproveTabPanel";
import { AuditClaimsPanel } from "@/components/AuditClaimsPanel";
import { DivergenceQuestionsPanel } from "@/components/DivergenceQuestionsPanel";
import { MessageHighlightsPane } from "@/components/MessageHighlightsPane";
import { ReplySimulatePanel } from "@/components/ReplySimulatePanel";
import { SummaryRow } from "@/components/SummaryRow";
import { TopNavHeader } from "@/components/TopNavHeader";
import { WorkflowStepper, type WorkspaceTabId } from "@/components/WorkflowStepper";
import { WorkspaceSkeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ToastViewport, type ToastItem, type ToastTone } from "@/components/ui/toast";

const CONSENT_STORAGE_KEY = "briefready-consent-accepted";
const CONSENT_EVENT = "briefready-consent-change";

function subscribeConsent(onStoreChange: () => void): () => void {
  window.addEventListener("storage", onStoreChange);
  window.addEventListener(CONSENT_EVENT, onStoreChange);
  return () => {
    window.removeEventListener("storage", onStoreChange);
    window.removeEventListener(CONSENT_EVENT, onStoreChange);
  };
}

function getConsentSnapshot(): "accepted" | "pending" {
  try {
    return window.localStorage.getItem(CONSENT_STORAGE_KEY) === "true"
      ? "accepted"
      : "pending";
  } catch {
    return "pending";
  }
}

function getConsentServerSnapshot(): "loading" {
  return "loading";
}

function formatBriefText(workspace: ProjectWorkspaceResponse): string {
  const { brief_summary: summary, project } = workspace;
  const lines: string[] = [`# ${project.title} — Evidence-Audited Brief`, ""];
  const pushSection = (title: string, items: readonly { claim_text: string }[]) => {
    if (items.length === 0) return;
    lines.push(`## ${title}`);
    for (const item of items) {
      lines.push(`- ${item.claim_text}`);
    }
    lines.push("");
  };
  pushSection("Confirmed Scope", summary.confirmed);
  pushSection("Confirmed Exclusions", summary.exclusions);
  pushSection("Client Duties", summary.client_duties);
  pushSection("To Be Confirmed", summary.to_be_confirmed);
  return lines.join("\n").trim();
}

function formatChecklistText(workspace: ProjectWorkspaceResponse): string {
  const items = [
    ...workspace.brief_summary.confirmed,
    ...workspace.brief_summary.exclusions,
  ];
  if (items.length === 0) {
    return "No verified deliverables yet.";
  }
  return items.map((c) => `- [ ] [${c.dimension}] ${c.claim_text}`).join("\n");
}

interface BriefWorkspaceProps {
  dimensions: readonly string[];
}

export function BriefWorkspace({ dimensions }: BriefWorkspaceProps) {
  const consentState = useSyncExternalStore(
    subscribeConsent,
    getConsentSnapshot,
    getConsentServerSnapshot,
  );
  const consentHydrated = consentState !== "loading";
  const consentAccepted = consentState === "accepted";

  const [activeTab, setActiveTab] = useState<WorkspaceTabId>("paste");
  const [projectTitle, setProjectTitle] = useState("");
  const [messageDraft, setMessageDraft] = useState("");
  const [redactNames, setRedactNames] = useState("");
  const [redactionNotice, setRedactionNotice] = useState<string | null>(null);

  const [projectId, setProjectId] = useState<string | null>(null);
  const [projectToken, setProjectToken] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<ProjectWorkspaceResponse | null>(null);
  const [activeClaimId, setActiveClaimId] = useState<string | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [replyDraft, setReplyDraft] = useState("");
  const [replySender, setReplySender] = useState<"client" | "freelancer">("client");
  const [replyAnswers, setReplyAnswers] = useState<Record<string, string>>({});
  const [replySubmitting, setReplySubmitting] = useState(false);

  // Lifted tab state so switching tabs never loses selections or preview results
  const [simTiers, setSimTiers] = useState<Record<string, string>>({});
  const [simAnswers, setSimAnswers] = useState<Record<string, string>>({});
  const [simResult, setSimResult] = useState<SimulateResponse | null>(null);
  const [simError, setSimError] = useState<string | null>(null);

  const [checkedIds, setCheckedIds] = useState<Record<string, boolean>>({});
  const [fromVer, setFromVer] = useState<number | null>(null);
  const [toVer, setToVer] = useState<number | null>(null);
  const [diffResult, setDiffResult] = useState<VersionDiffResponse | null>(null);
  const [diffError, setDiffError] = useState<string | null>(null);

  const [approving, setApproving] = useState(false);
  const [approvedBy, setApprovedBy] = useState("freelancer@example.com");
  const [resolveProposed, setResolveProposed] = useState(true);
  const [reviewedFlagged, setReviewedFlagged] = useState(false);
  const [confirmedLatestReply, setConfirmedLatestReply] = useState(false);
  const [failedStepInfo, setFailedStepInfo] = useState<{
    failedStage: string;
    completedStages: string[];
  } | null>(null);
  const [questionsCopied, setQuestionsCopied] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const approveDialogRef = useRef<HTMLDialogElement | null>(null);
  const analyzeRequestIdRef = useRef(0);
  const replyRequestIdRef = useRef(0);
  const inFlightRef = useRef(false);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback(
    (title: string, tone: ToastTone = "info") => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((prev) => [...prev.slice(-3), { id, title, tone }]);
      window.setTimeout(() => {
        dismissToast(id);
      }, 3600);
    },
    [dismissToast],
  );

  const resetWorkspaceState = useCallback(() => {
    analyzeRequestIdRef.current += 1;
    replyRequestIdRef.current += 1;
    setActiveTab("paste");
    setProjectId(null);
    setProjectToken(null);
    setWorkspace(null);
    setActiveClaimId(null);
    setReplyDraft("");
    setReplyAnswers({});
    setSimTiers({});
    setSimAnswers({});
    setSimResult(null);
    setSimError(null);
    setCheckedIds({});
    setFromVer(null);
    setToVer(null);
    setDiffResult(null);
    setDiffError(null);
    setQuestionsCopied(false);
    setFailedStepInfo(null);
    setReviewedFlagged(false);
    setConfirmedLatestReply(false);
    setRedactionNotice(null);
    setErrorMessage(null);
    setStatusMessage(null);
  }, []);

  function handleAcceptConsent() {
    try {
      window.localStorage.setItem(CONSENT_STORAGE_KEY, "true");
    } catch {
      // Ignore storage write errors
    }
    window.dispatchEvent(new Event(CONSENT_EVENT));
    pushToast("Privacy notice accepted", "info");
  }

  function handleRedactClick() {
    const res = redactSensitiveText(messageDraft, redactNames);
    setMessageDraft(res.redactedText);
    const notice = `Redacted locally: ${res.emailsReplaced} email(s), ${res.phonesReplaced} phone(s), ${res.namesReplaced} name(s).`;
    setRedactionNotice(notice);
    setStatusMessage(notice);
    pushToast("PII redacted locally", "info");
  }

  async function handleAnalyzeSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (inFlightRef.current) return;
    if (!messageDraft.trim()) {
      setErrorMessage("Please paste a client message before running analysis.");
      return;
    }

    resetWorkspaceState();
    inFlightRef.current = true;
    const reqId = analyzeRequestIdRef.current;
    const title = projectTitle.trim() || "Untitled project";
    const text = messageDraft;

    setSubmitting(true);
    let pid: string | null = null;
    let tok: string | null = null;
    try {
      const created = await createProject(title);
      if (reqId !== analyzeRequestIdRef.current) return;
      pid = created.id;
      tok = created.access_token;
      setProjectId(pid);
      setProjectToken(tok);
      const nextWorkspace = await analyzeProject(pid, tok, text);
      if (reqId !== analyzeRequestIdRef.current) return;
      setWorkspace(nextWorkspace);
      setFailedStepInfo(null);
      setActiveTab("audit");
      setStatusMessage("Analysis complete.");
      pushToast("Scope audit complete", "success");
    } catch (err) {
      if (reqId !== analyzeRequestIdRef.current) return;
      if (err instanceof ApiClientError && err.details) {
        const failedStage = String(err.details.failed_stage ?? "extraction");
        const completed = Array.isArray(err.details.completed_stages)
          ? err.details.completed_stages.map(String)
          : [];
        setFailedStepInfo({ failedStage, completedStages: completed });
      } else if (pid && tok) {
        setFailedStepInfo({ failedStage: "extraction", completedStages: [] });
      }
      if (pid && tok) {
        try {
          const partialWs = await getProject(pid, tok);
          if (reqId === analyzeRequestIdRef.current) {
            setWorkspace(partialWs);
          }
        } catch {
          // Keep error state even if partial workspace cannot be loaded
        }
      }
      const msg = err instanceof Error ? err.message : "Failed to analyze message.";
      setErrorMessage(msg);
      pushToast(msg, "error");
    } finally {
      inFlightRef.current = false;
      if (reqId === analyzeRequestIdRef.current) {
        setSubmitting(false);
      }
    }
  }

  async function handleRetryFailedStep() {
    if (inFlightRef.current || !projectId || !projectToken) return;
    inFlightRef.current = true;
    setErrorMessage(null);
    setSubmitting(true);
    try {
      const nextWorkspace = await retryProject(projectId, projectToken);
      setWorkspace(nextWorkspace);
      setFailedStepInfo(null);
      setActiveTab("audit");
      setStatusMessage("Resumed and completed analysis.");
      pushToast("Analysis resumed and completed", "success");
    } catch (err) {
      if (err instanceof ApiClientError && err.details) {
        const failedStage = String(err.details.failed_stage ?? "extraction");
        const completed = Array.isArray(err.details.completed_stages)
          ? err.details.completed_stages.map(String)
          : [];
        setFailedStepInfo({ failedStage, completedStages: completed });
      }
      const msg = err instanceof Error ? err.message : "Retry failed.";
      setErrorMessage(msg);
      pushToast(msg, "error");
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
    }
  }

  async function handleEditClaim(claimId: string, payload: ClaimPatchRequest) {
    if (!projectId || !projectToken) return;
    setErrorMessage(null);
    const res = await patchClaim(projectId, claimId, projectToken, payload);
    const msg =
      res.gate_status === "verified"
        ? `Claim re-verified: ${res.claim.classification}`
        : `Edit rejected by Verification Gate: ${res.reason}`;
    setStatusMessage(msg);
    pushToast(msg, res.gate_status === "verified" ? "success" : "warning");
    const updated = await import("@/lib/api").then((m) =>
      m.getProject(projectId, projectToken),
    );
    setWorkspace(updated);
  }

  async function copyText(label: string, value: string) {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
      }
      setStatusMessage(`Copied ${label} to clipboard.`);
      pushToast(`Copied — ${label}`, "success");
    } catch {
      setStatusMessage(`Prepared ${label} (${value.length} chars).`);
      pushToast(`Prepared ${label}`, "info");
    }
  }

  async function handleCopyQuestions() {
    if (!workspace || !projectId || !projectToken) return;
    try {
      const payload = await getQuestionsText(projectId, projectToken);
      await copyText("Questions", payload.text || "No open questions.");
      setQuestionsCopied(true);
      window.setTimeout(() => setQuestionsCopied(false), 2000);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to copy questions.");
    }
  }

  function openApprovalModal() {
    setReviewedFlagged((workspace?.brief_summary.to_be_confirmed.length ?? 0) === 0);
    setConfirmedLatestReply((workspace?.messages.length ?? 0) <= 1);
    const dlg = approveDialogRef.current;
    if (dlg && !dlg.open) {
      dlg.returnValue = "";
      dlg.showModal();
    }
  }

  async function handleReplySubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const pid = projectId;
    const tok = projectToken;
    if (!pid || !tok) return;
    setErrorMessage(null);
    setStatusMessage(null);
    if (!replyDraft.trim()) {
      setErrorMessage("Please enter a follow-up reply message.");
      return;
    }
    const reqId = ++replyRequestIdRef.current;
    setReplySubmitting(true);
    try {
      const qaPayload = Object.entries(replyAnswers)
        .filter(([, ans]) => ans.trim().length > 0)
        .map(([question_id, answer]) => ({ question_id, answer }));
      const nextWorkspace = await replyToProject(pid, tok, {
        raw_text: replyDraft,
        sender: replySender,
        question_answers: qaPayload,
      });
      if (reqId !== replyRequestIdRef.current) return;
      setWorkspace(nextWorkspace);
      setReplyDraft("");
      setReplyAnswers({});
      const latestTurn = nextWorkspace.messages[nextWorkspace.messages.length - 1]?.turn_number;
      const openConflictCount = nextWorkspace.conflicts.filter((c) => c.status === "open").length;
      const statusText = latestTurn
        ? `Follow-up M${latestTurn} reconciled.`
        : "Follow-up reply reconciled.";
      setStatusMessage(statusText);
      if (openConflictCount > 0) {
        pushToast("Conflict detected — approval held pending resolution", "warning");
      } else {
        pushToast(
          latestTurn ? `Turn M${latestTurn} applied` : "Reply applied",
          "success",
        );
      }
    } catch (err) {
      if (reqId !== replyRequestIdRef.current) return;
      const msg = err instanceof Error ? err.message : "Failed to submit reply.";
      setErrorMessage(msg);
      pushToast(msg, "error");
    } finally {
      if (reqId === replyRequestIdRef.current) {
        setReplySubmitting(false);
      }
    }
  }

  async function handleRunSimulate(
    decisionTiers: Record<string, string>,
    questionAnswers: Record<string, string>,
  ) {
    if (!projectId || !projectToken) return;
    setSimError(null);
    try {
      const tiersPayload: Record<string, string> = {};
      for (const [k, v] of Object.entries(decisionTiers)) {
        if (v) tiersPayload[k] = v;
      }
      const answers = Object.entries(questionAnswers)
        .filter(([, answer]) => answer.trim().length > 0)
        .map(([question_id, answer]) => ({ question_id, answer }));
      const res = await simulateAnswers(projectId, projectToken, {
        decision_tiers: tiersPayload,
        answers,
      });
      setSimResult(res);
    } catch (err) {
      setSimError(err instanceof Error ? err.message : "Simulation failed.");
    }
  }

  async function handleRunDiff(v1: number, v2: number) {
    if (!projectId || !projectToken) return;
    setDiffError(null);
    try {
      const res = await diffVersions(projectId, projectToken, v1, v2);
      setDiffResult(res);
    } catch (err) {
      setDiffError(err instanceof Error ? err.message : "Failed to compare versions.");
    }
  }

  async function handleApproveSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!projectId || !projectToken) return;
    setErrorMessage(null);
    setApproving(true);
    try {
      const hasPending =
        (workspace?.proposed_changes.filter((p) => p.status.toLowerCase() === "proposed").length ??
          0) > 0;
      const ver = await approveBaseline(
        projectId,
        projectToken,
        approvedBy.trim() || "freelancer@example.com",
        undefined,
        hasPending && resolveProposed,
        reviewedFlagged,
        confirmedLatestReply,
      );
      const updated = await import("@/lib/api").then((m) =>
        m.getProject(projectId, projectToken),
      );
      setWorkspace(updated);
      approveDialogRef.current?.close("approved");
      setStatusMessage(`Baseline v${ver.number} Approved (Read-only).`);
      pushToast(`Baseline v${ver.number} approved`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Approval failed.";
      setErrorMessage(msg);
      pushToast(msg, "error");
    } finally {
      setApproving(false);
    }
  }

  function handleInspectClaim(claimId: string) {
    setActiveClaimId(claimId);
    setActiveTab("audit");
    setStatusMessage("Switched to Audit and highlighted source evidence.");
  }

  const activeConflictsCount =
    workspace?.conflicts.filter((c) => c.status === "open").length ?? 0;
  const pendingProposedChanges =
    workspace?.proposed_changes.filter((p) => p.status.toLowerCase() === "proposed") ?? [];
  const runIncomplete =
    workspace?.latest_run != null && workspace.latest_run.status !== "completed";
  const canApprove =
    Boolean(workspace) &&
    !runIncomplete &&
    (activeConflictsCount === 0 || pendingProposedChanges.length > 0);
  const latestVersionNumber =
    workspace && workspace.versions.length > 0
      ? Math.max(...workspace.versions.map((v) => v.number))
      : null;
  const nextVersionNumber = (latestVersionNumber ?? 0) + 1;

  const confirmedCount = workspace?.brief_summary.confirmed.length ?? 0;
  const exclusionsDutiesCount =
    (workspace?.brief_summary.exclusions.length ?? 0) +
    (workspace?.brief_summary.client_duties.length ?? 0);
  const unclearCount =
    workspace?.claims.filter(
      (c) =>
        c.status === "verified" &&
        c.classification === "Unclear" &&
        c.subtype !== "Unclear • Conflict Flagged",
    ).length ?? 0;
  const missingCount =
    workspace?.claims.filter((c) => c.status === "verified" && c.classification === "Missing")
      .length ?? 0;
  const coverage = workspace
    ? computeVerificationCoverage(workspace.brief_summary)
    : { verifiedCount: 0, totalCount: 0, percentage: 0 };

  return (
    <MotionConfig reducedMotion="user">
      <TopNavHeader
        projectTitle={workspace?.project.title ?? (projectTitle.trim() || "Untitled project")}
        latestVersionNumber={latestVersionNumber}
        hasWorkspace={Boolean(workspace)}
        holdEstimate={workspace?.hold_estimate ?? false}
        blockersCount={workspace?.blockers_count ?? 0}
        activeConflictsCount={activeConflictsCount}
        hasProposedChange={pendingProposedChanges.length > 0}
        runMode={workspace?.latest_run?.mode}
        isVerifiedLive={Boolean(
          workspace?.is_verified_live && (workspace.template_fallbacks?.length ?? 0) === 0,
        )}
        dimensions={dimensions}
        approverLabel={approvedBy}
      />

      <main
        id="main-content"
        className="flex-1 mx-auto w-full max-w-7xl overflow-x-hidden px-4 sm:px-6 py-6 sm:py-8 space-y-6"
      >
        {/* Page Heading (24px) + Live Verification Status */}
        <section className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1">
            <h1 className="text-[24px] leading-tight font-bold tracking-tight text-[var(--text-primary)]">
              Evidence-Audited Project Scoping
            </h1>
            <p className="text-[15px] text-[var(--text-muted)] max-w-2xl">
              Discover hidden ambiguity, client duties, and scope traps anchored directly to exact
              message offsets before signing a baseline.
            </p>
          </div>
          {workspace && (
            <div className="flex flex-wrap items-center gap-2">
              {workspace.is_verified_live && (workspace.template_fallbacks?.length ?? 0) === 0 ? (
                <Badge variant="confirmed">Live Verified</Badge>
              ) : (workspace.template_fallbacks?.length ?? 0) > 0 ? (
                <Badge variant="unclear">
                  Template Fallback ({workspace.template_fallbacks.join(", ")})
                </Badge>
              ) : (
                <Badge variant="neutral">
                  {`${workspace.latest_run?.mode ?? "replay"} mode (not live verified)`}
                </Badge>
              )}
            </div>
          )}
        </section>

        {/* 5-Step Main Tabs */}
        <WorkflowStepper
          activeTab={activeTab}
          onSelectTab={setActiveTab}
          hasWorkspace={Boolean(workspace)}
          claimsCount={workspace?.claims.length ?? 0}
          questionsCount={workspace?.questions.length ?? 0}
          messageCount={workspace?.messages.length ?? 0}
          blockersCount={workspace?.blockers_count ?? 0}
          hasActiveConflict={activeConflictsCount > 0}
          hasProposedChange={pendingProposedChanges.length > 0}
          latestVersionNumber={latestVersionNumber}
        />

        {/* Always-Visible Error, Partial Progress & Retry */}
        {errorMessage && (
          <div
            role="alert"
            className="rounded-xl border border-rose-500/45 bg-rose-500/10 px-4 py-3 text-sm text-rose-800 dark:text-rose-200 flex flex-wrap items-center justify-between gap-3"
          >
            <div className="flex items-start gap-2.5 min-w-0 flex-1">
              <AlertTriangle className="h-4 w-4 text-rose-500 shrink-0 mt-0.5" aria-hidden="true" />
              <div className="space-y-1">
                <p>{errorMessage}</p>
                {failedStepInfo && (
                  <p className="text-xs opacity-90">
                    Failed at: <strong>{failedStepInfo.failedStage}</strong>
                    {failedStepInfo.completedStages.length > 0
                      ? ` • Saved steps: ${failedStepInfo.completedStages.join(", ")}`
                      : " • Message saved safely"}
                  </p>
                )}
              </div>
            </div>
            {projectId && projectToken && failedStepInfo && (
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={() => void handleRetryFailedStep()}
                disabled={submitting}
              >
                <span>{submitting ? "Retrying…" : "Retry Failed Step"}</span>
              </Button>
            )}
          </div>
        )}
        <p role="status" aria-live="polite" className="sr-only">
          {statusMessage ?? ""}
        </p>

        {/* Loading Skeleton */}
        {(submitting || replySubmitting) && <WorkspaceSkeleton />}

        {/* Active Tab Panel */}
        {!submitting && !replySubmitting && (
          <div
            role="tabpanel"
            id={`panel-${activeTab}`}
            aria-labelledby={`tab-${activeTab}`}
            className="space-y-6"
          >
            {/* TAB 1: PASTE */}
            {activeTab === "paste" && (
              <>
                <SummaryRow
                  items={[
                    { label: "Message Characters", value: `${messageDraft.length} / 8,000` },
                    {
                      label: "Active Project",
                      value: workspace ? workspace.project.title : "Not started",
                    },
                    {
                      label: "Privacy Consent",
                      value: consentAccepted ? "Accepted" : "Required",
                      tone: consentAccepted ? "confirmed" : "unclear",
                    },
                    {
                      label: "Open Blockers",
                      value: workspace ? workspace.blockers_count : 0,
                      tone: (workspace?.blockers_count ?? 0) > 0 ? "unclear" : "neutral",
                    },
                  ]}
                />

                {consentHydrated && !consentAccepted && (
                  <section
                    aria-labelledby="consent-heading"
                    className="rounded-xl border border-amber-400/50 bg-amber-500/10 p-4 sm:p-5 space-y-3"
                  >
                    <div className="flex items-start gap-3">
                      <ShieldAlert
                        className="h-5 w-5 text-amber-500 shrink-0 mt-0.5"
                        aria-hidden="true"
                      />
                      <div className="space-y-1">
                        <h2
                          id="consent-heading"
                          className="text-[18px] font-semibold text-[var(--text-primary)]"
                        >
                          Data Consent &amp; Client Privacy Notice
                        </h2>
                        <p className="text-sm leading-relaxed text-[var(--text-muted)]">
                          Messages submitted here are stored per-project (protected by a secret
                          token) and audited by the configured scoping pipeline. Use the local PII
                          redaction helper below to strip emails, phone numbers, or custom names
                          before submitting.
                        </p>
                      </div>
                    </div>
                    <div>
                      <Button variant="secondary" size="sm" onClick={handleAcceptConsent}>
                        <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Accept &amp; Continue</span>
                      </Button>
                    </div>
                  </section>
                )}

                <Card aria-labelledby="composer-heading">
                  <CardHeader>
                    <CardTitle id="composer-heading" className="text-[18px]">
                      <FileText className="h-4 w-4 text-indigo-500" aria-hidden="true" />
                      <span>Client Message Input</span>
                    </CardTitle>
                    <div className="flex items-center gap-2">
                      {workspace && latestVersionNumber !== null && (
                        <Badge variant="confirmed">
                          <Lock className="h-3 w-3" aria-hidden="true" />
                          <span>Baseline v{latestVersionNumber} Approved (Read-only)</span>
                        </Badge>
                      )}
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          resetWorkspaceState();
                          setProjectTitle("");
                          setMessageDraft("");
                        }}
                      >
                        <span>New Project</span>
                      </Button>
                    </div>
                  </CardHeader>

                  <CardContent>
                    <form onSubmit={(e) => void handleAnalyzeSubmit(e)} className="space-y-4">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                        <div>
                          <label
                            htmlFor="project-title"
                            className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                          >
                            Project Title
                          </label>
                          <input
                            id="project-title"
                            type="text"
                            value={projectTitle}
                            onChange={(e) => setProjectTitle(e.target.value)}
                            placeholder="e.g. Spice Garden website"
                            className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-[15px] text-[var(--text-primary)]"
                          />
                        </div>
                        <div>
                          <label
                            htmlFor="redact-names"
                            className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                          >
                            Names to Redact Locally (comma-separated, optional)
                          </label>
                          <input
                            id="redact-names"
                            type="text"
                            value={redactNames}
                            onChange={(e) => setRedactNames(e.target.value)}
                            placeholder="e.g. Priya Sharma, Acme Corp"
                            className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-[15px] text-[var(--text-primary)]"
                          />
                        </div>
                      </div>

                      <div>
                        <label
                          htmlFor="client-message-input"
                          className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                        >
                          Paste Client Message (max 8,000 characters)
                        </label>
                        <textarea
                          id="client-message-input"
                          rows={5}
                          maxLength={8000}
                          value={messageDraft}
                          onChange={(e) => setMessageDraft(e.target.value)}
                          disabled={!consentAccepted && consentHydrated}
                          placeholder="Paste raw client message…"
                          className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 p-3 text-[15px] text-[var(--text-primary)] disabled:opacity-50"
                        />
                        {redactionNotice && (
                          <p className="text-xs text-indigo-600 dark:text-indigo-300 mt-1.5">
                            {redactionNotice}
                          </p>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-3">
                        <Button
                          type="submit"
                          variant="primary"
                          size="md"
                          disabled={submitting || (!consentAccepted && consentHydrated)}
                        >
                          <Sparkles className="h-4 w-4" aria-hidden="true" />
                          <span>{submitting ? "Auditing Scope…" : "Analyze Client Message"}</span>
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="md"
                          onClick={handleRedactClick}
                          disabled={
                            !messageDraft.trim() || (!consentAccepted && consentHydrated)
                          }
                        >
                          <Eraser className="h-4 w-4" aria-hidden="true" />
                          <span>Redact PII Locally</span>
                        </Button>
                      </div>
                    </form>
                  </CardContent>
                </Card>
              </>
            )}

            {/* TAB 2: AUDIT */}
            {activeTab === "audit" && workspace && (
              <>
                <SummaryRow
                  items={[
                    { label: "Confirmed", value: confirmedCount, tone: "confirmed" },
                    {
                      label: "Exclusions & Duties",
                      value: exclusionsDutiesCount,
                      tone: "blue",
                    },
                    { label: "Unclear", value: unclearCount, tone: "unclear" },
                    {
                      label: "Missing / Blocked",
                      value: `${missingCount} / ${workspace.blocked_suggestions.length}`,
                      tone: activeConflictsCount > 0 ? "conflict" : "neutral",
                    },
                  ]}
                />

                <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
                  <div className="lg:col-span-5">
                    <MessageHighlightsPane
                      key={`msg-${workspace.project.id}`}
                      messages={workspace.messages}
                      claims={workspace.claims}
                      activeClaimId={activeClaimId}
                      onSelectClaim={setActiveClaimId}
                    />
                  </div>
                  <div className="lg:col-span-7">
                    <AuditClaimsPanel
                      key={`audit-${workspace.project.id}`}
                      workspace={workspace}
                      activeClaimId={activeClaimId}
                      onSelectClaim={setActiveClaimId}
                      onEditClaim={handleEditClaim}
                      onAnnounce={(msg) => setStatusMessage(msg)}
                    />
                  </div>
                </div>
              </>
            )}

            {/* TAB 3: DIVERGENCE & QUESTIONS */}
            {activeTab === "divergence" && workspace && (
              <>
                <SummaryRow
                  items={[
                    {
                      label: "Open Topics",
                      value: new Set(workspace.hypotheses.map((h) => h.decision_key)).size,
                    },
                    {
                      label: "Ranked Questions",
                      value: `${workspace.questions.length} / 5`,
                    },
                    {
                      label: "Top Impact Score",
                      value: workspace.questions[0]?.score ?? 0,
                      tone: "blue",
                    },
                    {
                      label: "Selected Answers",
                      value: Object.values(replyAnswers).filter(Boolean).length,
                      tone: "confirmed",
                    },
                  ]}
                />

                <DivergenceQuestionsPanel
                  key={`div-${workspace.project.id}`}
                  workspace={workspace}
                  selectedAnswers={replyAnswers}
                  onSelectAnswer={(qid, opt) =>
                    setReplyAnswers((prev) => ({ ...prev, [qid]: opt }))
                  }
                  onCopyQuestions={handleCopyQuestions}
                  questionsCopied={questionsCopied}
                />
              </>
            )}

            {/* TAB 4: REPLY / SIMULATE */}
            {activeTab === "reply" && workspace && (
              <>
                <SummaryRow
                  items={[
                    { label: "Message Turns", value: `M1..M${workspace.messages.length}` },
                    {
                      label: "Active Conflicts",
                      value: activeConflictsCount,
                      tone: activeConflictsCount > 0 ? "conflict" : "confirmed",
                    },
                    {
                      label: "Proposed Changes",
                      value: pendingProposedChanges.length,
                      tone: pendingProposedChanges.length > 0 ? "blue" : "neutral",
                    },
                    {
                      label: "Open Questions",
                      value: workspace.questions.length,
                    },
                  ]}
                />

                <ReplySimulatePanel
                  key={`reply-${workspace.project.id}`}
                  workspace={workspace}
                  replyDraft={replyDraft}
                  onReplyDraftChange={setReplyDraft}
                  replySender={replySender}
                  onReplySenderChange={setReplySender}
                  replyAnswers={replyAnswers}
                  onReplyAnswerChange={(qid, ans) =>
                    setReplyAnswers((prev) => ({ ...prev, [qid]: ans }))
                  }
                  replySubmitting={replySubmitting}
                  onReplySubmit={handleReplySubmit}
                  simTiers={simTiers}
                  onSimTierChange={(key, tier) =>
                    setSimTiers((prev) => ({ ...prev, [key]: tier }))
                  }
                  simAnswers={simAnswers}
                  onSimAnswerChange={(qid, ans) =>
                    setSimAnswers((prev) => ({ ...prev, [qid]: ans }))
                  }
                  simResult={simResult}
                  simError={simError}
                  onRunSimulate={handleRunSimulate}
                  onInspectClaim={handleInspectClaim}
                  onToast={pushToast}
                />
              </>
            )}

            {/* TAB 5: APPROVE */}
            {activeTab === "approve" && workspace && (
              <>
                <SummaryRow
                  items={[
                    {
                      label: "Verification Coverage",
                      value: `${coverage.percentage}% (${coverage.verifiedCount}/${coverage.totalCount})`,
                      tone: "confirmed",
                    },
                    {
                      label: "Open Blockers",
                      value: workspace.blockers_count,
                      tone: workspace.blockers_count > 0 ? "unclear" : "confirmed",
                    },
                    {
                      label: "Approved Version",
                      value: latestVersionNumber !== null ? `v${latestVersionNumber}` : "None",
                      tone: latestVersionNumber !== null ? "confirmed" : "neutral",
                    },
                    {
                      label: "Pending Proposals",
                      value: pendingProposedChangesLabel(pendingProposedChanges.length),
                      tone: pendingProposedChanges.length > 0 ? "blue" : "neutral",
                    },
                  ]}
                />

                <ApproveTabPanel
                  key={`approve-${workspace.project.id}`}
                  workspace={workspace}
                  checkedIds={checkedIds}
                  onToggleChecked={(id) =>
                    setCheckedIds((prev) => ({ ...prev, [id]: !prev[id] }))
                  }
                  fromVer={fromVer}
                  onFromVerChange={setFromVer}
                  toVer={toVer}
                  onToVerChange={setToVer}
                  diffResult={diffResult}
                  diffError={diffError}
                  onRunDiff={handleRunDiff}
                  onInspectClaim={handleInspectClaim}
                  onCopyBrief={() => copyText("Brief", formatBriefText(workspace))}
                  onCopyChecklist={() => copyText("Checklist", formatChecklistText(workspace))}
                  canApprove={canApprove}
                  nextVersionNumber={nextVersionNumber}
                  onOpenApproveModal={openApprovalModal}
                />
              </>
            )}
          </div>
        )}

        {/* Native <dialog> Baseline Approval Modal */}
        <dialog
          ref={approveDialogRef}
          aria-labelledby="approve-modal-title"
          onClose={() => {
            if (approveDialogRef.current) {
              approveDialogRef.current.returnValue = "";
            }
          }}
          className="m-auto w-full max-w-md rounded-2xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-0 text-[var(--text-primary)] shadow-2xl backdrop-blur-xl"
        >
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-4">
            <h2 id="approve-modal-title" className="text-base font-bold flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-500" aria-hidden="true" />
              <span>Approve Immutable Baseline</span>
            </h2>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => approveDialogRef.current?.close("cancel")}
              aria-label="Close"
              className="h-7 w-7 p-0"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </Button>
          </div>

          <div className="p-5 space-y-4">
            {workspace && (
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/50 p-3.5 text-xs space-y-1.5">
                <p>
                  Confirmed scope items:{" "}
                  <strong className="text-emerald-600 dark:text-emerald-400">
                    {workspace.brief_summary.confirmed.length +
                      workspace.brief_summary.exclusions.length +
                      workspace.brief_summary.client_duties.length}
                  </strong>
                </p>
                <p>
                  Open items kept as <em>To Be Confirmed</em>:{" "}
                  <strong className="text-amber-600 dark:text-amber-400">
                    {workspace.brief_summary.to_be_confirmed.length}
                  </strong>
                </p>
                <p className="text-[11px] text-[var(--text-muted)]">
                  Hypothetical divergence scenarios are never copied into baselines.
                </p>
              </div>
            )}

            <form onSubmit={(e) => void handleApproveSubmit(e)} className="space-y-3.5">
              <div>
                <label
                  htmlFor="approved-by-input"
                  className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                >
                  Approver Name or Email
                </label>
                <input
                  id="approved-by-input"
                  type="text"
                  value={approvedBy}
                  onChange={(e) => setApprovedBy(e.target.value)}
                  required
                  autoFocus
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-sm text-[var(--text-primary)]"
                />
              </div>

              {workspace && workspace.brief_summary.to_be_confirmed.length > 0 && (
                <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
                  <label
                    htmlFor="review-flagged-checkbox"
                    className="flex items-start gap-2 font-medium cursor-pointer"
                  >
                    <input
                      id="review-flagged-checkbox"
                      type="checkbox"
                      checked={reviewedFlagged}
                      onChange={(e) => setReviewedFlagged(e.target.checked)}
                      className="mt-0.5 h-4 w-4 accent-indigo-600"
                    />
                    <span>
                      I have reviewed all {workspace.brief_summary.to_be_confirmed.length} flagged
                      items (Unclear, Missing, and unmapped sentences)
                    </span>
                  </label>
                </div>
              )}

              {workspace && workspace.messages.length > 1 && (
                <div className="rounded-xl border border-sky-500/40 bg-sky-500/10 p-3 text-xs">
                  <label
                    htmlFor="confirm-reply-checkbox"
                    className="flex items-start gap-2 font-medium cursor-pointer"
                  >
                    <input
                      id="confirm-reply-checkbox"
                      type="checkbox"
                      checked={confirmedLatestReply}
                      onChange={(e) => setConfirmedLatestReply(e.target.checked)}
                      className="mt-0.5 h-4 w-4 accent-indigo-600"
                    />
                    <span>
                      I have read and verified the latest client reply (M{workspace.messages.length})
                    </span>
                  </label>
                </div>
              )}

              {activeConflictsCount > 0 && pendingProposedChanges.length > 0 && (
                <div className="rounded-xl border border-indigo-500/40 bg-indigo-500/10 p-3 text-xs">
                  <label
                    htmlFor="resolve-proposed-checkbox"
                    className="flex items-start gap-2 font-medium cursor-pointer"
                  >
                    <input
                      id="resolve-proposed-checkbox"
                      type="checkbox"
                      checked={resolveProposed}
                      onChange={(e) => setResolveProposed(e.target.checked)}
                      className="mt-0.5 h-4 w-4 accent-indigo-600"
                    />
                    <span>
                      Apply {pendingProposedChanges.length} Proposed change resolution(s) and retire
                      only replaced rule(s)
                    </span>
                  </label>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <Button variant="outline" onClick={() => approveDialogRef.current?.close("cancel")}>
                  Cancel
                </Button>
                <Button
                  type="submit"
                  variant="emerald"
                  disabled={
                    approving ||
                    !canApprove ||
                    !reviewedFlagged ||
                    !confirmedLatestReply ||
                    (activeConflictsCount > 0 &&
                      pendingProposedChanges.length > 0 &&
                      !resolveProposed)
                  }
                >
                  {approving ? "Approving…" : "Confirm Baseline Approval"}
                </Button>
              </div>
            </form>
          </div>
        </dialog>
      </main>

      <footer className="border-t border-[var(--border-subtle)] px-4 sm:px-6 py-4 text-xs text-[var(--text-muted)]">
        <div className="mx-auto max-w-7xl flex flex-wrap items-center justify-between gap-2">
          <span>Team Kanyarasi, PES University — BriefReady</span>
          <span>Evidence-Audited Project Scoping</span>
        </div>
      </footer>

      <ToastViewport toasts={toasts} onDismiss={dismissToast} />
    </MotionConfig>
  );
}

function pendingProposedChangesLabel(count: number): string {
  return count > 0 ? `${count} ready` : "0";
}
