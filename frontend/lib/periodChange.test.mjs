import assert from 'node:assert/strict';
import { change, earlier, shortValues, unevenQuarters } from './periodChange.ts';

const near = (got, want) => assert.ok(Math.abs(got - want) < 0.05, `${got} is not ${want}`);

// CAVA's restaurants: 500 against 415 a year before is the 20.5% in its release, and 476 a quarter before.
near(change(500, 415, false), 20.5);
near(change(500, 476, false), 5.0);
near(change(3.1, 1.9, true), 1.2);
assert.equal(change(0, 10, false), -100);
for (const [now, before] of [[5, null], [undefined, 5], [5, 0], [5, -3], [-5, 3], [NaN, 1]]) assert.equal(change(now, before, false), null);
near(change(-2, 1, true), -3);  // a margin can cross zero in points

const rows = ['2025-04-20', '2025-07-13', '2025-10-05', '2025-12-28', '2026-04-19'].map(end => ({ end }));
assert.equal(earlier(rows, rows[4], 'yoy'), rows[0]);
assert.equal(earlier(rows, rows[4], 'qoq'), rows[3]);
assert.equal(earlier(rows, rows[3], 'yoy'), undefined);
assert.equal(earlier([rows[0], rows[2]], rows[2], 'qoq'), undefined);  // a missing quarter is not skipped over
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
console.log('ok');
