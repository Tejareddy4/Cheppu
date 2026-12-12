// Is the camera held still on something with clear detail? Compares two small gray pictures taken a quarter second apart.
export const SIZE = { w: 320, h: 240 };
export const NEEDED = 5; // good pictures in a row, about 1.25 seconds
// ponytail: fixed limits on a 0 to 255 scale, not card detection. Phones differ: raise MOVE if it never fires, raise DETAIL if it fires on blurred or empty views.
const MOVE = 9;
const DETAIL = 4;

export function gray(rgba) {
  const out = new Float32Array(rgba.length / 4);
  for (let i = 0; i < out.length; i += 1) out[i] = 0.299 * rgba[i * 4] + 0.587 * rgba[i * 4 + 1] + 0.114 * rgba[i * 4 + 2];
  return out;
}

export function isReady(before, now, w = SIZE.w) {
  let move = 0;
  let detail = 0;
  for (let i = 0; i < now.length; i += 1) {
    move += Math.abs(now[i] - before[i]);
    if (i % w) detail += Math.abs(now[i] - now[i - 1]);
  }
  return move / now.length < MOVE && detail / now.length > DETAIL;
}
