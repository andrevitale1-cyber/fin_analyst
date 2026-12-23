import assert from 'node:assert/strict';
import { axisScale, tickTexts } from './chartScale.ts';

const pt = (nums, intervals = 4, percent = false) => tickTexts(axisScale(nums, intervals).ticks, false, percent);
const en = (nums, intervals = 4) => tickTexts(axisScale(nums, intervals).ticks, true);

// The next tick closes the axis when the tallest column almost reaches it; otherwise that column passes the last one.
assert.deepEqual(axisScale([462, 200], 4), { lo: 0, hi: 500, ticks: [0, 100, 200, 300, 400, 500] });
assert.deepEqual(axisScale([438, 200], 4), { lo: 0, hi: 438, ticks: [0, 100, 200, 300, 400] });
assert.deepEqual(axisScale([500], 4).ticks.at(-1), 500);
assert.deepEqual(axisScale([-7.7, 29.3], 4), { lo: -10, hi: 30, ticks: [-10, 0, 10, 20, 30] });
assert.deepEqual(axisScale([-177, -42], 4), { lo: -177, hi: 0, ticks: [-150, -100, -50, 0] });
for (const none of [[], [0], [0, 0]]) assert.deepEqual(axisScale(none, 4), { lo: 0, hi: 1, ticks: [0] });

// Any size, any sign: round steps, zero among the ticks, everything inside, about as many intervals as asked.
for (let i = 0; i < 4000; i++) {
  const size = 10 ** (i % 27 - 9), nums = Array.from({ length: 1 + i % 12 }, (_, k) => (Math.sin(i * 7.3 + k * 2.1) + (i % 3 - 1)) * size), intervals = 2 + i % 4;
  const { lo, hi, ticks } = axisScale(nums, intervals), step = ticks[1] - ticks[0], first = step / 10 ** Math.floor(Math.log10(step * 1.0001));
  assert.ok([1, 2, 2.5, 5].some(f => Math.abs(first - f) < 1e-6), `step ${step}`);
  assert.ok(ticks.includes(0) && lo <= Math.min(0, ...nums) && hi >= Math.max(0, ...nums) && ticks[0] >= lo && ticks.at(-1) <= hi);
  assert.ok(Math.abs(ticks.length - 1 - intervals) <= 2, `${ticks.length - 1} intervals, not ${intervals}`);
  assert.ok((hi - lo) * 0.83 <= Math.max(0, ...nums) - Math.min(0, ...nums) + 1e-12 * size, 'the columns keep their height');
  assert.equal(new Set(tickTexts(ticks, true)).size, ticks.length);
}

assert.deepEqual(pt([438e6]), ['0', '100 mi', '200 mi', '300 mi', '400 mi']);
assert.deepEqual(pt([1.78e9]), ['0', '0,5 bi', '1,0 bi', '1,5 bi']);
assert.deepEqual(en([1.78e9]), ['0', '0.5B', '1.0B', '1.5B']);
assert.deepEqual(pt([1.02e9]), ['0', '0,25 bi', '0,50 bi', '0,75 bi', '1,00 bi']);  // one scale, not 750 mi and then 1 bi
assert.deepEqual(en([438e6]), ['0', '100M', '200M', '300M', '400M']);
assert.deepEqual(pt([44146]), ['0', '10 mil', '20 mil', '30 mil', '40 mil']);
assert.deepEqual(en([44146]), ['0', '10K', '20K', '30K', '40K']);
assert.deepEqual(pt([10585]), ['0', '2.500', '5.000', '7.500', '10.000']);
assert.deepEqual(pt([3206]), ['0', '1.000', '2.000', '3.000']);
assert.deepEqual(pt([-8, 16.4], 4, true), ['-10%', '-5%', '0%', '5%', '10%', '15%']);
assert.deepEqual(pt([0.004], 4, true), ['0%', '0,001%', '0,002%', '0,003%', '0,004%']);
assert.deepEqual(pt([3.2e12]), ['0', '1 tri', '2 tri', '3 tri']);
assert.deepEqual(pt([0]), ['0']);
console.log('ok');
