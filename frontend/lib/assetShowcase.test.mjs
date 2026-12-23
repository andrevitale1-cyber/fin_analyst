import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// The landing page shows real numbers from a file: they must stay the ones the product shows, and add up.
const read = path => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const data = read('../components/asset-showcase.json'), kpis = read('../../backend/data/operating_kpis.json');
const near = (a, b, tolerance) => assert.ok(Math.abs(a - b) <= tolerance, `${a} is not ${b}`);

assert.equal(data.kpiCompanies, Object.keys(kpis).length);
for (const { symbol, kpi } of data.kpis) {
  const source = kpis[symbol].kpis.find(k => k.id === kpi.id);
  assert.deepEqual(kpi.points, source.points.map(({ year, quarter, value, yoy }) => ({ year, quarter, value, ...(yoy === undefined ? {} : { yoy }) })), symbol);
}
for (const row of [...data.annual, ...data.quarterly]) {
  near(row.ebitdaMargin, row.ebitda / row.revenue * 100, 0.001);
  near(row.netMargin, row.netIncome / row.revenue * 100, 0.001);
  near(row.freeCash, row.operatingCash + row.capex, 1);
}
const sum = field => data.quarterly.slice(-4).reduce((total, row) => total + row[field], 0), last = data.annual.at(-1), m = data.multiples;
assert.ok(last.ttm && last.end === data.balanceDate && data.quarterly.at(-1).end === data.balanceDate);
for (const field of ['revenue', 'ebitda', 'netIncome', 'operatingCash', 'capex', 'freeCash']) near(last[field], sum(field), 2);
near(m.psr, m.marketCap / last.revenue, 0.001);
near(m.evEbitda, (m.marketCap + last.netDebt) / last.ebitda, 0.001);
near(m.pFcl, m.marketCap / last.freeCash, 0.001);
near(m.cagrRevenue5y, ((data.annual.at(-2).revenue / data.annual.at(-7).revenue) ** 0.2 - 1) * 100, 0.001);
for (const [i, point] of data.roe.entries()) { assert.equal(point.time, data.annual[i].end); near(point.value, data.annual[i].roe, 0.001); }
console.log('The landing page numbers match their sources and add up.');
