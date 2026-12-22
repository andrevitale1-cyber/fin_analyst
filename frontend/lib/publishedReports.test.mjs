import assert from 'node:assert/strict';
import { FULL_REPORTS_ENABLED, PUBLISHED_REPORTS, publishedReportsForLocale, publishedReportForCompany } from './publishedReports.ts';

// Pages, sitemap, rewrites and lists all read PUBLISHED_REPORTS, so an empty list keeps every report off the site.
assert.equal(FULL_REPORTS_ENABLED, false);
assert.deepEqual(PUBLISHED_REPORTS, []);
for (const locale of ['pt', 'en']) {
  assert.deepEqual(publishedReportsForLocale(locale), []);
  for (const name of ['NVDA', 'NVIDIA Corporation', 'AAPL', 'Apple Inc.', 'MSFT']) assert.equal(publishedReportForCompany(name, locale), undefined);
}
console.log('Full reports are off in both languages.');
