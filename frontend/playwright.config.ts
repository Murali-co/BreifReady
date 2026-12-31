import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 60_000,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:3100",
    headless: true,
    launchOptions: {
      executablePath: "/usr/bin/google-chrome",
      args: ["--no-sandbox", "--disable-gpu", "--proxy-bypass-list=127.0.0.1,localhost"],
    },
  },
  webServer: [
    {
      command:
        "cd ../backend && LLM_MODE=replay DATABASE_URL=postgresql+asyncpg://briefready:briefready@localhost:5433/briefready FRONTEND_ORIGIN=http://127.0.0.1:3100 uv run uvicorn app.main:app --host 127.0.0.1 --port 8100",
      url: "http://127.0.0.1:8100/health",
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command:
        "NEXT_PUBLIC_API_URL=http://127.0.0.1:8100 npx next build && npx next start --hostname 127.0.0.1 --port 3100",
      url: "http://127.0.0.1:3100",
      reuseExistingServer: false,
      timeout: 90_000,
    },
  ],
});
