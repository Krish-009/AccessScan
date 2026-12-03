import { SEVERITIES, type Issue, type Severity } from "./types.ts";

export interface SeverityGroup {
  severity: Severity;
  issues: Issue[];
}

/** Non-empty groups, most severe first, each in the order the API listed its issues. */
export function groupBySeverity(issues: readonly Issue[]): SeverityGroup[] {
  return SEVERITIES.map((severity) => ({
    severity,
    issues: issues.filter((issue) => issue.severity === severity),
  })).filter((group) => group.issues.length > 0);
}

export function countBySeverity(issues: readonly Issue[]): Record<Severity, number> {
  const counts: Record<Severity, number> = { critical: 0, serious: 0, moderate: 0, minor: 0 };
  for (const issue of issues) counts[issue.severity] += 1;
  return counts;
}

export function severityLabel(severity: Severity): string {
  return severity.charAt(0).toUpperCase() + severity.slice(1);
}

export type ScoreTone = "good" | "fair" | "poor";

/** Lighthouse's bands: 90–100, 50–89, 0–49 (D42). */
export function scoreBand(score: number): { tone: ScoreTone; label: string } {
  if (score >= 90) return { tone: "good", label: "Good" };
  if (score >= 50) return { tone: "fair", label: "Needs work" };
  return { tone: "poor", label: "Poor" };
}

export function formatDuration(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function pluralize(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : plural}`;
}
