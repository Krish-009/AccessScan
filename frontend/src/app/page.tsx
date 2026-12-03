import type { Metadata } from "next";

import { ScanForm } from "@/components/ScanForm";

export const metadata: Metadata = {
  title: { absolute: "AccessScan: check a web page for accessibility problems" },
};

// The twelve rules the API runs (backend/src/accessscan/rules/), in plain language.
const CHECKS: ReadonlyArray<{ text: string; wcag: string }> = [
  { text: "Images and image buttons have a text alternative", wcag: "WCAG 1.1.1" },
  { text: "Links have a name that says where they go, not “click here”", wcag: "WCAG 2.4.4" },
  { text: "Form fields have a label (a placeholder is not a label)", wcag: "WCAG 1.3.1, 4.1.2" },
  { text: "Buttons have an accessible name", wcag: "WCAG 4.1.2" },
  { text: "The page declares its language", wcag: "WCAG 3.1.1" },
  { text: "The page has a title", wcag: "WCAG 2.4.2" },
  { text: "Headings don’t skip levels", wcag: "WCAG 1.3.1" },
  { text: "The page has exactly one top-level heading", wcag: "Best practice" },
  { text: "Frames have a title", wcag: "WCAG 4.1.2" },
  { text: "The viewport lets people zoom", wcag: "WCAG 1.4.4" },
  { text: "Videos have a captions track", wcag: "WCAG 1.2.2" },
  { text: "Data tables have header cells", wcag: "WCAG 1.3.1" },
];

export default function Home() {
  return (
    <div className="space-y-10">
      <div className="space-y-3">
        <h1 className="text-3xl font-bold tracking-tight text-balance">
          Check a web page for accessibility problems
        </h1>
        <p className="text-lg text-slate-700">
          AccessScan downloads a public page, checks it against 12 WCAG 2.2 rules, and scores it
          from 0 to 100. Every issue comes with the HTML that caused it and how to fix it.
        </p>
      </div>

      <section aria-label="Scan a page" className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
        <ScanForm />
      </section>

      <section aria-labelledby="checks-heading" className="space-y-3">
        <h2 id="checks-heading" className="text-xl font-semibold">
          What AccessScan checks
        </h2>
        <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
          {CHECKS.map((check) => (
            <li key={check.text} className="flex flex-col gap-1 px-4 py-3 sm:flex-row sm:justify-between sm:gap-4">
              <span>{check.text}</span>
              <span className="shrink-0 text-sm text-slate-600">{check.wcag}</span>
            </li>
          ))}
        </ul>
        <p className="text-slate-700">
          It does not check colour contrast, keyboard use, focus order, or whether alt text is
          accurate. Those need a browser or a person.
        </p>
      </section>
    </div>
  );
}
