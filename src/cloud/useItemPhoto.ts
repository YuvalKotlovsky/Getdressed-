import { useCallback, useEffect, useRef, useState } from 'react';
import { useApp } from '../state/AppContext';
import { PHOTO_REFRESH_MS, photoRetryMs } from './photoUrls';
import type { Item } from '../types';

/**
 * Photo to show for an item: the local copy, or a short-lived signed URL for a photo saved from another device.
 * A remote photo recovers by itself: a failed lookup is retried with backoff, the URL is renewed before it
 * expires, and `onError` (wire it to Image.onError) asks for a fresh URL when the image could not be loaded.
 */
export function useItemPhotoState(item: Pick<Item, 'photoUri' | 'photoPath' | 'id'>): { uri: string | undefined; onError: () => void } {
  const { resolvePhoto } = useApp();
  const [uri, setUri] = useState<string | undefined>(item.photoUri);
  const [nonce, setNonce] = useState(0);
  const attempt = useRef(0);
  const shownFor = useRef<string | undefined>(undefined);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const remote = !item.photoUri && !!item.photoPath;
  const later = useCallback((ms: number) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setNonce((n) => n + 1), ms);
  }, []);
  useEffect(() => {
    attempt.current = 0;
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [item.photoPath, item.id]);
  useEffect(() => {
    let live = true;
    if (item.photoUri) { setUri(item.photoUri); return; }
    if (shownFor.current !== item.photoPath) { shownFor.current = item.photoPath; setUri(undefined); } // keep the old URL while renewing
    resolvePhoto(item as Item, nonce > 0).then((u) => {
      if (!live) return;
      if (u) { attempt.current = 0; setUri(u); later(PHOTO_REFRESH_MS); }
      else if (item.photoPath) { attempt.current += 1; later(photoRetryMs(attempt.current)); }
    });
    return () => { live = false; };
  }, [item.photoUri, item.photoPath, item.id, resolvePhoto, nonce, later]);
  const onError = useCallback(() => {
    if (!remote) return;
    attempt.current += 1;
    later(photoRetryMs(attempt.current));
  }, [remote, later]);
  return { uri, onError };
}

export function useItemPhoto(item: Pick<Item, 'photoUri' | 'photoPath' | 'id'>): string | undefined {
  return useItemPhotoState(item).uri;
}
