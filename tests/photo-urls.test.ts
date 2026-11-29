import test from 'node:test';
import assert from 'node:assert/strict';
import { PHOTO_REFRESH_MS, PHOTO_TTL_S, createPhotoUrlCache, photoRetryMs } from '../src/cloud/photoUrls';

const P = 'u/i/p.jpg';

test('a signed URL is reused until shortly before it expires, then renewed (long-open session)', async () => {
  let t = 0, n = 0;
  const c = createPhotoUrlCache(async (p) => `${p}?v=${++n}`, () => t);
  assert.equal(await c.get(P), `${P}?v=1`);
  t = 30 * 60 * 1000;
  assert.equal(await c.get(P), `${P}?v=1`);
  t = (PHOTO_TTL_S - 590) * 1000; // inside the safety margin: an hour-old URL must not be handed out
  assert.equal(await c.get(P), `${P}?v=2`);
  assert.ok(PHOTO_REFRESH_MS < PHOTO_TTL_S * 1000);
});

test('regression: a failed lookup (offline) is not remembered, the next call retries', async () => {
  let fail = true, calls = 0;
  const c = createPhotoUrlCache(async (p) => { calls++; if (fail) throw new Error('offline'); return `${p}?ok`; });
  assert.equal(await c.get(P), undefined);
  assert.equal(await c.get(P), undefined);
  fail = false;
  assert.equal(await c.get(P), `${P}?ok`);
  assert.equal(calls, 3);
});

test('force renews a URL that is still "valid" but whose image failed to load; concurrent calls share one request', async () => {
  let n = 0;
  const c = createPhotoUrlCache(async (p) => `${p}?v=${++n}`);
  const [a, b] = await Promise.all([c.get(P), c.get(P)]);
  assert.equal(a, b); assert.equal(n, 1);
  assert.equal(await c.get(P, true), `${P}?v=2`);
  assert.equal(await c.get(P), `${P}?v=2`);
});

test('caches are independent (nothing carried over between accounts) and retry delay is capped', async () => {
  const a = createPhotoUrlCache(async () => 'A'), b = createPhotoUrlCache(async () => 'B');
  await a.get(P);
  assert.equal(await b.get(P), 'B');
  assert.deepEqual([1, 2, 3, 10].map(photoRetryMs), [5000, 10000, 20000, 60000]);
});
