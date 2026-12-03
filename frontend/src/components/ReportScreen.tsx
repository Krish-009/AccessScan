"use client";

import { useEffect, useRef, useState } from "react";

import { getScan } from "@/lib/api";
import { recallReport } from "@/lib/report-cache";
import type { ScanReport } from "@/lib/types";

import { ReportView } from "./ReportView";
import { ErrorPanel, isNotFound, LoadingPanel } from "./StatusPanel";

type State =
  | { status: "loading" }
  | { status: "ready"; report: ScanReport; justScanned: boolean }
  | { status: "error"; error: unknown };

/** Shows report `id`: the one the home page just received, or else fetched from the API. */
export function ReportScreen({ id }: { id: string }) {
  const [state, setState] = useState<State>(() => {
    const cached = recallReport(id);
    return cached ? { status: "ready", report: cached, justScanned: true } : { status: "loading" };
  });
  const [attempt, setAttempt] = useState(0);
  const shownFromCache = useRef(state.status === "ready");

  useEffect(() => {
    if (shownFromCache.current) return;
    const controller = new AbortController();
    getScan(id, { signal: controller.signal }).then(
      (report) => setState({ status: "ready", report, justScanned: false }),
      (error: unknown) => {
        if (!controller.signal.aborted) setState({ status: "error", error });
      },
    );
    return () => controller.abort();
  }, [id, attempt]);

  if (state.status === "loading") return <ReportLoading />;
  if (state.status === "ready") {
    return <ReportView report={state.report} focusHeading={state.justScanned} />;
  }
  return (
    <ReportError
      error={state.error}
      onRetry={() => {
        setState({ status: "loading" });
        setAttempt((n) => n + 1);
      }}
    />
  );
}

export function ReportLoading() {
  return <LoadingPanel heading="Accessibility report" text="Loading the report…" />;
}

function ReportError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const notFound = isNotFound(error);
  return (
    <ErrorPanel
      heading={notFound ? "Report not found" : "Couldn’t load this report"}
      error={error}
      fallback="Something went wrong while loading the report."
      onRetry={notFound ? undefined : onRetry}
    />
  );
}
