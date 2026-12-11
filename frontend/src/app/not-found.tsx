import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Page not found",
};

// Next.js's own 404 page is styled inline, which the Content-Security-Policy blocks (D48).
export default function NotFound() {
  return (
    <div className="space-y-4">
      <h1 className="text-3xl font-bold tracking-tight">Page not found</h1>
      <p className="text-slate-800">There is nothing at this address.</p>
      <Link
        href="/"
        className="inline-block rounded-md border border-slate-400 bg-white px-4 py-2 font-semibold text-slate-900 hover:bg-slate-100"
      >
        Scan a page
      </Link>
    </div>
  );
}
