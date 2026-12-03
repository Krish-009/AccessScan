import type { Metadata } from "next";
import { Suspense } from "react";

import { ReportLoading, ReportScreen } from "@/components/ReportScreen";

export const metadata: Metadata = {
  title: "Accessibility report",
};

// Report ids are not known at build time. Under Cache Components, params is request data,
// so it is read inside Suspense: the static shell shows the loading state.
async function ReportForId({ params }: { params: PageProps<"/reports/[id]">["params"] }) {
  const { id } = await params;
  return <ReportScreen id={id} />;
}

export default function ReportPage({ params }: PageProps<"/reports/[id]">) {
  return (
    <Suspense fallback={<ReportLoading />}>
      <ReportForId params={params} />
    </Suspense>
  );
}
