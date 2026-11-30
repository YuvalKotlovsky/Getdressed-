import type { Occasion, Weather } from '../types';

/**
 * Outfit feedback records (pure model, no storage/UI). See docs/FEEDBACK_MODEL.md.
 * Records are immutable events: merging two devices = union by id (see mergeFeedback).
 */
export const FEEDBACK_SCHEMA_VERSION = 1 as const;

export type FeedbackKind = 'worn' | 'saved' | 'rejected' | 'replaced_item' | 'unsaved';
export const FEEDBACK_KINDS: readonly FeedbackKind[] = ['worn', 'saved', 'rejected', 'replaced_item', 'unsaved'];
export type ReplaceReason = 'color' | 'style' | 'comfort' | 'weather' | 'other';
export const REPLACE_REASONS: readonly ReplaceReason[] = ['color', 'style', 'comfort', 'weather', 'other'];

/** Optional context captured when the outfit was shown; required only for training export. */
export interface FeedbackContext {
  occasion: Occasion;
  weather: { band: Weather; rain: boolean };
}

export interface FeedbackRecord {
  schemaVersion: 1;
  /** client-generated unique id (uuid); the merge key */
  id: string;
  kind: FeedbackKind;
  /** ISO-8601 */
  createdAt: string;
  /** YYYY-MM-DD of the plan day */
  dateKey: string;
  /** plan entry key (event id or `free`) */
  entryKey: string;
  /** item ids of the outfit shown to the user (for replaced_item: the outfit BEFORE the replacement) */
  itemIds: string[];
  /** Outfit.rankerVersion of the shown outfit (e.g. `rules-1`) */
  rankerVersion: string;
  /** version of the recommendation logic/plan that produced it */
  recommendationVersion: string;
  /** replaced_item only */
  oldItemId?: string;
  newItemId?: string;
  reason?: ReplaceReason;
  context?: FeedbackContext;
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const ISO_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$/;
const isStr = (v: unknown): v is string => typeof v === 'string' && v.length > 0 && v.length <= 200;

/** Strict validation of untrusted data (e.g. read back from storage or another device). Returns a clean copy or null. */
export function parseFeedback(raw: unknown): FeedbackRecord | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if (r.schemaVersion !== FEEDBACK_SCHEMA_VERSION) return null;
  if (!isStr(r.id) || !FEEDBACK_KINDS.includes(r.kind as FeedbackKind)) return null;
  if (typeof r.createdAt !== 'string' || !ISO_RE.test(r.createdAt) || Number.isNaN(Date.parse(r.createdAt))) return null;
  if (typeof r.dateKey !== 'string' || !DATE_RE.test(r.dateKey) || !isStr(r.entryKey)) return null;
  if (!Array.isArray(r.itemIds) || r.itemIds.length < 1 || r.itemIds.length > 8 || !r.itemIds.every(isStr)) return null;
  if (new Set(r.itemIds).size !== r.itemIds.length) return null;
  if (!isStr(r.rankerVersion) || !isStr(r.recommendationVersion)) return null;
  const out: FeedbackRecord = {
    schemaVersion: 1, id: r.id, kind: r.kind as FeedbackKind, createdAt: r.createdAt, dateKey: r.dateKey,
    entryKey: r.entryKey, itemIds: [...(r.itemIds as string[])], rankerVersion: r.rankerVersion, recommendationVersion: r.recommendationVersion,
  };
  if (out.kind === 'replaced_item') {
    if (!isStr(r.oldItemId) || !isStr(r.newItemId) || r.oldItemId === r.newItemId) return null;
    if (!out.itemIds.includes(r.oldItemId)) return null;
    out.oldItemId = r.oldItemId;
    out.newItemId = r.newItemId;
    if (r.reason !== undefined) {
      if (!REPLACE_REASONS.includes(r.reason as ReplaceReason)) return null;
      out.reason = r.reason as ReplaceReason;
    }
  } else if (r.oldItemId !== undefined || r.newItemId !== undefined || r.reason !== undefined) return null;
  if (r.context !== undefined) {
    const c = r.context as { occasion?: unknown; weather?: { band?: unknown; rain?: unknown } };
    const occ = ['work', 'workout', 'casual', 'evening', 'formal'];
    const bands = ['hot', 'mild', 'cold'];
    if (!c || !occ.includes(c.occasion as string) || !c.weather || !bands.includes(c.weather.band as string) || typeof c.weather.rain !== 'boolean') return null;
    out.context = { occasion: c.occasion as Occasion, weather: { band: c.weather.band as Weather, rain: c.weather.rain } };
  }
  return out;
}

/** Build a record. `id` and `now` are injected so tests are deterministic; the caller supplies a uuid. */
export function createFeedback(input: Omit<FeedbackRecord, 'schemaVersion' | 'createdAt'> & { createdAt?: string }, now: Date = new Date()): FeedbackRecord {
  const rec = parseFeedback({ ...input, schemaVersion: 1, createdAt: input.createdAt ?? now.toISOString() });
  if (!rec) throw new Error('invalid feedback record');
  return rec;
}

/** total order: createdAt, then id (deterministic on every device) */
export const compareFeedback = (a: FeedbackRecord, b: FeedbackRecord): number => {
  const ta = Date.parse(a.createdAt), tb = Date.parse(b.createdAt); // offsets and fractions compare by instant, not as strings
  return ta < tb ? -1 : ta > tb ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
};

const stable = (v: unknown): string =>
  Array.isArray(v) ? `[${v.map(stable).join(',')}]`
  : v && typeof v === 'object' ? `{${Object.keys(v as object).sort().map((k) => `${JSON.stringify(k)}:${stable((v as Record<string, unknown>)[k])}`).join(',')}}`
  : JSON.stringify(v);
const canon = (r: FeedbackRecord) => stable(r);

/**
 * MERGE = append-only set union keyed by `id`, returned sorted by (createdAt, id).
 * Commutative, associative and idempotent, so two devices converge whatever the sync order.
 * Invalid records are dropped. An id collision with different content (should never happen with uuids)
 * resolves deterministically to the lexicographically larger canonical JSON.
 *
 * Why not last-write-wins per (dateKey, entryKey, kind): LWW would silently lose repeated
 * `rejected`/`replaced_item` events (each is distinct training evidence) and needs trustworthy clocks
 * to pick a winner. With append-only, clocks only affect the DERIVED view (entryState), never data loss.
 */
export function mergeFeedback(...logs: ReadonlyArray<ReadonlyArray<unknown>>): FeedbackRecord[] {
  const byId = new Map<string, FeedbackRecord>();
  for (const log of logs) {
    for (const raw of log) {
      const rec = parseFeedback(raw);
      if (!rec) continue;
      const cur = byId.get(rec.id);
      if (!cur || canon(rec) > canon(cur)) byId.set(rec.id, rec);
    }
  }
  return [...byId.values()].sort(compareFeedback);
}

/** Idempotent apply of one record to a log. */
export const applyFeedback = (log: ReadonlyArray<FeedbackRecord>, rec: FeedbackRecord): FeedbackRecord[] => mergeFeedback(log, [rec]);

export interface EntryState {
  /** latest of saved/unsaved is `saved` */
  saved: boolean;
  worn: boolean;
  rejectedCount: number;
  replacements: FeedbackRecord[];
}

/** Derived, order-independent view of one plan entry (computed from the merged log). */
export function entryState(log: ReadonlyArray<FeedbackRecord>, dateKey: string, entryKey: string): EntryState {
  const recs = log.filter((r) => r.dateKey === dateKey && r.entryKey === entryKey).sort(compareFeedback);
  let saved = false;
  let worn = false;
  let rejectedCount = 0;
  const replacements: FeedbackRecord[] = [];
  for (const r of recs) {
    if (r.kind === 'saved') saved = true;
    else if (r.kind === 'unsaved') saved = false;
    else if (r.kind === 'worn') worn = true;
    else if (r.kind === 'rejected') rejectedCount++;
    else replacements.push(r);
  }
  return { saved, worn, rejectedCount, replacements };
}

/** Records that still count as evidence: a `saved` cancelled by a later `unsaved` for the same entry and item set is dropped. */
export function effectiveFeedback(log: ReadonlyArray<FeedbackRecord>): FeedbackRecord[] {
  const sorted = [...log].sort(compareFeedback);
  const out: FeedbackRecord[] = [];
  for (const r of sorted) {
    if (r.kind === 'unsaved') {
      for (let i = out.length - 1; i >= 0; i--) {
        const p = out[i];
        if (p.kind === 'saved' && p.dateKey === r.dateKey && p.entryKey === r.entryKey) { out.splice(i, 1); break; }
      }
    } else out.push(r);
  }
  return out;
}

// ---- Export of consented feedback as experiments/outfit-ranker judgments (DATA_FORMAT.md, schema_version 1) ----

/** Explicit, separate, versioned consent to use feedback for model training. Default = not granted. */
export interface TrainingConsent { granted: boolean; version: string; at: string }

export interface PersonalJudgment {
  id: string;
  schema_version: 1;
  created_at: string;
  updated_at: string;
  revision: 1;
  annotator_id: string;
  annotation_source: 'user_personal';
  outfit_a: string[];
  outfit_b: string[];
  occasion: Occasion;
  weather: { band: Weather; rain: boolean };
  choice: 'a' | 'b';
  reasons: string[];
  note: '';
  deleted: false;
}

const fnv = (s: string, seed: number) => {
  let h = seed >>> 0;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
  return h.toString(16).padStart(8, '0');
};
const hash12 = (s: string) => (fnv(s, 2166136261) + fnv(s, 84696351)).slice(0, 12);
const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

/**
 * Map consented feedback to DECISIVE pairwise judgments: within one (dateKey, entryKey) the outfit the user
 * WORE or still SAVED (positive) beats each distinct outfit they REJECTED (negative). Only records with `context`
 * (occasion + weather) and created at/after `consent.at` are used. Deterministic ids and A/B placement
 * (hash parity, to avoid position bias), so re-exporting gives identical judgments. Items are exported by item id
 * (the garment id mapping/photos is a separate, later step). replaced_item and unpaired records produce nothing:
 * the replaced outfit is not a known-better outfit.
 * NO consent (missing, granted !== true, no version/at) => returns [] (nothing else is computed).
 */
export function exportPersonalJudgments(log: ReadonlyArray<FeedbackRecord>, consent: TrainingConsent | null | undefined, annotator: string): PersonalJudgment[] {
  if (!consent || consent.granted !== true || !consent.version || Number.isNaN(Date.parse(consent.at))) return [];
  if (!/^[A-Za-z0-9_-]{1,40}$/.test(annotator)) return []; // an opaque id only: never a name or an email
  const recs = effectiveFeedback(log).filter((r) => r.context && Date.parse(r.createdAt) >= Date.parse(consent.at));
  const groups = new Map<string, FeedbackRecord[]>();
  for (const r of recs) {
    const k = `${r.dateKey}|${r.entryKey}`;
    (groups.get(k) ?? groups.set(k, []).get(k)!).push(r);
  }
  const out: PersonalJudgment[] = [];
  for (const g of groups.values()) {
    const positives = g.filter((r) => r.kind === 'worn' || r.kind === 'saved');
    const negatives = g.filter((r) => r.kind === 'rejected');
    const seen = new Set<string>();
    for (const p of positives) {
      for (const n of negatives) {
        if (sameSet(p.itemIds, n.itemIds)) continue;
        const pos = [...p.itemIds].sort();
        const neg = [...n.itemIds].sort();
        const key = pos.join(',') + '>' + neg.join(',');
        if (seen.has(key)) continue;
        seen.add(key);
        const h = hash12(`${annotator}|${p.context!.occasion}|${key}`);
        const posIsA = parseInt(h.slice(0, 1), 16) % 2 === 0;
        const t = Date.parse(p.createdAt) > Date.parse(n.createdAt) ? p.createdAt : n.createdAt;
        out.push({
          id: `j_${h}`, schema_version: 1, created_at: t, updated_at: t, revision: 1,
          annotator_id: `user:${annotator}`, annotation_source: 'user_personal',
          outfit_a: posIsA ? pos : neg, outfit_b: posIsA ? neg : pos,
          occasion: p.context!.occasion, weather: { ...p.context!.weather },
          choice: posIsA ? 'a' : 'b', reasons: [], note: '', deleted: false,
        });
      }
    }
  }
  // same pair via worn+saved collapses to one id
  const uniq = new Map(out.map((j) => [j.id, j]));
  return [...uniq.values()].sort((x, y) => (x.id < y.id ? -1 : 1));
}
