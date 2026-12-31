"use client";

import { useEffect, useState } from "react";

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
      className="rounded-lg border p-4"
      style={{
        backgroundColor: "var(--surface-card)",
        borderColor: "var(--border-subtle)",
      }}
    >
      <h2 id="backend-status-heading" className="text-lg font-semibold mb-2">
        Backend Health
      </h2>
      {state.kind === "loading" && (
        <p className="text-sm" style={{ color: "var(--text-muted)" }}>
          Checking backend at <code>{API_BASE}/health</code>…
        </p>
      )}
      {state.kind === "ok" && (
        <dl className="grid grid-cols-2 gap-2 text-sm">
          <dt className="font-medium">Status</dt>
          <dd>{state.data.status}</dd>
          <dt className="font-medium">Service</dt>
          <dd>{state.data.service}</dd>
          <dt className="font-medium">Version</dt>
          <dd>{state.data.version}</dd>
          <dt className="font-medium">LLM Mode</dt>
          <dd>
            <code>{state.data.llm_mode}</code>
          </dd>
        </dl>
      )}
      {state.kind === "error" && (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          Backend health check unavailable ({state.message}). Start the API on{" "}
          <code>{API_BASE}</code>.
        </p>
      )}
    </section>
  );
}
