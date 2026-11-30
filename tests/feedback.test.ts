import test from 'node:test';
import assert from 'node:assert/strict';
import { createFeedback, mergeFeedback, applyFeedback, entryState, parseFeedback, exportPersonalJudgments, type FeedbackRecord, type TrainingConsent } from '../src/logic/feedback';

const ctx = { occasion: 'work' as const, weather: { band: 'mild' as const, rain: false } };
let n = 0;
const mk = (kind: FeedbackRecord['kind'], ids: string[], at: string, extra: Partial<FeedbackRecord> = {}) =>
  createFeedback({ id: `id${String(++n).padStart(3, '0')}`, kind, dateKey: '2026-12-01', entryKey: 'free', itemIds: ids, rankerVersion: 'rules-1', recommendationVersion: 'rec-1', context: ctx, createdAt: at, ...extra });

test('create/parse: validates and rejects bad records', () => {
  const r = mk('worn', ['a', 'b'], '2026-12-01T08:00:00Z');
  assert.equal(r.schemaVersion, 1);
  assert.equal(parseFeedback({ ...r, kind: 'bogus' }), null);
  assert.equal(parseFeedback({ ...r, itemIds: [] }), null);
  assert.equal(parseFeedback({ ...r, itemIds: ['a', 'a'] }), null);
  assert.equal(parseFeedback({ ...r, schemaVersion: 2 }), null);
  assert.equal(parseFeedback({ ...r, oldItemId: 'a' }), null); // replaced fields only on replaced_item
  assert.equal(parseFeedback({ ...r, createdAt: 'yesterday' }), null);
  assert.throws(() => mk('replaced_item', ['a'], '2026-12-01T08:00:00Z', { oldItemId: 'zzz', newItemId: 'c' }));
  const rep = mk('replaced_item', ['a', 'b'], '2026-12-01T08:00:00Z', { oldItemId: 'a', newItemId: 'c', reason: 'color' });
  assert.equal(rep.reason, 'color');
  assert.equal(parseFeedback({ ...rep, reason: 'mood' }), null);
});

test('merge: idempotent, commutative, associative; devices converge', () => {
  const a = [mk('saved', ['a'], '2026-12-01T08:00:00Z'), mk('rejected', ['b'], '2026-12-01T08:01:00Z')];
  const b = [mk('worn', ['a'], '2026-12-01T09:00:00Z'), a[0]];
  const c = [mk('unsaved', ['a'], '2026-12-01T10:00:00Z')];
  const ab = mergeFeedback(a, b);
  assert.deepEqual(ab, mergeFeedback(b, a));
  assert.deepEqual(ab, mergeFeedback(ab, ab));
  assert.deepEqual(mergeFeedback(mergeFeedback(a, b), c), mergeFeedback(a, mergeFeedback(b, c)));
  assert.equal(ab.length, 3);
  const r = a[0];
  assert.deepEqual(applyFeedback(applyFeedback([], r), r), [r]); // applying twice = once
});

test('merge: repeated rejects are all kept (no LWW loss); invalid dropped; id clash deterministic', () => {
  const r1 = mk('rejected', ['a'], '2026-12-01T08:00:00Z');
  const r2 = mk('rejected', ['a'], '2026-12-01T08:00:00Z');
  assert.equal(mergeFeedback([r1], [r2]).length, 2);
  assert.equal(mergeFeedback([{ junk: 1 }, r1]).length, 1);
  const x = { ...r1, itemIds: ['q'] };
  assert.deepEqual(mergeFeedback([r1], [x]), mergeFeedback([x], [r1]));
});

test('entryState: latest saved/unsaved wins regardless of arrival order', () => {
  const s = mk('saved', ['a'], '2026-12-01T08:00:00Z');
  const u = mk('unsaved', ['a'], '2026-12-01T09:00:00Z');
  assert.equal(entryState(mergeFeedback([u], [s]), '2026-12-01', 'free').saved, false);
  assert.equal(entryState(mergeFeedback([s]), '2026-12-01', 'free').saved, true);
  const w = mk('worn', ['a'], '2026-12-01T09:00:00Z');
  assert.equal(entryState(mergeFeedback([w]), '2026-12-01', 'free').worn, true);
});

const consent: TrainingConsent = { granted: true, version: 'tc-1', at: '2026-12-01T00:00:00Z' };
const log = () => mergeFeedback([mk('worn', ['t1', 'b1', 's1'], '2026-12-01T08:00:00Z'), mk('rejected', ['t2', 'b1', 's1'], '2026-12-01T07:00:00Z'), mk('rejected', ['t3', 'b1', 's1'], '2026-12-01T07:30:00Z')]);

test('export: no consent => nothing', () => {
  const l = log();
  assert.deepEqual(exportPersonalJudgments(l, undefined, 'me'), []);
  assert.deepEqual(exportPersonalJudgments(l, null, 'me'), []);
  assert.deepEqual(exportPersonalJudgments(l, { ...consent, granted: false }, 'me'), []);
  assert.deepEqual(exportPersonalJudgments(l, { ...consent, version: '' }, 'me'), []);
  assert.deepEqual(exportPersonalJudgments(l, { ...consent, at: 'x' }, 'me'), []);
});

test('export: consent => decisive pairs, personal source, deterministic; pre-consent and context-less records excluded', () => {
  const l = log();
  const j = exportPersonalJudgments(l, consent, 'me');
  assert.equal(j.length, 2);
  for (const x of j) {
    assert.equal(x.annotation_source, 'user_personal');
    assert.equal(x.annotator_id, 'user:me');
    assert.ok(x.choice === 'a' || x.choice === 'b');
    const winner = x.choice === 'a' ? x.outfit_a : x.outfit_b;
    assert.deepEqual(winner, ['b1', 's1', 't1']);
    assert.match(x.id, /^j_[0-9a-f]{12}$/);
  }
  assert.deepEqual(exportPersonalJudgments(l, consent, 'me'), j);
  assert.deepEqual(exportPersonalJudgments(l, { ...consent, at: '2026-12-02T00:00:00Z' }, 'me'), []);
  const noCtx = l.map((r) => { const { context, ...rest } = r; return rest as FeedbackRecord; });
  assert.deepEqual(exportPersonalJudgments(noCtx, consent, 'me'), []);
  // only rejections, or an unsaved save, give no pair
  assert.deepEqual(exportPersonalJudgments(l.filter((r) => r.kind === 'rejected'), consent, 'me'), []);
  const s = mk('saved', ['t1'], '2026-12-01T08:00:00Z'); const u = mk('unsaved', ['t1'], '2026-12-01T08:05:00Z');
  assert.deepEqual(exportPersonalJudgments(mergeFeedback([s, u, mk('rejected', ['t9'], '2026-12-01T08:06:00Z')]), consent, 'me'), []);
});

test('export: consent time compares instants, not strings (offsets and fractions)', () => {
  const c: TrainingConsent = { granted: true, version: 'tc-1', at: '2026-12-01T10:00:00Z' };
  // 11:00+02:00 is 09:00Z: BEFORE consent, must not be exported although it sorts after as a string
  const before = mergeFeedback([mk('worn', ['t1', 'b1', 's1'], '2026-12-01T11:00:00+02:00'), mk('rejected', ['t2', 'b1', 's1'], '2026-12-01T11:00:00+02:00')]);
  assert.deepEqual(exportPersonalJudgments(before, c, 'me'), []);
  // 10:00:00.500Z is AFTER consent although '...00.500Z' sorts before '...00Z' as a string
  const after = mergeFeedback([mk('worn', ['t1', 'b1', 's1'], '2026-12-01T10:00:00.500Z'), mk('rejected', ['t2', 'b1', 's1'], '2026-12-01T10:00:00.500Z')]);
  assert.equal(exportPersonalJudgments(after, c, 'me').length, 1);
});

test('export: annotator must be an opaque id (no names or emails)', () => {
  const l = mergeFeedback([mk('worn', ['t1', 'b1', 's1'], '2026-12-02T08:00:00Z'), mk('rejected', ['t2', 'b1', 's1'], '2026-12-02T07:00:00Z')]);
  assert.deepEqual(exportPersonalJudgments(l, consent, 'someone@example.com'), []);
  assert.deepEqual(exportPersonalJudgments(l, consent, 'Dana Levi'), []);
  assert.equal(exportPersonalJudgments(l, consent, 'u_8f3a').length, 1);
});
