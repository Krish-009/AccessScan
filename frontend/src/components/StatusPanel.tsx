import Link from "next/link";

import { ApiError } from "@/lib/api";

/** What a page shows while its data loads: its heading, then a polite status message. */
export function LoadingPanel({ heading, text }: { heading: string; text: string }) {
  return (
    <div className="space-y-3">
      <h1 className="text-3xl font-bold tracking-tight break-words">{heading}</h1>
      <p role="status" className="flex items-center gap-2 text-slate-700">
        <span
          aria-hidden="true"
          className="size-4 rounded-full border-2 border-slate-300 border-t-slate-700 motion-safe:animate-spin"
        />
        {text}
      </p>
    </div>
  );
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.kind === "not-found";
}

/**
 * What a page shows when its data could not be loaded. An ApiError's message is written for
 * the reader; anything else gets `fallback`. Without `onRetry` there is no "Try again".
 */
export function ErrorPanel({
  heading,
  error,
  fallback,
  onRetry,
}: {
  heading: string;
  error: unknown;
  fallback: string;
  onRetry?: () => void;
}) {
  return (
    <div className="space-y-4">
      <h1 className="text-3xl font-bold tracking-tight break-words">{heading}</h1>
      <p role="alert" className="text-slate-800">
        {error instanceof ApiError ? error.message : fallback}
      </p>
      <div className="flex flex-wrap gap-3">
        {onRetry && (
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
