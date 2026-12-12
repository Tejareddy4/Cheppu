import assert from 'node:assert/strict';
import test from 'node:test';
import { gray, isReady } from '../src/steady.js';

const W = 20;
// A picture of vertical stripes: sharp edges, shifted sideways by `shift` pixels.
const stripes = (shift = 0, dark = 0) => gray(Uint8ClampedArray.from({ length: W * 10 * 4 }, (_, i) => ((Math.floor(i / 4) % W + shift) % 4 < 2 ? 255 : dark)));

test('the ID photo is taken only when the picture is still and has detail', () => {
  assert.equal(isReady(stripes(), stripes(), W), true);
  assert.equal(isReady(stripes(), stripes(2), W), false); // moved
  assert.equal(isReady(stripes(0, 254), stripes(0, 254), W), false); // blank wall, or out of focus
});
