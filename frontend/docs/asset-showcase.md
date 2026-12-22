# Asset showcase (landing page)

Section `#dados`, right after "Your next analysis starts here". It shows what an account sees on a company's page: financial statements, multiples, an indicator's history and operating KPIs.

Files: `components/AssetShowcase.tsx`, its CSS module, `components/asset-showcase.json`, `lib/assetShowcase.test.mjs`. The KPI and history charts are the product's own `KpiCard` and `HistoryChart`.

## Where the numbers come from

- WEGE3's table, indicators and ROE history are the answers of the backend's own `statements`, `multiples` and `metric_history` for WEGE3, over the statements stored on December 22, 2026 (through September 30, 2026).
- Price: R$ 47.64, the close of December 21, 2026. The page shows both dates.
- KPIs: copied from `backend/data/operating_kpis.json`, which keeps the release sentence behind each number.
- Left out on purpose: dividends per share and the five-year EPS growth, which need data not checked here.

To refresh, run the same three functions again, update the JSON with its dates, and run `node lib/assetShowcase.test.mjs`. Write no number by hand.

## Reference

Fundamentei's landing page, for structure only: a real statements table first, then cards with a chart, a title and one line of text. No text, image, brand or code of theirs is used.
