// Memo proposal checks: run with `pnpm run test:flow` (node's built-in runner).
import test from 'node:test';
import assert from 'node:assert/strict';
import { appendMemo, MEMO_LIMIT } from './receipts.ts';

test('item text is appended to the memo after a separator', () => {
  assert.equal(appendMemo('WWW.OCHSNER-SPORT.CH, DIETIKON', 'Running shoes'), 'WWW.OCHSNER-SPORT.CH, DIETIKON · Running shoes');
  assert.equal(appendMemo('Gift for Léa', 'Bread, Milk'), 'Gift for Léa · Bread, Milk');
});

test('an empty memo takes the item text alone', () => {
  assert.equal(appendMemo('', 'Running shoes'), 'Running shoes');
  assert.equal(appendMemo(undefined, 'Running shoes'), 'Running shoes');
});

test('no proposal when the memo already contains the text or there is none', () => {
  assert.equal(appendMemo('OCHSNER · running  SHOES', 'Running shoes'), null);
  assert.equal(appendMemo('OCHSNER', ''), null);
  assert.equal(appendMemo('OCHSNER', null), null);
});

test('the memo is cut to the YNAB limit', () => {
  const out = appendMemo('x'.repeat(190), 'Running shoes and socks');
  assert.equal(out?.length, MEMO_LIMIT);
  assert.ok(out?.startsWith('x'.repeat(190) + ' · '));
});
