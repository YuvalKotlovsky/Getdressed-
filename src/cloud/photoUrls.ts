/**
 * Signed photo URLs live for one hour. This cache hands out a URL until shortly before it expires, never keeps a
 * failure (so an offline moment does not blank a photo until restart), and lets a caller force a fresh URL
 * (expired link, image failed to load). One cache per account session: nothing is shared between accounts.
 */
export const PHOTO_TTL_S = 3600;
const SAFETY_MS = 600 * 1000;
/** when a screen that is already showing a signed URL should ask for a new one */
export const PHOTO_REFRESH_MS = (PHOTO_TTL_S - 600) * 1000;
/** wait before asking again after a failed resolve or a failed image load: 5s, 10s, ... capped at 60s */
export const photoRetryMs = (attempt: number) => Math.min(60000, 5000 * 2 ** Math.max(0, attempt - 1));

export function createPhotoUrlCache(sign: (path: string, ttlSeconds: number) => Promise<string>, now: () => number = Date.now) {
  const hits = new Map<string, { exp: number; url: Promise<string> }>();
  return {
    async get(path: string, force = false): Promise<string | undefined> {
      const hit = hits.get(path);
      if (!force && hit && hit.exp > now()) return hit.url.catch(() => undefined);
      const url = sign(path, PHOTO_TTL_S);
      const entry = { exp: now() + PHOTO_TTL_S * 1000 - SAFETY_MS, url };
      hits.set(path, entry);
      return url.catch(() => { if (hits.get(path) === entry) hits.delete(path); return undefined; });
    },
  };
}
