const DIMENSION_LABELS: Record<string, string> = {
  goals_product: "Project Goals",
  users_roles: "Users & Roles",
  pages_screens: "Pages & Screens",
  features_actions: "Features & Actions",
  content_data_ownership: "Content & Data Ownership",
  integrations_payments: "Integrations & Payments",
  authentication_access: "Authentication & Access",
  design_style: "Design & Visual Style",
  platforms_devices: "Platforms & Devices",
  non_functional: "Performance & Reliability",
  timeline: "Timeline & Launch Date",
  budget_revisions_maintenance: "Budget, Revisions & Support",
  acceptance_signoff: "Acceptance & Sign-Off",
};

/**
 * Convert an internal dimension or decision key (e.g. "goals_product" or "clarify_timeline")
 * into a human-readable label for display in the UI.
 */
export function formatDimensionLabel(key: string): string {
  const trimmed = key.trim();
  if (!trimmed) return "General";
  if (trimmed in DIMENSION_LABELS) {
    return DIMENSION_LABELS[trimmed]!;
  }
  const withoutPrefix = trimmed.replace(/^clarify_/, "");
  if (withoutPrefix in DIMENSION_LABELS) {
    return DIMENSION_LABELS[withoutPrefix]!;
  }
  return withoutPrefix
    .split(/[_-]+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}
