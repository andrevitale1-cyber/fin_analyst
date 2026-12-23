import assert from 'node:assert/strict';
import { change, earlier, everyPeriod, firstShown, gap, newBasis, restated, shortValues, unevenQuarters, yearBefore } from './periodChange.ts';

const near = (got, want) => assert.ok(Math.abs(got - want) < 0.05, `${got} is not ${want}`);

// CAVA's restaurants: 500 against 415 a year before is the 20.5% in its release, and 476 a quarter before.
near(change(500, 415, false), 20.5);
near(change(500, 476, false), 5.0);
near(change(3.1, 1.9, true), 1.2);
assert.equal(change(0, 10, false), -100);
for (const [now, before] of [[5, null], [undefined, 5], [5, 0], [5, -3], [-5, 3], [NaN, 1]]) assert.equal(change(now, before, false), null);
near(change(-2, 1, true), -3);  // a margin can cross zero in points

// Broadcom lost money in fiscal 3Q24, so neither that quarter nor the same one a year later has a percentage.
assert.deepEqual([gap(-1.88, 3.3), gap(4.14, -1.88), gap(-2, -3), gap(null, 5), gap(5, undefined), gap(5, 0)], ['loss', 'turned', 'loss', 'none', 'none', 'none']);

const rows = ['2025-04-20', '2025-07-13', '2025-10-05', '2025-12-28', '2026-04-19'].map(end => ({ end }));
assert.equal(earlier(rows, rows[4], 'yoy'), rows[0]);
assert.equal(earlier(rows, rows[4], 'qoq'), rows[3]);
assert.equal(earlier(rows, rows[3], 'yoy'), undefined);
assert.equal(earlier([rows[0], rows[2]], rows[2], 'qoq'), undefined);  // a missing quarter is not skipped over

// Motiva in 1Q26: 4,376 against 4,595.9 as filed is -4.8%, and against the 3,904 of the new filing, without the airports, +12.1%.
const motiva = { revenue: 4376, ebitda: 2027, yearAgo: { revenue: 3904 } }, filed = { revenue: 4595.9, ebitda: 2221.3 };
near(change(motiva.revenue, yearBefore(motiva, filed, 'revenue'), false), 12.1);
assert.equal(yearBefore(motiva, filed, 'ebitda'), 2221.3);  // a line the filing doesn't restate keeps the number it had
assert.equal(yearBefore(motiva, undefined, 'revenue'), undefined);  // a year the plan doesn't show gives no change
assert.equal(yearBefore({ revenue: 5 }, filed, 'revenue'), 4595.9);
assert.equal(yearBefore({ revenue: 5246, yearAgo: { revenue: null } }, filed, 'revenue'), null);  // no filing gives that year on the new basis
assert.equal(restated(4376, 3904, 4595.9, false), true);
assert.equal(restated(4376, 4590, 4595.9, false), false);
assert.equal(restated(4376, 3904, -3, false), true);  // the filed number gave no percentage
assert.equal(restated(null, 3904, 4595.9, false), false);

// Motiva sold its airports in December 2025: 4Q25 doesn't compare with 3Q25, and 1Q26 does with 4Q25.
const sold = [['2024-12-31', 6212.8], ['2025-03-31', 4595.9], ['2025-09-30', 6347.1], ['2025-12-31', 5245.6, null], ['2026-03-31', 4376, 3904]].map(([end, revenue, ago]) => ({ end, revenue, ...(ago === undefined ? {} : { yearAgo: { revenue: ago } }) }));
assert.deepEqual(sold.map(r => newBasis(sold, r, 'revenue')), [false, false, false, true, false]);
assert.equal(newBasis(sold.map(r => r.yearAgo ? { ...r, yearAgo: { revenue: 4590 } } : r), sold[1], 'revenue'), false);

assert.equal(newBasis([sold[2], { end: '2025-12-31', revenue: 5245.6, newBasis: ['revenue'] }], { end: '2025-12-31', revenue: 5245.6, newBasis: ['revenue'] }, 'revenue'), true);  // the free plan
const margins = [['2024-12-31', 10], ['2025-09-30', 10], ['2025-12-31', 11, 10.4]].map(([end, m, ago]) => ({ end, m, ...(ago ? { yearAgo: { m: ago } } : {}) }));
assert.deepEqual([newBasis(margins, margins[2], 'm', true), newBasis(margins, margins[2], 'm')], [false, true]);

const ttm = { end: '2026-04-19', ttm: true };
assert.equal(earlier([...rows, ttm], ttm, 'yoy'), undefined);
assert.deepEqual(unevenQuarters(rows), [12, 16]);
assert.equal(unevenQuarters(['2025-03-31', '2025-06-30', '2025-09-30', '2025-12-31'].map(end => ({ end }))), null);
assert.equal(unevenQuarters([]), null);

assert.deepEqual(shortValues([438.2e6, 331.8e6, null], true), { texts: ['438', '332', ''], scale: 'millions' });
assert.deepEqual(shortValues([1.18e9, 0.964e9], false), { texts: ['1,18', '0,96'], scale: 'bilhões' });
assert.deepEqual(shortValues([2.5e9, 3e9], true).texts, ['2.5', '3.0']);
assert.deepEqual(shortValues([500, 476], true), { texts: ['500', '476'], scale: '' });
assert.deepEqual(shortValues([45231], false).texts, ['45.231']);
assert.deepEqual(shortValues([-120e6, 0.4e6, 0], true).texts, ['-120', '0.4', '0']);
// Microsoft Cloud: four quarters only to compare with, then the ones shown, each with its change.
const cloud = [33.7, 35.1, 36.8, 38.9, 40.9, 42.4, 46.7, 49.1, 51.5, 54.5, 59.3, 63.9], has = cloud.map((_, i) => i >= 4);
assert.equal(firstShown(cloud, has), 4);
assert.equal(firstShown(cloud.slice(0, 7), has.slice(0, 7)), 0);  // three with a change are too few for a chart
assert.equal(firstShown([null, null, 5, 6, 7], Array(5).fill(false)), 2);  // empty quarters before the first number
assert.equal(firstShown([5, 6, 7], Array(3).fill(false)), 0);
assert.equal(firstShown([], []), 0);

const quarters = [['2025-03-31', 2025, 1], ['2025-12-31', 2025, 4], ['2026-03-31', 2026, 1]].map(([end, fiscalYear, fiscalQuarter]) => ({ end, fiscalYear, fiscalQuarter }));
assert.deepEqual(everyPeriod(quarters, true).map(r => [r.fiscalYear, r.fiscalQuarter, !!r.gap]), [[2025, 1, false], [2025, 2, true], [2025, 3, true], [2025, 4, false], [2026, 1, false]]);
assert.deepEqual(everyPeriod(rows, true), rows);  // 16 weeks is a long quarter, not a missing one
assert.deepEqual(everyPeriod([{ end: '2015-12-31' }, { end: '2018-12-31' }, { end: '2019-12-31' }], false).map(r => r.end.slice(0, 4)), ['2015', '2016', '2017', '2018', '2019']);
assert.deepEqual(everyPeriod([{ end: '2023-07-31' }, { end: '2024-12-31' }], false).length, 2);  // moved its year end
assert.deepEqual(everyPeriod([], true), []);
console.log('ok');
