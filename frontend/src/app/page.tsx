import fs from "node:fs";
import path from "node:path";
import { BackendStatus } from "@/components/BackendStatus";
import { BriefWorkspace } from "@/components/BriefWorkspace";

function loadDimensions(): string[] {
  const filePath = path.resolve(process.cwd(), "..", "shared", "dimensions.json");
  const raw = fs.readFileSync(filePath, "utf-8");
  const parsed = JSON.parse(raw) as { dimensions: string[] };
  return parsed.dimensions;
}

export default function HomePage() {
  const dimensions = loadDimensions();

  return (
    <>
      <header
        className="border-b px-4 sm:px-6 py-4"
        style={{ borderColor: "var(--border-subtle)" }}
      >
        <div className="mx-auto max-w-6xl flex flex-wrap items-center justify-between gap-4">
          <span className="font-bold tracking-tight text-lg">BriefReady</span>
          <nav aria-label="Primary">
            <ul className="flex gap-4 text-sm">
              <li>
                <a href="#workspace" className="underline">
                  Workspace
                </a>
              </li>
              <li>
                <a href="#dimensions" className="underline">
                  13 Dimensions
                </a>
              </li>
              <li>
                <a href="#status" className="underline">
                  API Status
                </a>
              </li>
            </ul>
          </nav>
        </div>
      </header>

      <main
        id="main-content"
        className="flex-1 mx-auto w-full max-w-6xl px-4 sm:px-6 py-8 space-y-8"
      >
        <section className="space-y-2">
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight">
            Evidence-Audited Project Scoping
          </h1>
          <p className="text-sm sm:text-base" style={{ color: "var(--text-muted)" }}>
            BriefReady helps freelancers discover what they are about to promise before they
            promise it.
          </p>
        </section>

        <div id="workspace">
          <BriefWorkspace />
        </div>

        <div id="status">
          <BackendStatus />
        </div>

        <section
          id="dimensions"
          aria-labelledby="dimensions-heading"
          className="rounded-lg border p-4 space-y-3"
          style={{
            backgroundColor: "var(--surface-card)",
            borderColor: "var(--border-subtle)",
          }}
        >
          <h2 id="dimensions-heading" className="text-lg font-semibold">
            Scoping Dimensions ({dimensions.length})
          </h2>
          <ol className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 list-decimal list-inside text-sm">
            {dimensions.map((dimension) => (
              <li key={dimension}>
                <code>{dimension}</code>
              </li>
            ))}
          </ol>
        </section>
      </main>

      <footer
        className="border-t px-4 sm:px-6 py-4 text-xs"
        style={{
          borderColor: "var(--border-subtle)",
          color: "var(--text-muted)",
        }}
      >
        <div className="mx-auto max-w-6xl">
          Team Kanyarasi, PES University — BriefReady
        </div>
      </footer>
    </>
  );
}
