"use client";

import { useEffect, useState } from "react";

import { getHistory } from "@/lib/api";
import type { SiteHistory } from "@/lib/types";

import { HistoryView } from "./HistoryView";
import { ErrorPanel, isNotFound, LoadingPanel } from "./StatusPanel";

type State =
  | { status: "loading" }
  | { status: "ready"; history: SiteHistory }
  | { status: "error"; error: unknown };

/** Fetches and shows the scan history of `host`. */
export function HistoryScreen({ host }: { host: string }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getHistory(host, { signal: controller.signal }).then(
      (history) => setState({ status: "ready", history }),
      (error: unknown) => {
        if (!controller.signal.aborted) setState({ status: "error", error });
      },
    );
    return () => controller.abort();
  }, [host, attempt]);

  if (state.status === "loading") return <HistoryLoading />;
  if (state.status === "ready") return <HistoryView history={state.history} />;
  const notFound = isNotFound(state.error);
  return (
    <ErrorPanel
      heading={notFound ? `No history for ${host}` : "Couldn’t load this history"}
      error={state.error}
      fallback="Something went wrong while loading the history."
      onRetry={
        notFound
          ? undefined
          : () => {
              setState({ status: "loading" });
              setAttempt((n) => n + 1);
            }
      }
    />
  );
}

export function HistoryLoading() {
  return <LoadingPanel heading="Site history" text="Loading the history…" />;
}
