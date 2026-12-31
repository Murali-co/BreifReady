import fs from "node:fs";
import path from "node:path";
import { BriefWorkspace } from "@/components/BriefWorkspace";

function loadDimensions(): string[] {
  const filePath = path.resolve(process.cwd(), "..", "shared", "dimensions.json");
  const raw = fs.readFileSync(filePath, "utf-8");
  const parsed = JSON.parse(raw) as { dimensions: string[] };
  return parsed.dimensions;
}

export default function HomePage() {
  const dimensions = loadDimensions();
  return <BriefWorkspace dimensions={dimensions} />;
}
