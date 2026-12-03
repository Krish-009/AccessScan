import type { ScanReport } from "./types.ts";

// Hands the report the home page just received to the report page, so a fresh scan is
// shown at once instead of being fetched again. A reload or a shared link still fetches it.
// Only the latest report is kept.
const reports = new Map<string, ScanReport>();

export function rememberReport(report: ScanReport): void {
  reports.clear();
  reports.set(report.id, report);
}

export function recallReport(id: string): ScanReport | undefined {
  return reports.get(id);
}
