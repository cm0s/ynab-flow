// Popover placement checks: run with `pnpm run test:flow` (node's built-in runner).
import test from 'node:test';
import assert from 'node:assert/strict';
import { anchorVisible, placePopover, EDGE, GAP } from './popover.ts';

const viewport = { width: 1000, height: 800 };

test('opens below the anchor when it fits', () => {
  const p = placePopover({ top: 100, bottom: 120, left: 300 }, viewport, { width: 430, height: 300 });
  assert.deepEqual(p, { side: 'below', top: 120 + GAP, left: 300, maxHeight: 800 - 120 - GAP - EDGE });
});

test('opens above the anchor on the last visible rows', () => {
  const p = placePopover({ top: 700, bottom: 720, left: 300 }, viewport, { width: 430, height: 300 });
  assert.equal(p.side, 'above');
  assert.equal(p.bottom, 800 - 700 + GAP);
  assert.equal(p.top, undefined);
  assert.equal(p.maxHeight, 700 - GAP - EDGE);
});

test('in a small window it takes the larger side and caps its height', () => {
  const small = { width: 1000, height: 400 };
  const above = placePopover({ top: 250, bottom: 270, left: 0 }, small, { width: 430, height: 600 });
  assert.equal(above.side, 'above');
  assert.equal(above.maxHeight, 250 - GAP - EDGE);
  const below = placePopover({ top: 120, bottom: 140, left: 0 }, small, { width: 430, height: 600 });
  assert.equal(below.side, 'below');
  assert.equal(below.maxHeight, 400 - 140 - GAP - EDGE);
});

test('never leaves the window sideways', () => {
  assert.equal(placePopover({ top: 0, bottom: 20, left: 900 }, viewport, { width: 430, height: 10 }).left, 1000 - 430 - EDGE);
  assert.equal(placePopover({ top: 0, bottom: 20, left: -5 }, viewport, { width: 430, height: 10 }).left, EDGE);
});

test('the anchor is visible only inside its clipping area', () => {
  const clip = { top: 100, bottom: 500 };
  assert.equal(anchorVisible({ top: 200, bottom: 220, left: 0 }, clip), true);
  assert.equal(anchorVisible({ top: 60, bottom: 90, left: 0 }, clip), false);
  assert.equal(anchorVisible({ top: 510, bottom: 530, left: 0 }, clip), false);
});
