import { pageAlternates } from "@/lib/seo";

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  return { alternates: pageAlternates((await params).locale, "/privacy") };
}

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
