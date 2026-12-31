"use client";

import { useRef, useState, useSyncExternalStore } from "react";
import {
  analyzeProject,
  approveBaseline,
  createProject,
  getQuestionsText,
  patchClaim,
  type ClaimPatchRequest,
  type ProjectWorkspaceResponse,
} from "@/lib/api";
import { redactSensitiveText } from "@/lib/redact";
import { MessageHighlightsPane } from "@/components/MessageHighlightsPane";
import { ReviewWorkspacePane } from "@/components/ReviewWorkspacePane";

const CONSENT_STORAGE_KEY = "briefready_consent_accepted";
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

export function BriefWorkspace() {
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
  const [approving, setApproving] = useState(false);
  const [approvedBy, setApprovedBy] = useState("freelancer@example.com");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const approveDialogRef = useRef<HTMLDialogElement | null>(null);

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
    setRedactionNotice(
      total > 0
        ? `Redacted ${res.emailsReplaced} email(s), ${res.phonesReplaced} phone(s), ${res.namesReplaced} name(s) locally.`
        : "No matching emails, phones, or custom names found to redact.",
    );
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
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to analyze message.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleEditClaim(claimId: string, payload: ClaimPatchRequest) {
    if (!projectId || !projectToken) return;
    setErrorMessage(null);
    const res = await patchClaim(projectId, claimId, projectToken, payload);
    setStatusMessage(
      res.gate_status === "verified"
        ? `Claim re-verified: ${res.claim.classification}`
        : `Edit rejected by Verification Gate: ${res.reason}`,
    );
    // Refresh workspace state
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
    } catch {
      setStatusMessage(`Prepared ${label} (${value.length} chars).`);
    }
  }

  async function handleCopyQuestions() {
    if (!workspace || !projectId || !projectToken) return;
    try {
      const payload = await getQuestionsText(projectId, projectToken);
      await copyText("Questions", payload.text || "No open questions.");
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

  async function handleApproveSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!projectId || !projectToken) return;
    setApproving(true);
    setErrorMessage(null);
    try {
      const ver = await approveBaseline(projectId, projectToken, approvedBy.trim());
      approveDialogRef.current?.close("approved");
      setStatusMessage(`Approved baseline v${ver.number} by ${ver.approved_by}.`);
      const updated = await import("@/lib/api").then((m) =>
        m.getProject(projectId, projectToken),
      );
      setWorkspace(updated);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Approval failed.");
    } finally {
      setApproving(false);
    }
  }

  const activeConflictsCount =
    workspace?.conflicts.filter((c) => c.status === "open").length ?? 0;

  return (
    <div className="space-y-6">
      {/* First-use data consent notice */}
      {consentHydrated && !consentAccepted && (
        <section
          aria-labelledby="consent-heading"
          className="rounded-lg border border-amber-400 bg-amber-50 p-4 space-y-3 dark:border-amber-700 dark:bg-amber-950/40"
        >
          <h2 id="consent-heading" className="text-base font-semibold">
            Data Consent &amp; Client Privacy Notice
          </h2>
          <p className="text-sm">
            Messages submitted here are stored per-project (protected by a secret token) and
            sent to the configured scoping model when live mode is active. Use the local PII
            redaction helper below to strip emails, phone numbers, or names before submitting.
          </p>
          <button
            type="button"
            onClick={handleAcceptConsent}
            className="rounded bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-800 dark:bg-slate-100 dark:text-slate-900"
          >
            Accept &amp; Continue
          </button>
        </section>
      )}

      {/* Composer & Client-side PII Redaction Helper */}
      <section
        aria-labelledby="composer-heading"
        className="rounded-lg border p-4 space-y-4"
        style={{
          backgroundColor: "var(--surface-card)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="composer-heading" className="text-lg font-semibold">
            Client Message Input
          </h2>
          {workspace && (
            <div className="flex flex-wrap items-center gap-2">
              {workspace.hold_estimate ? (
                <span
                  data-testid="hold-estimate-badge"
                  className="inline-flex items-center gap-1 rounded border border-red-400 bg-red-100 px-2.5 py-1 text-xs font-semibold text-red-900 dark:border-red-700 dark:bg-red-950/60 dark:text-red-100"
                >
                  ⚠ Hold Estimate • {workspace.blockers_count} Blockers
                </span>
              ) : (
                <span
                  data-testid="hold-estimate-badge"
                  className="inline-flex items-center gap-1 rounded border border-emerald-400 bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-900 dark:border-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-100"
                >
                  ✓ Ready to Approve
                </span>
              )}
              <span
                className="rounded border px-2 py-1 text-xs"
                style={{ borderColor: "var(--border-subtle)", color: "var(--text-muted)" }}
              >
                {workspace.is_verified_live
                  ? "Live Verified"
                  : `${workspace.latest_run?.mode ?? "replay"} mode (not live verified)`}
              </span>
            </div>
          )}
        </div>

        <form onSubmit={(e) => void handleAnalyzeSubmit(e)} className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="project-title" className="block text-xs font-medium mb-1">
                Project Title
              </label>
              <input
                id="project-title"
                type="text"
                value={projectTitle}
                onChange={(e) => setProjectTitle(e.target.value)}
                required
                className="w-full rounded border px-3 py-1.5 text-sm bg-transparent"
                style={{ borderColor: "var(--border-subtle)" }}
              />
            </div>
            <div>
              <label htmlFor="redact-names" className="block text-xs font-medium mb-1">
                Names to Redact Locally (comma-separated, optional)
              </label>
              <input
                id="redact-names"
                type="text"
                value={redactNames}
                onChange={(e) => setRedactNames(e.target.value)}
                placeholder="e.g. Priya Sharma, Acme Corp"
                className="w-full rounded border px-3 py-1.5 text-sm bg-transparent"
                style={{ borderColor: "var(--border-subtle)" }}
              />
            </div>
          </div>

          <div>
            <label htmlFor="client-message-input" className="block text-xs font-medium mb-1">
              Paste Client Message (max 8,000 characters)
            </label>
            <textarea
              id="client-message-input"
              rows={4}
              value={messageDraft}
              onChange={(e) => setMessageDraft(e.target.value)}
              disabled={!consentAccepted && consentHydrated}
              className="w-full rounded border p-3 text-sm bg-transparent"
              style={{ borderColor: "var(--border-subtle)" }}
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="submit"
              disabled={submitting || (!consentAccepted && consentHydrated)}
              className="rounded bg-sky-700 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
            >
              {submitting ? "Analyzing…" : "Analyze Client Message"}
            </button>
            <button
              type="button"
              onClick={handleRedactDraft}
              disabled={!messageDraft.trim()}
              className="rounded border px-3 py-2 text-sm font-medium hover:opacity-85 disabled:opacity-50"
              style={{ borderColor: "var(--border-subtle)" }}
            >
              Redact PII Locally
            </button>
          </div>
          {redactionNotice && (
            <p className="text-xs" style={{ color: "var(--text-muted)" }}>
              {redactionNotice}
            </p>
          )}
        </form>
      </section>

      {/* Live status & error announcements */}
      {errorMessage && (
        <p
          role="alert"
          className="rounded border border-red-400 bg-red-50 p-3 text-sm text-red-900 dark:border-red-700 dark:bg-red-950/40 dark:text-red-100"
        >
          {errorMessage}
        </p>
      )}
      <p aria-live="polite" className="text-sm font-medium min-h-5">
        {statusMessage ?? ""}
      </p>

      {/* Action toolbar when workspace is loaded */}
      {workspace && (
        <section
          aria-label="Export and approval actions"
          className="rounded-lg border p-3 flex flex-wrap items-center justify-between gap-3"
          style={{
            backgroundColor: "var(--surface-card)",
            borderColor: "var(--border-subtle)",
          }}
        >
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void copyText("Brief", formatBriefText(workspace))}
              className="rounded border px-3 py-1.5 text-sm font-medium hover:opacity-85"
              style={{ borderColor: "var(--border-subtle)" }}
            >
              Copy Brief
            </button>
            <button
              type="button"
              onClick={() => void copyText("Checklist", formatChecklistText(workspace))}
              className="rounded border px-3 py-1.5 text-sm font-medium hover:opacity-85"
              style={{ borderColor: "var(--border-subtle)" }}
            >
              Copy Checklist
            </button>
            <button
              type="button"
              onClick={() => void handleCopyQuestions()}
              className="rounded border px-3 py-1.5 text-sm font-medium hover:opacity-85"
              style={{ borderColor: "var(--border-subtle)" }}
            >
              Copy Questions
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {workspace.versions.length > 0 && (
              <span className="rounded border border-emerald-400 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-900 dark:border-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-100">
                Baseline v{workspace.versions[0]!.number} Approved (Read-only)
              </span>
            )}
            <button
              type="button"
              onClick={openApprovalModal}
              disabled={activeConflictsCount > 0}
              className="rounded bg-emerald-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              Approve Baseline
            </button>
          </div>
        </section>
      )}

      {/* Two-pane workspace: Left immutable highlights, Right review & divergence & questions */}
      {workspace && (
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
            />
          </div>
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
        className="m-auto w-full max-w-md rounded-lg border p-5 shadow-xl"
        style={{
          backgroundColor: "var(--surface-card)",
          color: "var(--text-primary)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <div className="space-y-4">
          <div className="flex items-start justify-between gap-2">
            <h1 id="approve-modal-title" className="text-lg font-bold">
              Approve Immutable Baseline
            </h1>
            <button
              type="button"
              onClick={() => approveDialogRef.current?.close("cancel")}
              className="rounded border px-2 py-0.5 text-xs"
              style={{ borderColor: "var(--border-subtle)" }}
            >
              Close
            </button>
          </div>

          {workspace && (
            <div className="text-sm space-y-1">
              <p>
                Confirmed scope items:{" "}
                <strong>
                  {workspace.brief_summary.confirmed.length +
                    workspace.brief_summary.exclusions.length +
                    workspace.brief_summary.client_duties.length}
                </strong>
              </p>
              <p>
                Open items kept as <em>To Be Confirmed</em>:{" "}
                <strong>{workspace.brief_summary.to_be_confirmed.length}</strong>
              </p>
              <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                Hypothetical divergence scenarios are never copied into baselines.
              </p>
            </div>
          )}

          <form onSubmit={(e) => void handleApproveSubmit(e)} className="space-y-3">
            <div>
              <label htmlFor="approved-by-input" className="block text-xs font-medium mb-1">
                Approver Name or Email
              </label>
              <input
                id="approved-by-input"
                type="text"
                value={approvedBy}
                onChange={(e) => setApprovedBy(e.target.value)}
                required
                autoFocus
                className="w-full rounded border px-3 py-1.5 text-sm bg-transparent"
                style={{ borderColor: "var(--border-subtle)" }}
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => approveDialogRef.current?.close("cancel")}
                className="rounded border px-3 py-1.5 text-sm"
                style={{ borderColor: "var(--border-subtle)" }}
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={approving || activeConflictsCount > 0}
                className="rounded bg-emerald-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
              >
                {approving ? "Approving…" : "Confirm Baseline Approval"}
              </button>
            </div>
          </form>
        </div>
      </dialog>
    </div>
  );
}
