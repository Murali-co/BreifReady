export interface ChecklistItemLike {
  evidences: readonly unknown[];
}

export interface BriefSummaryLike {
  confirmed: readonly ChecklistItemLike[];
  exclusions: readonly ChecklistItemLike[];
  client_duties: readonly ChecklistItemLike[];
}

export interface VerificationCoverage {
  verifiedCount: number;
  totalCount: number;
  percentage: number;
}

/**
 * Coverage = checklist items with verified evidence / all checklist items.
 */
export function computeVerificationCoverage(summary: BriefSummaryLike): VerificationCoverage {
  const allChecklistItems = [
    ...summary.confirmed,
    ...summary.exclusions,
    ...summary.client_duties,
  ];
  const totalCount = allChecklistItems.length;
  const verifiedCount = allChecklistItems.filter((item) => item.evidences.length > 0).length;
  const percentage = totalCount > 0 ? Math.round((verifiedCount / totalCount) * 100) : 0;
  return { verifiedCount, totalCount, percentage };
}
