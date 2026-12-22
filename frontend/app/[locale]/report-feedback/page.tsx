import { notFound } from "next/navigation";
import ReportFeedback from "../../../components/ReportFeedback";
import { FULL_REPORTS_ENABLED } from "../../../lib/publishedReports";

export const metadata = { robots: { index: false, follow: false } };

export default async function FeedbackPage({ params, searchParams }: { params: Promise<{locale: string}>; searchParams: Promise<{report?: string}> }) {
  if (!FULL_REPORTS_ENABLED) notFound();
  const { locale } = await params;
  const { report } = await searchParams;
  if (!report || !/^editorial-(aapl|nvda)-20261022$/.test(report)) return null;
  return <ReportFeedback reportId={report} locale={locale}/>;
}
