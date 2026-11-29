import { COLORS } from '../theme';
import { daysDiff } from './dates';
import type { CalEvent, Category, HistoryEntry, Item, Occasion, Weather, WeatherPoint } from '../types';

/**
 * Ranking seam. Eligibility (availability, occasion/dressiness window, category completeness,
 * layer rules) is decided in recommend.ts BEFORE any ranker runs. A ranker only receives
 * already-valid candidates and may only reorder them (see docs/RANKING_INTERFACE.md).
 */
export interface RankingContext {
  occasion: Occasion;
  dressiness: number;
  weather: WeatherPoint;
  event?: CalEvent | null;
  now?: number;
  /** extra signals used by the rule ranker (a learned ranker may ignore them) */
  history?: HistoryEntry[];
  today?: string;
  usedToday?: Set<string>;
}

export interface CandidateOutfit {
  items: Item[];
}

export interface OutfitRanker {
  readonly version: string;
  /** One score per candidate, same order and length as `candidates`; higher is better. */
  score(candidates: CandidateOutfit[], ctx: RankingContext): number[];
}

const DEFAULT_WEATHER: Record<Category, Weather[]> = {
  top: ['hot', 'mild', 'cold'],
  bottom: ['hot', 'mild', 'cold'],
  dress: ['hot', 'mild', 'cold'],
  shoes: ['hot', 'mild', 'cold'],
  activewear: ['hot', 'mild', 'cold'],
  outerwear: ['mild', 'cold'],
};
export const weatherOf = (i: Item): Weather[] => (i.weather && i.weather.length ? i.weather : DEFAULT_WEATHER[i.category]);

function colorPairScore(a: string, b: string): number {
  const ca = COLORS[a];
  const cb = COLORS[b];
  if (!ca || !cb) return 0;
  if (a === b) return 0.5;
  if (ca.neutral && cb.neutral) {
    if ((a === 'black' && b === 'brown') || (a === 'brown' && b === 'black')) return -1;
    if ((a === 'black' && b === 'navy') || (a === 'navy' && b === 'black')) return -0.5;
    return 1;
  }
  if (ca.neutral || cb.neutral) return 1;
  return -1.5; // two different bright colours
}

export function colorScore(items: Item[]): number {
  let s = 0;
  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) s += colorPairScore(items[i].color, items[j].color);
  }
  return s;
}

function recencyPenalty(items: Item[], history: HistoryEntry[], today: string): number {
  let p = 0;
  for (const it of items) {
    for (const h of history) {
      if (!h.itemIds.includes(it.id)) continue;
      const ago = daysDiff(h.dateKey, today);
      if (ago >= 0 && ago <= 2) p += 3;
      else if (ago > 2 && ago <= 7) p += 1.5;
    }
  }
  return p;
}

/** The hand-written scoring formula (moved verbatim from recommend.ts). */
export function ruleScore(items: Item[], ctx: RankingContext): number {
  const band = ctx.weather.band;
  // Scores are averaged per item / per colour pair so 2-piece (dress) and 3-piece outfits compete fairly.
  const pairs = (items.length * (items.length - 1)) / 2;
  let s = pairs ? colorScore(items) / pairs : 0;
  for (const it of items) {
    let a = 0;
    if (it.favorite) a += 1;
    a -= Math.abs(it.dressiness - ctx.dressiness) * 0.5; // prefer pieces close to the requested dressiness
    a += weatherOf(it).includes(band) ? 1.5 : -3; // weather ranks after occasion/dressiness filtering
    if (ctx.usedToday?.has(it.id)) a -= 4;
    if (it.part === 'full' && (ctx.occasion === 'evening' || ctx.occasion === 'formal')) a += 1.5; // a dress is the natural going-out piece
    s += a / items.length;
  }
  s -= recencyPenalty(items, ctx.history ?? [], ctx.today ?? '') / items.length;
  return s;
}

export const ruleRanker: OutfitRanker = {
  version: 'rules-1',
  score: (candidates, ctx) => candidates.map((c) => ruleScore(c.items, ctx)),
};

export interface RankerRun {
  scores: number[];
  version: string;
  /** set when the chosen ranker was rejected and ruleRanker was used instead */
  fallback?: { requested: string; reason: string };
}

/** Run a ranker defensively: throw, NaN/non-finite or wrong length => ruleRanker. */
export function scoreWithFallback(ranker: OutfitRanker, candidates: CandidateOutfit[], ctx: RankingContext): RankerRun {
  let reason: string | undefined;
  try {
    const out = ranker.score(candidates, ctx);
    if (!Array.isArray(out) || out.length !== candidates.length) reason = 'length mismatch';
    else if (out.some((n) => typeof n !== 'number' || !Number.isFinite(n))) reason = 'non-finite score';
    else return { scores: out.slice(), version: ranker.version };
  } catch (e) {
    reason = `threw: ${e instanceof Error ? e.message : String(e)}`;
  }
  return { scores: ruleRanker.score(candidates, ctx), version: ruleRanker.version, fallback: { requested: ranker.version, reason } };
}
