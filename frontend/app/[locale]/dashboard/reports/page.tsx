import { redirect } from "next/navigation";
import FullReports from "../../../../components/FullReports";
import { FULL_REPORTS_ENABLED } from "../../../../lib/publishedReports";

export default async function FullReportsPage({ params }: { params: Promise<{ locale: string }> }) {
  if (!FULL_REPORTS_ENABLED) redirect(`/${(await params).locale}/dashboard`);
  return <FullReports />;
}
