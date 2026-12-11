"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import { ApiError, createScan } from "@/lib/api";
import { reportPath } from "@/lib/paths";
import { rememberReport } from "@/lib/report-cache";
import { normalizeUrl } from "@/lib/url";

/** Used when a 429 carries no readable Retry-After: the API's window is one minute. */
const FALLBACK_WAIT_SECONDS = 60;

export function ScanForm() {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const hintId = useId();
  const noticeId = useId();
  const errorId = useId();

  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  // Whether the error is about what was typed (as opposed to the service or a rate limit).
  const [fieldInvalid, setFieldInvalid] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [status, setStatus] = useState("");
  const [waitSeconds, setWaitSeconds] = useState(0);

  // After a 429, count down to the moment another scan is allowed.
  useEffect(() => {
    if (waitSeconds <= 0) return;
    const timer = setTimeout(() => setWaitSeconds((seconds) => seconds - 1), 1000);
    return () => clearTimeout(timer);
  }, [waitSeconds]);

  // Next.js hides this page instead of removing it, and shows it again as it was left. So
  // clear the form on the way out, or "Scan another page" would come back to one that still
  // says "Scanning…", and still shows an address that may be private.
  useEffect(() => {
    return () => {
      setValue("");
      setError(null);
      setFieldInvalid(false);
      setScanning(false);
      setStatus("");
    };
  }, []);

  const busy = scanning || waitSeconds > 0;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // The button uses aria-disabled rather than disabled so it keeps keyboard focus,
    // so submits while busy are ignored here.
    if (busy) return;

    const normalized = normalizeUrl(value);
    if (!normalized.ok) {
      setError(normalized.message);
      setFieldInvalid(true);
      inputRef.current?.focus();
      return;
    }

    setValue(normalized.url);
    setError(null);
    setFieldInvalid(false);
    setScanning(true);
    setStatus(`Scanning ${normalized.url}. This usually takes a few seconds.`);
    try {
      const report = await createScan(normalized.url);
      rememberReport(report);
      setStatus("Scan finished. Opening the report.");
      router.push(reportPath(report.id));
      // `scanning` stays true until this page is hidden: see the effect above.
    } catch (caught) {
      setScanning(false);
      setStatus("");
      if (caught instanceof ApiError) {
        setError(caught.message);
        setFieldInvalid(caught.kind === "rejected" || caught.kind === "invalid");
        if (caught.kind === "rate-limited") {
          setWaitSeconds(Math.max(1, caught.retryAfterSeconds ?? FALLBACK_WAIT_SECONDS));
        }
      } else {
        setError("Something went wrong. Try again.");
        setFieldInvalid(false);
      }
    }
  }

  let buttonText = "Scan page";
  if (scanning) buttonText = "Scanning…";
  else if (waitSeconds > 0) buttonText = `Try again in ${waitSeconds} s`;

  return (
    // Submitted before the page's script has loaded, the form goes to this site's server. With
    // "get", the URL in it would end up in the address bar and in the server's log (D55).
    <form method="post" onSubmit={handleSubmit} noValidate>
      <div className="space-y-1">
        <label htmlFor={inputId} className="block font-semibold">
          Page URL
        </label>
        <p id={hintId} className="text-sm text-slate-600">
          A public page, for example example.com or https://example.com/about
        </p>
      </div>
      <p
        id={noticeId}
        className="mt-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"
      >
        <strong className="font-semibold">Reports are public, so don’t scan a private link.</strong>{" "}
        AccessScan hides anything after a “?” in the address, but it can’t detect a secret in the
        rest of it, such as a password-reset link like example.com/reset/abc123.
      </p>
      <div className="mt-3 flex flex-col gap-3 sm:flex-row">
        <input
          ref={inputRef}
          id={inputId}
          name="url"
          type="text"
          inputMode="url"
          autoComplete="url"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          aria-required="true"
          aria-invalid={fieldInvalid || undefined}
          aria-describedby={`${hintId} ${noticeId}${error ? ` ${errorId}` : ""}`}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          className="min-w-0 flex-1 rounded-md border border-slate-400 bg-white px-3 py-2 text-base text-slate-900 placeholder:text-slate-500 aria-invalid:border-red-700"
        />
        <button
          type="submit"
          aria-disabled={busy || undefined}
          className="inline-flex items-center justify-center gap-2 rounded-md bg-blue-700 px-5 py-2 font-semibold text-white hover:bg-blue-800 aria-disabled:cursor-not-allowed aria-disabled:bg-slate-600"
        >
          {scanning && (
            <span
              aria-hidden="true"
              className="size-4 rounded-full border-2 border-white/40 border-t-white motion-safe:animate-spin"
            />
          )}
          {buttonText}
        </button>
      </div>
      {/* Both live regions stay rendered (never display:none), so screen readers announce
          what is put in them. Empty, they take no space. */}
      <p id={errorId} role="alert" className="font-medium text-red-800 [&:not(:empty)]:mt-3">
        {error}
      </p>
      <p role="status" className="text-slate-700 [&:not(:empty)]:mt-3">
        {status}
      </p>
    </form>
  );
}
