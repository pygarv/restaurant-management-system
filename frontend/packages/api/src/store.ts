import { useSyncExternalStore } from "react";

/** A tiny persisted store, so auth survives a reload and components can subscribe. */
export function createStore<T>(key: string, storage: () => Storage | undefined = () => globalThis.localStorage) {
  const listeners = new Set<() => void>();
  let cache: T | null | undefined;

  const read = (): T | null => {
    if (cache !== undefined) return cache;
    try {
      const raw = storage()?.getItem(key);
      cache = raw ? (JSON.parse(raw) as T) : null;
    } catch {
      cache = null;
    }
    return cache;
  };
  const set = (value: T | null) => {
    cache = value;
    try {
      if (value === null) storage()?.removeItem(key);
      else storage()?.setItem(key, JSON.stringify(value));
    } catch {
      /* storage can be blocked; the in-memory value still works */
    }
    listeners.forEach((l) => l());
  };
  const subscribe = (l: () => void) => {
    listeners.add(l);
    return () => listeners.delete(l);
  };
  return { get: read, set, subscribe, use: () => useSyncExternalStore(subscribe, read, read) };
}
