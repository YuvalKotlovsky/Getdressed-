import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { buildWeek } from '../src/logic/week';
import { DemoCalendarProvider, demoModeData, demoItems } from './fixtures/demo';
import { buildOutfit, eligible, rankOutfits } from '../src/logic/recommend';
import type { RankInput } from '../src/logic/recommend';
import { ruleRanker, scoreWithFallback } from '../src/logic/ranking';
import type { OutfitRanker } from '../src/logic/ranking';

const NOW = new Date(2026, 10, 2, 8, 0, 0);
const input = (occasion: RankInput['occasion'], dressiness = 2, items = demoItems()): RankInput => ({
  items, occasion, dressiness, history: [], today: '2026-11-02',
  weather: { temp: 21, band: 'mild', source: 'season' },
});
const ids = (r: { items: { id: string }[] }) => r.items.map((i) => i.id).join('+');

test('ruleRanker reproduces the pre-refactor plans (baseline captured before the change)', async () => {
  const w = await buildWeek(new DemoCalendarProvider(() => NOW), demoModeData(), NOW);
  const rows = w.flatMap((d) => d.entries.map((e) => [d.dateKey, e.key, ids(e.outfit), e.outfit.layer?.id ?? '-', String(e.outfit.options)]));
  assert.deepEqual(rows, JSON.parse(readFileSync(new URL('./fixtures/ranking-baseline.json', import.meta.url), 'utf8')));
  assert.ok(w.flatMap((d) => d.entries).every((e) => e.outfit.rankerVersion === 'rules-1'));
});

test('explicit ruleRanker equals the default', () => {
  for (const occ of ['work', 'casual', 'evening', 'workout'] as const) {
    const a = rankOutfits(input(occ));
    const b = rankOutfits(input(occ), ruleRanker);
    assert.deepEqual(a.ranked.map((r) => [ids(r), r.score]), b.ranked.map((r) => [ids(r), r.score]));
  }
});

test('a custom ranker can reverse order and its version is recorded', () => {
  const reverse: OutfitRanker = { version: 'rev-1', score: (c) => c.map((_, i) => i) };
  const base = rankOutfits(input('work'));
  const rev = rankOutfits(input('work'), reverse);
  assert.equal(rev.rankerVersion, 'rev-1');
  assert.equal(rev.fallback, undefined);
  assert.equal(rev.ranked.length, base.ranked.length);
  assert.ok(rev.ranked.length > 1);
  assert.deepEqual([...rev.ranked.map(ids)].sort(), [...base.ranked.map(ids)].sort());
  const o = buildOutfit(input('work'), 0, null, reverse);
  assert.equal(o.rankerVersion, 'rev-1');
});

test('a ranker can never promote an ineligible or unavailable item', () => {
  const items = demoItems();
  const gone = items.find((i) => i.part === 'top' && i.occasions.includes('work'))!;
  gone.available = false;
  const spy: OutfitRanker = {
    version: 'spy-1',
    score(c) {
      for (const cand of c) for (const it of cand.items) assert.ok(it.available && eligible(it, 'work'), `ineligible ${it.id} reached ranker`);
      return c.map((_, i) => -i);
    },
  };
  const r = rankOutfits(input('work', 2, items), spy);
  assert.ok(r.ranked.length > 0);
  assert.ok(r.ranked.every((c) => c.items.every((i) => i.id !== gone.id && i.category !== 'activewear')));
  // a ranker that tries to inject extra candidates (longer output) is rejected, not trusted
  const greedy: OutfitRanker = { version: 'greedy-1', score: (c) => [...c.map(() => 1), 99] };
  const g = rankOutfits(input('work', 2, items), greedy);
  assert.equal(g.rankerVersion, 'rules-1');
  assert.ok(g.ranked.every((c) => c.items.every((i) => i.id !== gone.id)));
});

test('bad ranker output falls back to ruleRanker and reports it', () => {
  const base = rankOutfits(input('casual'));
  const bad: Record<string, OutfitRanker> = {
    nan: { version: 'nan-1', score: (c) => c.map(() => NaN) },
    inf: { version: 'inf-1', score: (c) => c.map(() => Infinity) },
    short: { version: 'short-1', score: () => [1] },
    throws: { version: 'throw-1', score: () => { throw new Error('boom'); } },
    notarray: { version: 'na-1', score: () => undefined as unknown as number[] },
  };
  for (const [k, r] of Object.entries(bad)) {
    const out = rankOutfits(input('casual'), r);
    assert.equal(out.rankerVersion, 'rules-1', k);
    assert.equal(out.fallback?.requested, r.version, k);
    assert.deepEqual(out.ranked.map(ids), base.ranked.map(ids), k);
    assert.equal(buildOutfit(input('casual'), 0, null, r).rankerVersion, 'rules-1', k);
  }
  const run = scoreWithFallback(bad.throws, [], { occasion: 'casual', dressiness: 1, weather: { temp: 21, band: 'mild', source: 'season' } });
  assert.match(run.fallback!.reason, /boom/);
});

test('missing-piece plans are unaffected by the ranker', () => {
  const only = demoItems().filter((i) => i.part !== 'shoes');
  const r = rankOutfits(input('work', 2, only), { version: 'x', score: (c) => c.map(() => 0) });
  assert.equal(r.ranked.length, 0);
  assert.ok(r.missing.includes('shoes'));
});
