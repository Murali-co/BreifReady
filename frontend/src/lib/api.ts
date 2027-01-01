import type { components } from "./api-types.ts";

export type ProjectCreateResponse = components["schemas"]["ProjectCreateResponse"];
type RawWorkspace = components["schemas"]["ProjectWorkspaceResponse"];
type RawBriefSummary = components["schemas"]["BriefSummary"];
type RawClaim = components["schemas"]["ClaimWithEvidenceRead"];
export type ClaimPatchRequest = components["schemas"]["ClaimPatchRequest"];
export type ClaimPatchResponse = components["schemas"]["ClaimPatchResponse"];
export type VersionRead = components["schemas"]["VersionRead"];
export type QuestionsTextResponse = components["schemas"]["QuestionsTextResponse"];
export type QuestionAnswerInput = components["schemas"]["QuestionAnswerInput"];
export type ReplyRequest = components["schemas"]["ReplyRequest"];
export type SimulateRequest = components["schemas"]["SimulateRequest"];
export type SimulatedScenarioRead = components["schemas"]["SimulatedScenarioRead"];
export type SimulateResponse = Omit<
  components["schemas"]["SimulateResponse"],
  | "selected_scenarios"
  | "added_features"
  | "added_permissions"
  | "added_dependencies"
  | "unresolved_question_ids"
> & {
  selected_scenarios: SimulatedScenarioRead[];
  added_features: string[];
  added_permissions: string[];
  added_dependencies: string[];
  unresolved_question_ids: string[];
};
export type VersionDiffResponse = Omit<
  components["schemas"]["VersionDiffResponse"],
  "added_claims" | "removed_claims" | "changed_claims"
> & {
  added_claims: Record<string, unknown>[];
  removed_claims: Record<string, unknown>[];
  changed_claims: Record<string, unknown>[];
};
export type ImpactAreaRead = components["schemas"]["ImpactAreaRead"];
export type ProposedChangeRead = Omit<
  components["schemas"]["ProposedChangeRead"],
  "impact_preview" | "date_flags" | "source"
> & {
  impact_preview: ImpactAreaRead[];
  date_flags: Record<string, string>[];
  source: string;
};

export type ClaimWithEvidence = Omit<RawClaim, "evidences"> & {
  evidences: NonNullable<RawClaim["evidences"]>;
};

export type BriefSummary = {
  confirmed: ClaimWithEvidence[];
  exclusions: ClaimWithEvidence[];
  client_duties: ClaimWithEvidence[];
  to_be_confirmed: ClaimWithEvidence[];
};

export type ProjectWorkspaceResponse = Omit<
  RawWorkspace,
  | "messages"
  | "claims"
  | "blocked_suggestions"
  | "hypotheses"
  | "questions"
  | "conflicts"
  | "versions"
  | "audit_log"
  | "brief_summary"
  | "proposed_changes"
  | "date_review_flags"
> & {
  messages: NonNullable<RawWorkspace["messages"]>;
  claims: ClaimWithEvidence[];
  blocked_suggestions: NonNullable<RawWorkspace["blocked_suggestions"]>;
  hypotheses: NonNullable<RawWorkspace["hypotheses"]>;
  questions: NonNullable<RawWorkspace["questions"]>;
  conflicts: NonNullable<RawWorkspace["conflicts"]>;
  versions: NonNullable<RawWorkspace["versions"]>;
  audit_log: NonNullable<RawWorkspace["audit_log"]>;
  brief_summary: BriefSummary;
  proposed_changes: ProposedChangeRead[];
  date_review_flags: Record<string, string>[];
  template_fallbacks: string[];
  is_verified_live: boolean;
  blockers_count: number;
  hold_estimate: boolean;
};

export interface ErrorEnvelope {
  error?: {
    code: string;
    message: string;
    details?: unknown;
  };
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function normalizeClaim(claim: RawClaim): ClaimWithEvidence {
  return {
    ...claim,
    evidences: claim.evidences ?? [],
  };
}

function normalizeBriefSummary(summary?: RawBriefSummary): BriefSummary {
  return {
    confirmed: (summary?.confirmed ?? []).map(normalizeClaim),
    exclusions: (summary?.exclusions ?? []).map(normalizeClaim),
    client_duties: (summary?.client_duties ?? []).map(normalizeClaim),
    to_be_confirmed: (summary?.to_be_confirmed ?? []).map(normalizeClaim),
  };
}

function normalizeWorkspace(raw: RawWorkspace): ProjectWorkspaceResponse {
  return {
    ...raw,
    messages: raw.messages ?? [],
    claims: (raw.claims ?? []).map(normalizeClaim),
    blocked_suggestions: raw.blocked_suggestions ?? [],
    hypotheses: raw.hypotheses ?? [],
    questions: raw.questions ?? [],
    conflicts: raw.conflicts ?? [],
    versions: raw.versions ?? [],
    audit_log: raw.audit_log ?? [],
    brief_summary: normalizeBriefSummary(raw.brief_summary),
    proposed_changes: (raw.proposed_changes ?? []).map((p) => ({
      ...p,
      impact_preview: p.impact_preview ?? [],
      date_flags: p.date_flags ?? [],
      source: p.source ?? "template",
    })),
    date_review_flags: raw.date_review_flags ?? [],
    template_fallbacks: raw.template_fallbacks ?? [],
    is_verified_live: raw.is_verified_live ?? false,
    blockers_count: raw.blockers_count ?? 0,
    hold_estimate: raw.hold_estimate ?? false,
  };
}

async function requestJson<T>(path: string, init: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
  });

  if (!response.ok) {
    let code = `http_${response.status}`;
    let message = `Request failed with status ${response.status}`;
    let details: Record<string, unknown> | undefined;
    try {
      const errBody = (await response.json()) as ErrorEnvelope;
      if (errBody.error) {
        code = errBody.error.code;
        message = errBody.error.message;
        if (errBody.error.details && typeof errBody.error.details === "object") {
          details = errBody.error.details as Record<string, unknown>;
        }
      }
    } catch {
      // Keep default error message when body is non-JSON
    }
    throw new ApiClientError(response.status, code, message, details);
  }

  return (await response.json()) as T;
}

export function createProject(title: string): Promise<ProjectCreateResponse> {
  return requestJson<ProjectCreateResponse>("/projects", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export async function analyzeProject(
  projectId: string,
  token: string,
  rawText: string,
  idempotencyKey?: string,
): Promise<ProjectWorkspaceResponse> {
  const raw = await requestJson<RawWorkspace>(`/projects/${projectId}/analyze`, {
    method: "POST",
    headers: {
      "X-Project-Token": token,
      ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
    },
    body: JSON.stringify({ raw_text: rawText, sender: "client" }),
  });
  return normalizeWorkspace(raw);
}

export async function getProject(
  projectId: string,
  token: string,
): Promise<ProjectWorkspaceResponse> {
  const raw = await requestJson<RawWorkspace>(`/projects/${projectId}`, {
    method: "GET",
    headers: { "X-Project-Token": token },
  });
  return normalizeWorkspace(raw);
}

export function patchClaim(
  projectId: string,
  claimId: string,
  token: string,
  payload: ClaimPatchRequest,
): Promise<ClaimPatchResponse> {
  return requestJson<ClaimPatchResponse>(`/projects/${projectId}/claims/${claimId}`, {
    method: "PATCH",
    headers: { "X-Project-Token": token },
    body: JSON.stringify(payload),
  });
}

export async function retryProject(
  projectId: string,
  token: string,
): Promise<ProjectWorkspaceResponse> {
  const raw = await requestJson<RawWorkspace>(`/projects/${projectId}/retry`, {
    method: "POST",
    headers: { "X-Project-Token": token },
  });
  return normalizeWorkspace(raw);
}

export function approveBaseline(
  projectId: string,
  token: string,
  approvedBy: string,
  idempotencyKey?: string,
  resolveProposedChanges = false,
  reviewedFlaggedItems = true,
  confirmedLatestReply = true,
): Promise<VersionRead> {
  return requestJson<VersionRead>(`/projects/${projectId}/approve`, {
    method: "POST",
    headers: {
      "X-Project-Token": token,
      ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
    },
    body: JSON.stringify({
      approved_by: approvedBy,
      resolve_proposed_changes: resolveProposedChanges,
      reviewed_flagged_items: reviewedFlaggedItems,
      confirmed_latest_reply: confirmedLatestReply,
    }),
  });
}

export async function replyToProject(
  projectId: string,
  token: string,
  payload: ReplyRequest,
  idempotencyKey?: string,
): Promise<ProjectWorkspaceResponse> {
  const raw = await requestJson<RawWorkspace>(`/projects/${projectId}/reply`, {
    method: "POST",
    headers: {
      "X-Project-Token": token,
      ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
    },
    body: JSON.stringify(payload),
  });
  return normalizeWorkspace(raw);
}

export async function simulateAnswers(
  projectId: string,
  token: string,
  payload: SimulateRequest,
): Promise<SimulateResponse> {
  const raw = await requestJson<components["schemas"]["SimulateResponse"]>(
    `/projects/${projectId}/simulate`,
    {
      method: "POST",
      headers: {
        "X-Project-Token": token,
      },
      body: JSON.stringify(payload),
    },
  );
  return {
    ...raw,
    selected_scenarios: raw.selected_scenarios ?? [],
    added_features: raw.added_features ?? [],
    added_permissions: raw.added_permissions ?? [],
    added_dependencies: raw.added_dependencies ?? [],
    unresolved_question_ids: raw.unresolved_question_ids ?? [],
  };
}

export async function diffVersions(
  projectId: string,
  token: string,
  v1: number,
  v2: number,
): Promise<VersionDiffResponse> {
  const raw = await requestJson<components["schemas"]["VersionDiffResponse"]>(
    `/projects/${projectId}/diff/${v1}/${v2}`,
    {
      method: "GET",
      headers: { "X-Project-Token": token },
    },
  );
  return {
    ...raw,
    added_claims: raw.added_claims ?? [],
    removed_claims: raw.removed_claims ?? [],
    changed_claims: raw.changed_claims ?? [],
  };
}

export function getQuestionsText(
  projectId: string,
  token: string,
): Promise<QuestionsTextResponse> {
  return requestJson<QuestionsTextResponse>(`/projects/${projectId}/questions/text`, {
    method: "GET",
    headers: { "X-Project-Token": token },
  });
}
