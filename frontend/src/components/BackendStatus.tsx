"use client";

import { useEffect, useState } from "react";
import { Activity } from "lucide-react";
import { Badge } from "@/components/ui/badge";

interface HealthPayload {
  status: string;
  service: string;
  version: string;
  llm_mode: string;
}

type StatusState =
  | { kind: "loading" }
  | { kind: "ok"; data: HealthPayload }
  | { kind: "error"; message: string };

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function BackendStatus() {
  const [state, setState] = useState<StatusState>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();

    async function checkHealth() {
      try {
        const res = await fetch(`${API_BASE}/health`, {
          signal: controller.signal,
        });
        if (!res.ok) {
          setState({ kind: "error", message: `HTTP ${res.status}` });
          return;
        }
        const data = (await res.json()) as HealthPayload;
        setState({ kind: "ok", data });
      } catch (err) {
        if ((err as Error).name === "AbortError") {
          return;
        }
        setState({
          kind: "error",
          message: err instanceof Error ? err.message : "Backend unreachable",
        });
      }
    }

    void checkHealth();
    return () => controller.abort();
  }, []);

  return (
    <section
      aria-labelledby="backend-status-heading"
      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--surface-elevated)]/45 p-4 space-y-2.5"
    >
      <div className="flex items-center justify-between gap-2">
        <h3
          id="backend-status-heading"
          className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] flex items-center gap-1.5"
        >
          <Activity className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
          <span>Backend API Status</span>
        </h3>
        {state.kind === "ok" && <Badge variant="confirmed">{state.data.status}</Badge>}
        {state.kind === "error" && <Badge variant="missing">Offline</Badge>}
      </div>

      {state.kind === "loading" && (
        <p className="text-xs text-[var(--text-muted)]">
          Checking backend at <code>{API_BASE}/health</code>…
        </p>
      )}
      {state.kind === "ok" && (
        <dl className="grid grid-cols-2 gap-y-1.5 gap-x-4 text-xs">
          <dt className="text-[var(--text-muted)]">Service</dt>
          <dd className="font-medium">{state.data.service}</dd>
          <dt className="text-[var(--text-muted)]">Version</dt>
          <dd className="font-mono">{state.data.version}</dd>
          <dt className="text-[var(--text-muted)]">LLM Mode</dt>
          <dd>
            <code className="rounded bg-[var(--surface-card)] px-1.5 py-0.5">
              {state.data.llm_mode}
            </code>
          </dd>
        </dl>
      )}
      {state.kind === "error" && (
        <p role="alert" className="text-xs text-rose-500">
          Backend health check unavailable ({state.message}). Start the API on{" "}
          <code>{API_BASE}</code>.
        </p>
      )}
    </section>
  );
}
