import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "AccessScan", template: "%s · AccessScan" },
  description:
    "Scan a public web page against 12 WCAG 2.2 rules and get a 0–100 accessibility score, with a fix for every issue.",
};

// No page is prerendered, so there is no static shell for Next.js to check (D48).
export const instant = false;

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // Render at request time: the scripts in a page built ahead of time would not have the
  // request's CSP nonce, and the browser would refuse to run them (D48).
  await connection();
  return (
    <html lang="en">
      <body className="flex min-h-screen flex-col bg-slate-50 text-slate-900 antialiased">
        <a
          href="#main"
          className="sr-only rounded bg-white px-4 py-2 font-medium text-blue-800 focus:not-sr-only focus:absolute focus:top-2 focus:left-2"
        >
          Skip to main content
        </a>
        <header className="border-b border-slate-200 bg-white">
          <div className="mx-auto flex max-w-3xl items-center px-4 py-4">
            <Link href="/" className="text-lg font-bold tracking-tight text-slate-900">
              AccessScan
            </Link>
          </div>
        </header>
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-3xl flex-1 px-4 py-10">
          {children}
        </main>
        <footer className="border-t border-slate-200 bg-white">
          <p className="mx-auto max-w-3xl px-4 py-6 text-sm text-slate-600">
            Automated checks find only some accessibility problems. Test with a keyboard and a
            screen reader too.
          </p>
        </footer>
      </body>
    </html>
  );
}
