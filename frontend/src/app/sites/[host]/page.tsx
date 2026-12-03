import type { Metadata } from "next";
import { Suspense } from "react";

import { HistoryLoading, HistoryScreen } from "@/components/HistoryScreen";
import { hostFromParam } from "@/lib/paths";

export const metadata: Metadata = {
  title: "Site history",
};

// As on the report page: params is request data under Cache Components, so it is read
// inside Suspense and the static shell shows the loading state.
async function HistoryForHost({ params }: { params: PageProps<"/sites/[host]">["params"] }) {
  const { host } = await params;
  return <HistoryScreen host={hostFromParam(host)} />;
}

export default function SiteHistoryPage({ params }: PageProps<"/sites/[host]">) {
  return (
    <Suspense fallback={<HistoryLoading />}>
      <HistoryForHost params={params} />
    </Suspense>
  );
}
