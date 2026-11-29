/**
 * Bridge to the app's TypeScript recommender (src/logic/recommend.ts). READ-ONLY: src/ is imported, never modified.
 * stdin : {"requests":[{"occasion","band","outfit":[{"id","category","color","dressiness","occasions","weather"?}]}]}
 * stdout: {"scores":[{"score":number,"mode":"exact|approx|approx_penalised","detail":{...}}]}
 *
 * What is reused verbatim: `rankOutfits` (the real scoring closure, when the outfit is exactly one valid combination
 * of its own eligible pieces), plus the exported helpers `eligible`, `colorScore`, `weatherOf`, `layerNeed`,
 * `defaultDressiness`. What is NOT exported: the per-outfit `score` closure itself, so for outfits that are not a
 * single valid combination the bridge re-implements the same formula with the same constants ("approx").
 * See ranker/README.md ("Baseline") for the exact list.
 */
import { eligible, colorScore, weatherOf, layerNeed, rankOutfits } from '../../../src/logic/recommend';
import { defaultDressiness } from '../../../src/logic/classify';

type Raw = { id: string; category: string; color: string; dressiness: number; occasions: string[]; weather?: string[] };
type Req = { occasion: string; band: 'hot' | 'mild' | 'cold'; outfit: Raw[] };

const TEMP: Record<string, number> = { hot: 30, mild: 21, cold: 8 };
const PART: Record<string, string> = { top: 'top', bottom: 'bottom', dress: 'full', shoes: 'shoes', outerwear: 'layer' };

function toItems(outfit: Raw[]): any[] {
  let active = 0;
  return outfit.map((r) => {
    let part = PART[r.category];
    if (r.category === 'activewear') part = active++ % 2 === 0 ? 'top' : 'bottom'; // ambiguous in the data: first = top, second = bottom
    return { id: r.id, name: r.id, category: r.category, part, color: r.color, dressiness: r.dressiness, occasions: r.occasions, weather: r.weather, available: true };
  });
}

function scoreOne(q: Req) {
  const occasion = q.occasion as any;
  const w = { temp: TEMP[q.band], band: q.band, source: 'manual' as const };
  const dressiness = (defaultDressiness as any)[occasion] as number;
  const all = toItems(q.outfit);
  const layers = all.filter((i) => i.category === 'outerwear');
  const main = all.filter((i) => i.category !== 'outerwear');
  const parts = main.map((i) => i.part).sort().join(',');
  const complete = parts === 'bottom,shoes,top' || parts === 'full,shoes';
  const inelig = main.filter((i) => !eligible(i, occasion)).length;

  let base: number;
  let mode: 'exact' | 'approx' | 'approx_penalised';
  if (main.length && inelig === 0 && complete) {
    const r = rankOutfits({ items: main, occasion, dressiness, history: [], today: '2026-01-01', weather: w } as any);
    if (r.ranked.length === 1 && r.ranked[0].items.length === main.length) {
      base = r.ranked[0].score; mode = 'exact';
    } else { base = approx(main, occasion, dressiness, q.band); mode = 'approx'; }
  } else {
    // Same formula (constants copied from recommend.ts `score`), plus a penalty the app never needs because it
    // filters ineligible/incomplete outfits out before ranking.
    base = approx(main, occasion, dressiness, q.band) - 4 * inelig - (complete ? 0 : 4);
    mode = 'approx_penalised';
  }
  // Layer: the app chooses it separately and only FLAGS a missing required layer. Bridge extension (not TS logic):
  const need = layerNeed(occasion, w as any, 12);
  const layer = layers.length > 0;
  const layerDelta = need === 'required' ? (layer ? 1 : -1.5) : need === 'optional' ? (layer ? 0.25 : 0) : 0;
  return { score: base + layerDelta, mode, detail: { base, layerNeed: need, layerDelta, ineligible: inelig, complete } };
}

function approx(items: any[], occasion: string, reqDress: number, band: string): number {
  const n = items.length;
  if (!n) return -10;
  const pairs = (n * (n - 1)) / 2;
  let s = pairs ? colorScore(items) / pairs : 0;
  for (const it of items) {
    let a = 0;
    a -= Math.abs(it.dressiness - reqDress) * 0.5;
    a += (weatherOf(it) as string[]).includes(band) ? 1.5 : -3;
    if (it.part === 'full' && (occasion === 'evening' || occasion === 'formal')) a += 1.5;
    s += a / n;
  }
  return s;
}

async function main() {
  const chunks: Buffer[] = [];
  for await (const c of process.stdin) chunks.push(c as Buffer);
  const input = JSON.parse(Buffer.concat(chunks).toString('utf8')) as { requests: Req[] };
  const scores = input.requests.map(scoreOne);
  process.stdout.write(JSON.stringify({ scores }));
}
main();
