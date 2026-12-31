import type { components } from "./api-types.ts";

export type ProjectCreateResponse = components["schemas"]["ProjectCreateResponse"];
type RawWorkspace = components["schemas"]["ProjectWorkspaceResponse"];
type RawBriefSummary = components["schemas"]["BriefSummary"];
type RawClaim = components["schemas"]["ClaimWithEvidenceRead"];
export type ClaimPatchRequest = components["schemas"]["ClaimPatchRequest"];
export type ClaimPatchResponse = components["schemas"]["ClaimPatchResponse"];
export type VersionRead = components["schemas"]["VersionRead"];
export type QuestionsTextResponse = components["schemas"]["QuestionsTextResponse"];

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

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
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
    try {
      const errBody = (await response.json()) as ErrorEnvelope;
      if (errBody.error) {
        code = errBody.error.code;
        message = errBody.error.message;
      }
    } catch {
      // Keep default error message when body is non-JSON
    }
    throw new ApiClientError(response.status, code, message);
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

export function approveBaseline(
  projectId: string,
  token: string,
  approvedBy: string,
  idempotencyKey?: string,
): Promise<VersionRead> {
  return requestJson<VersionRead>(`/projects/${projectId}/approve`, {
    method: "POST",
    headers: {
      "X-Project-Token": token,
      ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
    },
    body: JSON.stringify({ approved_by: approvedBy }),
  });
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
