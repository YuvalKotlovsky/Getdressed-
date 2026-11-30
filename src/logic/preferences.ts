import type { Category, Dressiness, Item, Occasion } from '../types';
import { effectiveFeedback, type FeedbackRecord } from './feedback';

/**
 * Preferences = EXPLICIT (stated by the user) + INFERRED (derived from feedback, resettable).
 * See docs/FEEDBACK_MODEL.md.
 */
export interface ExplicitPreferences {
  dislikedColors: string[];
  likedColors: string[];
  dislikedCategories: Category[];
  /** inclusive window of dressiness the user wants to be shown */
  formalityRange?: { min: Dressiness; max: Dressiness };
}
export const emptyExplicit = (): ExplicitPreferences => ({ dislikedColors: [], likedColors: [], dislikedCategories: [] });

export interface InferredValue {
  /** decayed signed sum of signals (positive = liked) */
  weight: number;
  /** number of feedback records that contributed */
  evidence: number;
  /** always true: lets the UI label it "inferred" and offer a reset */
  inferred: true;
}
export interface InferredPreferences {
  colors: Record<string, InferredValue>;
  items: Record<string, InferredValue>;
  /** feedback created before this ISO time was ignored (user pressed reset) */
  resetAt?: string;
  computedAt: string;
}
export interface Preferences { explicit: ExplicitPreferences; inferred: InferredPreferences }

export const INFER = {
  halfLifeDays: 60,
  minEvidence: 3,
  signals: { worn: 1, saved: 0.5, rejectedPerItem: -0.25, replacedOld: -1, replacedNew: 0.5 },
} as const;

const DAY = 86_400_000;
const decay = (createdAt: string, now: number) => Math.pow(0.5, Math.max(0, now - Date.parse(createdAt)) / DAY / INFER.halfLifeDays);

/**
 * Pure derivation of inferred preferences from the (merged) feedback log; nothing is stored, so
 * "reset" = pass `resetAt` (records before it are ignored) and it cannot drift between devices.
 * `items` maps item id -> Item so colors can be looked up; unknown ids are skipped (item deleted).
 * A replaced_item with reason color/style also counts at color level; reasons weather/comfort/other only item level.
 */
export function inferPreferences(log: ReadonlyArray<FeedbackRecord>, items: ReadonlyMap<string, Item>, now: Date, resetAt?: string): InferredPreferences {
  const colors: Record<string, InferredValue> = Object.create(null); // ids/colors are user data: no prototype keys
  const byItem: Record<string, InferredValue> = Object.create(null);
  const bump = (map: Record<string, InferredValue>, key: string, w: number) => {
    const v = map[key] ?? (map[key] = { weight: 0, evidence: 0, inferred: true });
    v.weight += w;
    v.evidence += 1;
  };
  const t = now.getTime();
  for (const r of effectiveFeedback(log)) {
    if (resetAt && Date.parse(r.createdAt) < Date.parse(resetAt)) continue;
    const d = decay(r.createdAt, t);
    const apply = (id: string, w: number, colorLevel: boolean) => {
      const it = items.get(id);
      if (!it) return;
      bump(byItem, id, w * d);
      if (colorLevel && it.color) bump(colors, it.color, w * d);
    };
    if (r.kind === 'worn') r.itemIds.forEach((id) => apply(id, INFER.signals.worn, true));
    else if (r.kind === 'saved') r.itemIds.forEach((id) => apply(id, INFER.signals.saved, true));
    else if (r.kind === 'rejected') r.itemIds.forEach((id) => apply(id, INFER.signals.rejectedPerItem, true));
    else if (r.kind === 'replaced_item' && r.oldItemId && r.newItemId) {
      const colorLevel = r.reason === 'color' || r.reason === 'style';
      apply(r.oldItemId, INFER.signals.replacedOld, colorLevel);
      apply(r.newItemId, INFER.signals.replacedNew, colorLevel);
    }
  }
  return { colors: { ...colors }, items: { ...byItem }, ...(resetAt ? { resetAt } : {}), computedAt: now.toISOString() };
}

/** UI helper: reset inferred preferences (explicit ones are untouched). */
export const resetInferred = (now: Date): { resetAt: string } => ({ resetAt: now.toISOString() });

export interface AdjustmentContext { occasion: Occasion; dressiness: number }
export const ADJ = { explicitColor: 0.4, explicitCategory: 0.3, explicitLiked: 0.15, formality: 0.3, inferredPerItem: 0.2, inferredCap: 0.3, total: 1 } as const;

const clamp = (x: number, lim: number) => Math.max(-lim, Math.min(lim, x));
const squash = (w: number) => Math.tanh(w / 3); // (-1,1), smooth, bounded

/**
 * Small bounded score delta in [-1, 1] for an ALREADY ELIGIBLE candidate (to be added to a ranker score).
 *
 * HARD RULE: this is a RANKING signal only. It must never be used to decide eligibility, and a positive
 * delta must never make an ineligible outfit eligible (eligibility stays in recommend.ts and runs first;
 * the function never sees availability, occasion windows or completeness). A strongly disliked item can
 * lower an outfit but not remove it, so the closet is never "emptied" by a preference.
 *
 * Explicit beats inferred: for a color the user explicitly disliked/liked, inferred evidence for that color is ignored.
 * Inferred values count only with evidence >= INFER.minEvidence, are averaged per item and capped at ±0.3.
 * Deterministic and pure (no mutation, no clock).
 */
export function preferenceAdjustments(prefs: Preferences, candidate: { items: ReadonlyArray<Item> }, ctx: AdjustmentContext): number {
  const items = candidate.items;
  if (!items.length) return 0;
  const { explicit, inferred } = prefs;
  const dislikedColors = explicit.dislikedColors ?? [], likedColors = explicit.likedColors ?? [], dislikedCategories = explicit.dislikedCategories ?? [];
  let ex = 0;
  let inf = 0;
  for (const it of items) {
    const colorExplicit = dislikedColors.includes(it.color) || likedColors.includes(it.color);
    if (dislikedColors.includes(it.color)) ex -= ADJ.explicitColor;
    else if (likedColors.includes(it.color)) ex += ADJ.explicitLiked;
    if (dislikedCategories.includes(it.category)) ex -= ADJ.explicitCategory;
    if (explicit.formalityRange && (it.dressiness < explicit.formalityRange.min || it.dressiness > explicit.formalityRange.max)) ex -= ADJ.formality;
    const iv = inferred.items[it.id];
    if (iv && iv.evidence >= INFER.minEvidence) inf += squash(iv.weight) * ADJ.inferredPerItem;
    if (!colorExplicit) {
      const cv = inferred.colors[it.color];
      if (cv && cv.evidence >= INFER.minEvidence) inf += squash(cv.weight) * ADJ.inferredPerItem;
    }
  }
  void ctx; // reserved: per-occasion preferences later; kept in the signature so callers do not change
  const exAvg = ex / items.length;
  const infAvg = clamp(inf / items.length, ADJ.inferredCap);
  const out = clamp(exAvg + infAvg, ADJ.total);
  return Number.isFinite(out) ? out : 0; // a corrupt weight must never poison a ranking
}
