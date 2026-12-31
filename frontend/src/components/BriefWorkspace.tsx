"use client";

import { useCallback, useRef, useState, useSyncExternalStore } from "react";
import { MotionConfig, motion } from "framer-motion";
import {
  ArrowUpRight,
  Check,
  ClipboardCheck,
  Copy,
  Eraser,
  FileText,
  Lock,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import {
  analyzeProject,
  approveBaseline,
  createProject,
  diffVersions,
  getQuestionsText,
  patchClaim,
  replyToProject,
  simulateAnswers,
  type ClaimPatchRequest,
  type ProjectWorkspaceResponse,
  type SimulateResponse,
  type VersionDiffResponse,
} from "@/lib/api";
import { redactSensitiveText } from "@/lib/redact";
import { MessageHighlightsPane } from "@/components/MessageHighlightsPane";
import { ReviewWorkspacePane } from "@/components/ReviewWorkspacePane";
import { TopNavHeader } from "@/components/TopNavHeader";
import { WorkflowStepper } from "@/components/WorkflowStepper";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { WorkspaceSkeleton } from "@/components/ui/skeleton";
import { ToastViewport, type ToastItem, type ToastTone } from "@/components/ui/toast";

const CONSENT_STORAGE_KEY = "briefready_consent_accepted";
const CONSENT_EVENT = "briefready-consent-change";

const SAMPLE_M1 =
  "We need a modern online store with a simple admin dashboard and hosted checkout, built quickly. Show paid orders. No customer accounts. We’ll send product photos. Launch ASAP.";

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

  const [projectTitle, setProjectTitle] = useState("Client Scoping Project");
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
  const [approving, setApproving] = useState(false);
  const [approvedBy, setApprovedBy] = useState("freelancer@example.com");
  const [resolveProposed, setResolveProposed] = useState(true);
  const [questionsCopied, setQuestionsCopied] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const approveDialogRef = useRef<HTMLDialogElement | null>(null);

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

  function handleAcceptConsent() {
    try {
      window.localStorage.setItem(CONSENT_STORAGE_KEY, "true");
      window.dispatchEvent(new Event(CONSENT_EVENT));
    } catch {
      // Ignore storage errors
    }
  }

  function handleRedactDraft() {
    const res = redactSensitiveText(messageDraft, redactNames);
    setMessageDraft(res.redactedText);
    const total = res.emailsReplaced + res.phonesReplaced + res.namesReplaced;
    const notice =
      total > 0
        ? `Redacted ${res.emailsReplaced} email(s), ${res.phonesReplaced} phone(s), ${res.namesReplaced} name(s) locally.`
        : "No matching emails, phones, or custom names found to redact.";
    setRedactionNotice(notice);
    pushToast(total > 0 ? "Sensitive PII redacted locally" : "No PII matched", "info");
  }

  async function handleAnalyzeSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setErrorMessage(null);
    setStatusMessage(null);
    if (!messageDraft.trim()) {
      setErrorMessage("Please paste a client message before running analysis.");
      return;
    }

    setSubmitting(true);
    try {
      let pid = projectId;
      let tok = projectToken;
      if (!pid || !tok) {
        const created = await createProject(projectTitle.trim() || "Client Scoping Project");
        pid = created.id;
        tok = created.access_token;
        setProjectId(pid);
        setProjectToken(tok);
      }
      const nextWorkspace = await analyzeProject(pid, tok, messageDraft);
      setWorkspace(nextWorkspace);
      setStatusMessage("Analysis complete.");
      pushToast("Scope audit complete", "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to analyze message.";
      setErrorMessage(msg);
      pushToast(msg, "error");
    } finally {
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
    const dlg = approveDialogRef.current;
    if (dlg && !dlg.open) {
      dlg.returnValue = "";
      dlg.showModal();
    }
  }

  async function handleReplySubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!projectId || !projectToken) return;
    setErrorMessage(null);
    setStatusMessage(null);
    if (!replyDraft.trim()) {
      setErrorMessage("Please enter a follow-up reply message.");
      return;
    }
    setReplySubmitting(true);
    try {
      const qaPayload = Object.entries(replyAnswers)
        .filter(([, ans]) => ans.trim().length > 0)
        .map(([question_id, answer]) => ({ question_id, answer }));
      const nextWorkspace = await replyToProject(projectId, projectToken, {
        raw_text: replyDraft,
        sender: replySender,
        question_answers: qaPayload,
      });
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
      const msg = err instanceof Error ? err.message : "Failed to submit reply.";
      setErrorMessage(msg);
      pushToast(msg, "error");
    } finally {
      setReplySubmitting(false);
    }
  }

  async function handleSimulate(
    decisionTiers: Record<string, string>,
    questionAnswers: Record<string, string>,
  ): Promise<SimulateResponse> {
    if (!projectId || !projectToken) {
      throw new Error("Project must be analyzed before simulating.");
    }
    const answers = Object.entries(questionAnswers)
      .filter(([, answer]) => answer.trim().length > 0)
      .map(([question_id, answer]) => ({ question_id, answer }));
    return simulateAnswers(projectId, projectToken, {
      decision_tiers: decisionTiers,
      answers,
    });
  }

  async function handleDiffVersions(v1: number, v2: number): Promise<VersionDiffResponse> {
    if (!projectId || !projectToken) {
      throw new Error("Project must be loaded before comparing versions.");
    }
    return diffVersions(projectId, projectToken, v1, v2);
  }

  async function handleApproveSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!projectId || !projectToken) return;
    setApproving(true);
    setErrorMessage(null);
    try {
      const shouldResolve =
        activeConflictsCount > 0 && pendingProposedChanges.length > 0 && resolveProposed;
      const ver = await approveBaseline(
        projectId,
        projectToken,
        approvedBy.trim(),
        undefined,
        shouldResolve,
      );
      approveDialogRef.current?.close("approved");
      const msg = `Approved baseline v${ver.number} by ${ver.approved_by}.`;
      setStatusMessage(msg);
      pushToast(`Baseline v${ver.number} approved`, "success");
      const updated = await import("@/lib/api").then((m) =>
        m.getProject(projectId, projectToken),
      );
      setWorkspace(updated);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Approval failed.";
      setErrorMessage(msg);
      pushToast(msg, "error");
    } finally {
      setApproving(false);
    }
  }

  const activeConflictsCount =
    workspace?.conflicts.filter((c) => c.status === "open").length ?? 0;
  const pendingProposedChanges =
    workspace?.proposed_changes.filter((p) => p.status.toLowerCase() === "proposed") ?? [];
  const canApprove =
    Boolean(workspace) && (activeConflictsCount === 0 || pendingProposedChanges.length > 0);
  const latestVersionNumber =
    workspace && workspace.versions.length > 0
      ? Math.max(...workspace.versions.map((v) => v.number))
      : null;
  const nextVersionNumber = (latestVersionNumber ?? 0) + 1;

  return (
    <MotionConfig reducedMotion="user">
      <TopNavHeader
        projectTitle={workspace?.project.title ?? projectTitle}
        latestVersionNumber={latestVersionNumber}
        hasWorkspace={Boolean(workspace)}
        holdEstimate={workspace?.hold_estimate ?? false}
        blockersCount={workspace?.blockers_count ?? 0}
        activeConflictsCount={activeConflictsCount}
        hasProposedChange={pendingProposedChanges.length > 0}
        runMode={workspace?.latest_run?.mode}
        isVerifiedLive={workspace?.is_verified_live}
        dimensions={dimensions}
        approverLabel={approvedBy}
      />

      <main
        id="main-content"
        className="flex-1 mx-auto w-full max-w-7xl px-4 sm:px-6 py-6 sm:py-8 space-y-6"
      >
        {/* Page Heading + Mode Pill */}
        <section className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1">
            <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-[var(--text-primary)]">
              Evidence-Audited Project Scoping
            </h1>
            <p className="text-sm text-[var(--text-muted)] max-w-2xl">
              Discover hidden ambiguity, client duties, and scope traps anchored directly to exact
              message offsets before signing a baseline.
            </p>
          </div>
          {workspace && (
            <Badge variant={workspace.is_verified_live ? "confirmed" : "neutral"}>
              {workspace.is_verified_live
                ? "Live Verified"
                : `${workspace.latest_run?.mode ?? "replay"} mode (not live verified)`}
            </Badge>
          )}
        </section>

        {/* Official 5-Stage Workflow Progress */}
        <WorkflowStepper
          hasWorkspace={Boolean(workspace)}
          messageCount={workspace?.messages.length ?? 0}
          hasQuestionsOrDivergence={
            Boolean(workspace && (workspace.questions.length > 0 || workspace.hypotheses.length > 0))
          }
          hasActiveConflict={activeConflictsCount > 0}
          hasProposedChange={pendingProposedChanges.length > 0}
          latestVersionNumber={latestVersionNumber}
        />

        {/* First-use Data Consent Notice */}
        {consentHydrated && !consentAccepted && (
          <motion.section
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            aria-labelledby="consent-heading"
            className="rounded-xl border border-amber-500/45 bg-amber-500/10 p-4 sm:p-5 space-y-3"
          >
            <div className="flex items-start gap-3">
              <ShieldAlert className="h-5 w-5 text-amber-500 shrink-0 mt-0.5" aria-hidden="true" />
              <div className="space-y-1.5">
                <h2 id="consent-heading" className="text-sm font-semibold text-[var(--text-primary)]">
                  Data Consent &amp; Client Privacy Notice
                </h2>
                <p className="text-xs leading-relaxed text-[var(--text-muted)]">
                  Messages submitted here are stored per-project (protected by a secret token) and
                  audited by the configured scoping pipeline. Use the local PII redaction helper
                  below to strip emails, phone numbers, or custom names before submitting.
                </p>
              </div>
            </div>
            <div>
              <Button variant="secondary" size="sm" onClick={handleAcceptConsent}>
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Accept &amp; Continue</span>
              </Button>
            </div>
          </motion.section>
        )}

        {/* Initial Client Message Input & Local PII Redaction */}
        <Card aria-labelledby="composer-heading">
          <CardHeader>
            <CardTitle id="composer-heading">
              <FileText className="h-4 w-4 text-indigo-400" aria-hidden="true" />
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
                variant="ghost"
                size="sm"
                onClick={() => setMessageDraft(SAMPLE_M1)}
                disabled={!consentAccepted && consentHydrated}
              >
                <Sparkles className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
                <span>Load M1 Example</span>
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
                    required
                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-sm text-[var(--text-primary)]"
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
                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 px-3 py-2 text-sm text-[var(--text-primary)]"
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
                  rows={3}
                  value={messageDraft}
                  onChange={(e) => setMessageDraft(e.target.value)}
                  disabled={!consentAccepted && consentHydrated}
                  placeholder="Paste raw client message or click Load M1 Example…"
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 p-3 text-sm text-[var(--text-primary)] leading-relaxed disabled:opacity-50"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    type="submit"
                    variant="primary"
                    disabled={submitting || (!consentAccepted && consentHydrated)}
                  >
                    <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{submitting ? "Analyzing…" : "Analyze Client Message"}</span>
                  </Button>
                  <Button
                    variant="outline"
                    onClick={handleRedactDraft}
                    disabled={!messageDraft.trim()}
                  >
                    <Eraser className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Redact PII Locally</span>
                  </Button>
                </div>
                {redactionNotice && (
                  <p className="text-xs text-[var(--text-muted)]">{redactionNotice}</p>
                )}
              </div>
            </form>
          </CardContent>
        </Card>

        {/* Live Status & Error Announcements */}
        {errorMessage && (
          <p
            role="alert"
            className="rounded-xl border border-rose-500/45 bg-rose-500/10 p-3.5 text-sm text-rose-950 dark:text-rose-200"
          >
            {errorMessage}
          </p>
        )}
        <p aria-live="polite" className="text-xs font-medium text-[var(--text-muted)] min-h-5">
          {statusMessage ?? ""}
        </p>

        {/* Multi-turn Follow-up Reply Composer (shown when project is active) */}
        {workspace && !submitting && (
          <Card aria-labelledby="reply-composer-heading">
            <CardHeader>
              <CardTitle id="reply-composer-heading">
                <Send className="h-4 w-4 text-indigo-400" aria-hidden="true" />
                <span>Post Follow-up Reply (Turn M{workspace.messages.length + 1})</span>
              </CardTitle>
              <Badge variant="neutral">
                Immutable messages preserved • Baseline never overwritten
              </Badge>
            </CardHeader>

            <CardContent>
              <form onSubmit={(e) => void handleReplySubmit(e)} className="space-y-3.5">
                <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                  <div className="sm:col-span-3">
                    <label
                      htmlFor="reply-message-input"
                      className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                    >
                      Follow-up Message
                    </label>
                    <textarea
                      id="reply-message-input"
                      rows={2}
                      value={replyDraft}
                      onChange={(e) => setReplyDraft(e.target.value)}
                      placeholder="Paste client reply M2, M3, M4… to detect resolutions or contradictions"
                      className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 p-2.5 text-sm text-[var(--text-primary)]"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="reply-sender-select"
                      className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                    >
                      Sender
                    </label>
                    <select
                      id="reply-sender-select"
                      value={replySender}
                      onChange={(e) =>
                        setReplySender(e.target.value === "freelancer" ? "freelancer" : "client")
                      }
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 px-2.5 py-2 text-sm text-[var(--text-primary)]"
                    >
                      <option value="client">Client</option>
                      <option value="freelancer">Freelancer</option>
                    </select>
                  </div>
                </div>

                {workspace.questions.filter((q) => q.status === "open").length > 0 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    {workspace.questions
                      .filter((q) => q.status === "open")
                      .map((q) => (
                        <div key={q.id}>
                          <label
                            htmlFor={`reply-q-${q.id}`}
                            className="block text-xs font-medium mb-1 text-[var(--text-muted)]"
                          >
                            Answer Q#{q.rank}: {q.text}
                          </label>
                          <select
                            id={`reply-q-${q.id}`}
                            value={replyAnswers[q.id] ?? ""}
                            onChange={(e) =>
                              setReplyAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                            }
                            className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/60 px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
                          >
                            <option value="">No explicit selection</option>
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

                <Button type="submit" variant="primary" disabled={replySubmitting}>
                  <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{replySubmitting ? "Reconciling…" : "Submit Follow-up Reply"}</span>
                </Button>
              </form>
            </CardContent>
          </Card>
        )}

        {/* Prominent Export & Baseline Action Bar */}
        {workspace && !submitting && (
          <section
            aria-label="Export and approval actions"
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)]/95 px-4 py-3 shadow-[var(--shadow-card)] backdrop-blur-md flex flex-wrap items-center justify-between gap-3"
          >
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => void copyText("Brief", formatBriefText(workspace))}
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Copy Brief</span>
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void copyText("Checklist", formatChecklistText(workspace))}
              >
                <ClipboardCheck className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Copy Checklist</span>
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleCopyQuestions()}
              >
                {questionsCopied ? (
                  <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                ) : (
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                <span>Copy Questions</span>
              </Button>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {activeConflictsCount > 0 && pendingProposedChanges.length === 0 && (
                <Badge variant="conflict">Blocked by active conflict</Badge>
              )}
              {activeConflictsCount > 0 && pendingProposedChanges.length > 0 && (
                <Badge variant="indigo">Includes M4 Proposed resolution</Badge>
              )}
              <Button
                variant="emerald"
                size="md"
                onClick={openApprovalModal}
                disabled={!canApprove}
              >
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                <span>Approve Baseline v{nextVersionNumber}</span>
              </Button>
            </div>
          </section>
        )}

        {/* Loading Skeleton during initial or follow-up analysis */}
        {(submitting || replySubmitting) && <WorkspaceSkeleton />}

        {/* Main Workspace Two-Column Layout (≈ 40% Left / 60% Right) */}
        {workspace && !submitting && !replySubmitting && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            <div className="lg:col-span-5">
              <MessageHighlightsPane
                messages={workspace.messages}
                claims={workspace.claims}
                activeClaimId={activeClaimId}
                onSelectClaim={setActiveClaimId}
              />
            </div>
            <div className="lg:col-span-7">
              <ReviewWorkspacePane
                workspace={workspace}
                activeClaimId={activeClaimId}
                onSelectClaim={setActiveClaimId}
                onEditClaim={handleEditClaim}
                onSimulate={handleSimulate}
                onDiffVersions={handleDiffVersions}
                onAnnounce={setStatusMessage}
                onToast={pushToast}
              />
            </div>
          </div>
        )}

        {/* Intentional Empty State prior to M1 Analysis */}
        {!workspace && !submitting && (
          <section
            aria-label="Workspace overview"
            className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2"
          >
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-4 space-y-1.5">
              <Badge variant="confirmed">1. Grounded Verification</Badge>
              <p className="text-xs text-[var(--text-muted)] leading-relaxed">
                Every confirmed deliverable, exclusion, and client duty is NLI-checked against exact
                UTF-32 character offsets in the immutable transcript.
              </p>
            </div>
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-4 space-y-1.5">
              <Badge variant="indigo">2. Hypothetical Divergence</Badge>
              <p className="text-xs text-[var(--text-muted)] leading-relaxed">
                Ambiguous phrasing generates Minimal / Intermediate / Comprehensive interpretations
                kept strictly isolated from your brief and ranked into ≤ 5 client questions.
              </p>
            </div>
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-card)] p-4 space-y-1.5">
              <Badge variant="conflict">3. Versioned Baselines</Badge>
              <p className="text-xs text-[var(--text-muted)] leading-relaxed">
                Multi-turn replies flag contradictions with dual quotes, preview 8-area scope
                changes before approval, and freeze immutable baselines v1 → v2.
              </p>
            </div>
          </section>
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
              <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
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
                  <strong className="text-emerald-400">
                    {workspace.brief_summary.confirmed.length +
                      workspace.brief_summary.exclusions.length +
                      workspace.brief_summary.client_duties.length}
                  </strong>
                </p>
                <p>
                  Open items kept as <em>To Be Confirmed</em>:{" "}
                  <strong className="text-amber-400">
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
