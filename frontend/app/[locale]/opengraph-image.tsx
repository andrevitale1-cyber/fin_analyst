import { ImageResponse } from "next/og";

export const alt = "FinAnalyser";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default async function Image({ params }: { params: Promise<{ locale: string }> }) {
  const en = (await params).locale === "en";
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "center", padding: 80, background: "#0A0D14", color: "#fff" }}>
        <div style={{ fontSize: 40, color: "#a78bfa", fontWeight: 700 }}>FinAnalyser</div>
        <div style={{ fontSize: 68, fontWeight: 800, lineHeight: 1.1, marginTop: 24, maxWidth: 980 }}>
          {en ? "AI-powered analysis of company earnings" : "Análise de resultados de empresas com IA"}
        </div>
        <div style={{ fontSize: 32, color: "#9ca3af", marginTop: 32 }}>
          {en ? "Official releases · Earnings calls · Side-by-side comparison" : "Releases oficiais · Calls de resultados · Comparação lado a lado"}
        </div>
      </div>
    ),
    size,
  );
}
