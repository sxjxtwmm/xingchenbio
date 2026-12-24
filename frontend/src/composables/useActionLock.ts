/**
 * Per-key / per-row action mutex to prevent duplicate concurrent mutations from rapid clicks.
 */

import { ref } from "vue";

export function useActionLock() {
  const busyKeys = ref<Set<string>>(new Set());

  function isBusy(key: string | number): boolean {
    return busyKeys.value.has(String(key));
  }

  function anyBusy(): boolean {
    return busyKeys.value.size > 0;
  }

  async function runLocked<T>(key: string | number, fn: () => Promise<T>): Promise<T | undefined> {
    const k = String(key);
    if (busyKeys.value.has(k)) {
      return undefined;
    }
    const next = new Set(busyKeys.value);
    next.add(k);
    busyKeys.value = next;
    try {
      return await fn();
    } finally {
      const done = new Set(busyKeys.value);
      done.delete(k);
      busyKeys.value = done;
    }
  }

  return {
    busyKeys,
    isBusy,
    anyBusy,
    runLocked,
  };
}
