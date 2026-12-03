"use client";

import { useState } from "react";

/**
 * Copies this site's address for `path` (not location.href, which may carry a query or a
 * hash). The status region is always rendered, so screen readers announce what it says.
 */
export function CopyLinkButton({ path, label }: { path: string; label: string }) {
  const [message, setMessage] = useState("");

  async function copy() {
    const url = new URL(path, window.location.origin).href;
    // Cleared first, so pressing it twice announces the message twice.
    setMessage("");
    try {
      // navigator.clipboard is missing outside a secure context; that throws here too.
      await navigator.clipboard.writeText(url);
      setMessage("Link copied.");
    } catch {
      setMessage(`Couldn’t copy the link. Copy it from here: ${url}`);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <button
        type="button"
        onClick={copy}
        className="rounded-md border border-slate-400 bg-white px-3 py-1.5 text-sm font-semibold text-slate-900 hover:bg-slate-100"
      >
        {label}
      </button>
      <p role="status" className="text-sm break-all text-slate-700">
        {message}
      </p>
    </div>
  );
}
