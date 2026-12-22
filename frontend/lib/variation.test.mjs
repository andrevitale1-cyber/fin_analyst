import assert from 'node:assert/strict';
import { mood, variation } from './variation.ts';

const at = (year, value) => ({ end: `${year}-12-31`, value });
const near = (got, want) => assert.ok(Math.abs(got - want) < 0.05, `${got} is not ${want}`);

let v = variation('revenue', 'm', at(2020, 100), at(2024, 200));
assert.equal(v.unit, '%'); near(v.change, 100); near(v.yearly, 18.9);
v = variation('revenue', 'm', at(2023, 100), at(2024, 80));
near(v.change, -20); near(v.yearly, -20);  // one year: the same rate, leap year or not
v = variation('revenue', 'm', { end: '2024-12-29', value: 100 }, { end: '2025-12-28', value: 110 });
assert.equal(v.years, 1); near(v.yearly, 10);  // a 52-week year is a year
// The last twelve months: 280 days after the fiscal year, so the yearly rate goes by those 280 days.
v = variation('revenue', 'm', { end: '2025-12-28', value: 1180 }, { end: '2026-10-04', value: 1438 });
assert.ok(v.years < 1); near(v.change, 21.9); near(v.yearly, 29.4);
near(variation('eps', 'x', at(2023, 2), at(2024, 3)).change, 50);
assert.equal(variation('revenue', 'm', at(2020, 100), at(2024, 0)).change, -100);
assert.equal(variation('revenue', 'm', at(2020, 100), at(2024, 0)).yearly, null);

// Margins move in points, and net debt over EBITDA in turns.
v = variation('netMargin', 'pct', at(2020, 10), at(2024, 12.5));
assert.deepEqual([v.unit, v.change, v.yearly], ['pp', 2.5, 2.5 / 4]);
v = variation('netDebtEbitda', 'x', at(2020, 2), at(2024, -0.5));
assert.deepEqual([v.unit, v.change, v.yearly], ['x', -2.5, -2.5 / 4]);

// No percentage from zero or across it.
v = variation('netIncome', 'm', at(2020, -50), at(2024, 100));
assert.deepEqual([v.unit, v.change, v.why], ['value', 150, 'crossed']); assert.equal(v.yearly, null);
assert.equal(variation('netIncome', 'm', at(2020, 50), at(2024, -100)).why, 'crossed');
assert.deepEqual([variation('discontinued', 'm', at(2020, 0), at(2024, 7)).why, variation('discontinued', 'm', at(2020, 0), at(2024, 7)).change], ['zero', 7]);

// A deeper loss is not growth; a bigger investment is.
v = variation('netIncome', 'm', at(2020, -100), at(2024, -150));
assert.equal(v.deeper, true); near(v.change, 50); assert.equal(v.yearly, null);
v = variation('capex', 'm', at(2020, -100), at(2024, -200));
assert.equal(v.deeper, false); near(v.change, 100); near(v.yearly, 18.9);

// Single quarters: a yearly rate from 1Q to 1Q, none between seasons, however far apart.
const q = (end, value) => ({ end, value });
v = variation('revenue', 'm', q('2025-04-20', 100), q('2026-04-19', 130), true);
near(v.yearly, 30); assert.equal(v.why, null);
near(variation('revenue', 'm', q('2024-03-31', 100), q('2026-03-31', 144), true).yearly, 20);
for (const end of ['2025-06-30', '2026-06-30']) for (const kind of ['m', 'pct']) {
  v = variation(kind === 'm' ? 'revenue' : 'netMargin', kind, q('2025-03-31', 100), q(end, 142), true);
  assert.deepEqual([v.yearly, v.why], [null, 'season']); near(v.change, 42);
}
assert.equal(variation('netIncome', 'm', q('2025-03-31', -5), q('2025-06-30', 9), true).why, 'crossed');

for (const empty of [null, undefined, NaN]) assert.equal(variation('revenue', 'm', at(2020, empty), at(2024, 1)), null);

assert.equal(mood('revenue', 5), 1);
assert.equal(mood('netIncome', -5), -1);
assert.equal(mood('netDebt', 5), -1);
assert.equal(mood('netDebtEbitda', -1), 1);
assert.equal(mood('capex', -5), 0);
assert.equal(mood('revenue', 0), 0);
console.log('Variation checks passed.');
