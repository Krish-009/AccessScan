"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { ApiError, getScan } from "@/lib/api";
import { recallReport } from "@/lib/report-cache";
import type { ScanReport } from "@/lib/types";

import { ReportView } from "./ReportView";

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
  return (
    <div className="space-y-3">
      <h1 className="text-3xl font-bold tracking-tight">Accessibility report</h1>
      <p role="status" className="flex items-center gap-2 text-slate-700">
        <span
          aria-hidden="true"
          className="size-4 rounded-full border-2 border-slate-300 border-t-slate-700 motion-safe:animate-spin"
        />
        Loading the report…
      </p>
    </div>
  );
}

function ReportError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const notFound = error instanceof ApiError && error.kind === "not-found";
  const message =
    error instanceof ApiError ? error.message : "Something went wrong while loading the report.";
  return (
    <div className="space-y-4">
      <h1 className="text-3xl font-bold tracking-tight">
        {notFound ? "Report not found" : "Couldn’t load this report"}
      </h1>
      <p role="alert" className="text-slate-800">
        {message}
      </p>
      <div className="flex flex-wrap gap-3">
        {!notFound && (
          <button
            type="button"
            onClick={onRetry}
            className="rounded-md bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800"
          >
            Try again
          </button>
        )}
        <Link
          href="/"
          className="rounded-md border border-slate-400 bg-white px-4 py-2 font-semibold text-slate-900 hover:bg-slate-100"
        >
          Scan a page
        </Link>
      </div>
    </div>
  );
}
