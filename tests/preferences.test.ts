import test from 'node:test';
import assert from 'node:assert/strict';
import { createFeedback, mergeFeedback, type FeedbackRecord } from '../src/logic/feedback';
import { emptyExplicit, inferPreferences, preferenceAdjustments, resetInferred, ADJ, type Preferences } from '../src/logic/preferences';
import type { Item } from '../src/types';

const item = (id: string, color: string, over: Partial<Item> = {}): Item => ({ id, name: id, category: 'top', part: 'top', color, dressiness: 2, occasions: ['work'], available: true, ...over });
const items = new Map([item('red1', 'red'), item('blk', 'black', { category: 'bottom', part: 'bottom' })].map((i) => [i.id, i]));
let n = 0;
const fb = (kind: FeedbackRecord['kind'], ids: string[], at: string, extra: Partial<FeedbackRecord> = {}) =>
  createFeedback({ id: `p${++n}`, kind, dateKey: '2026-12-01', entryKey: `e${n}`, itemIds: ids, rankerVersion: 'rules-1', recommendationVersion: 'r1', createdAt: at, ...extra });
const now = new Date('2026-12-01T12:00:00Z');
const prefs = (over: Partial<Preferences> = {}): Preferences => ({ explicit: emptyExplicit(), inferred: { colors: {}, items: {}, computedAt: now.toISOString() }, ...over });

test('infer: counts evidence, flags inferred, decays over time', () => {
  const recent = mergeFeedback([fb('worn', ['red1'], '2026-12-01T08:00:00Z'), fb('worn', ['red1'], '2026-11-30T08:00:00Z'), fb('worn', ['red1'], '2026-11-29T08:00:00Z')]);
  const p = inferPreferences(recent, items, now);
  assert.equal(p.colors.red.evidence, 3);
  assert.equal(p.colors.red.inferred, true);
  const old = mergeFeedback([fb('worn', ['red1'], '2026-06-01T08:00:00Z')]);
  assert.ok(inferPreferences(old, items, now).colors.red.weight < 0.2);
  assert.ok(p.colors.red.weight > 2.5);
});

test('infer: rejected is negative, replaced old/new, color reason only affects color level, unsaved cancels saved, reset works, unknown ids skipped', () => {
  const rej = mergeFeedback([fb('rejected', ['red1', 'blk'], '2026-12-01T08:00:00Z')]);
  assert.ok(inferPreferences(rej, items, now).colors.red.weight < 0);
  const rep = mergeFeedback([fb('replaced_item', ['red1', 'blk'], '2026-12-01T08:00:00Z', { oldItemId: 'red1', newItemId: 'blk', reason: 'comfort' })]);
  const pr = inferPreferences(rep, items, now);
  assert.ok(pr.items.red1.weight < 0 && pr.items.blk.weight > 0);
  assert.equal(pr.colors.red, undefined);
  const s = fb('saved', ['red1'], '2026-12-01T08:00:00Z', { entryKey: 'same' });
  const u = fb('unsaved', ['red1'], '2026-12-01T09:00:00Z', { entryKey: 'same' });
  assert.deepEqual(inferPreferences(mergeFeedback([s, u]), items, now).colors, {});
  const w = mergeFeedback([fb('worn', ['red1', 'ghost'], '2026-12-01T08:00:00Z')]);
  assert.equal(inferPreferences(w, items, now).items.ghost, undefined);
  assert.deepEqual(inferPreferences(w, items, now, resetInferred(now).resetAt).colors, {});
});

test('adjustments: bounded, pure, explicit penalties', () => {
  const cand = { items: [item('a', 'red'), item('b', 'red'), item('c', 'red')] };
  const frozen = JSON.stringify(cand);
  const ex = { ...emptyExplicit(), dislikedColors: ['red'], dislikedCategories: ['top' as const], formalityRange: { min: 1 as const, max: 1 as const } };
  const d = preferenceAdjustments(prefs({ explicit: ex }), cand, { occasion: 'work', dressiness: 2 });
  assert.ok(d < 0 && d >= -1);
  assert.equal(JSON.stringify(cand), frozen);
  assert.equal(preferenceAdjustments(prefs(), cand, { occasion: 'work', dressiness: 2 }), 0);
  assert.equal(preferenceAdjustments(prefs(), { items: [] }, { occasion: 'work', dressiness: 2 }), 0);
  const huge: Preferences = { explicit: { ...emptyExplicit(), likedColors: ['red'] }, inferred: { colors: {}, items: { a: { weight: 1e9, evidence: 99, inferred: true } }, computedAt: '' } };
  const up = preferenceAdjustments(huge, cand, { occasion: 'work', dressiness: 2 });
  assert.ok(up <= ADJ.total && up > 0 && up <= ADJ.explicitLiked + ADJ.inferredCap);
});

test('adjustments: explicit overrides inferred; low evidence ignored', () => {
  const cand = { items: [item('a', 'red')] };
  const inf = (evidence: number) => ({ colors: { red: { weight: 10, evidence, inferred: true as const } }, items: {}, computedAt: '' });
  assert.ok(preferenceAdjustments({ explicit: emptyExplicit(), inferred: inf(5) }, cand, { occasion: 'work', dressiness: 2 }) > 0);
  assert.equal(preferenceAdjustments({ explicit: emptyExplicit(), inferred: inf(2) }, cand, { occasion: 'work', dressiness: 2 }), 0);
  const dis = preferenceAdjustments({ explicit: { ...emptyExplicit(), dislikedColors: ['red'] }, inferred: inf(5) }, cand, { occasion: 'work', dressiness: 2 });
  assert.equal(dis, -ADJ.explicitColor); // inferred "likes red" cannot cancel the explicit dislike
});

test('hostile keys and corrupt weights cannot pollute prototypes or poison a score', async () => {
  const { inferPreferences, preferenceAdjustments } = await import('../src/logic/preferences');
  const { mergeFeedback, createFeedback } = await import('../src/logic/feedback');
  const rec = createFeedback({ id: 'f1', kind: 'worn', dateKey: '2026-12-01', entryKey: 'free', itemIds: ['__proto__'], rankerVersion: 'rules-1', recommendationVersion: 'rec-1', context: { occasion: 'casual', weather: { band: 'mild', rain: false } } } as never, new Date('2026-12-01T08:00:00Z'));
  const inf = inferPreferences(mergeFeedback([rec]), new Map([['__proto__', { id: '__proto__', color: '__proto__', category: 'top', dressiness: 1 } as never]]), new Date('2026-12-02T00:00:00Z'));
  assert.equal(({} as Record<string, unknown>).weight, undefined);
  assert.ok(inf);
  const bad = { explicit: {}, inferred: { items: { a: { weight: NaN, evidence: 9, inferred: true } }, colors: {} } } as never;
  const v = preferenceAdjustments(bad, { items: [{ id: 'a', color: 'blue', category: 'top', dressiness: 1 } as never] }, {} as never);
  assert.ok(Number.isFinite(v));
});
