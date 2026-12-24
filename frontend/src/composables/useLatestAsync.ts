/**
 * Monotonic sequence + AbortController guard preventing stale async responses from overwriting fresher state.
 */

import { onUnmounted } from "vue";

export interface LatestAsyncRunner {
  /** Start a new tracked request, aborting any in-flight previous request. */
  next: () => { seq: number; signal: AbortSignal };
  /** True only if `seq` is still the latest issued token and the component is mounted. */
  isLatest: (seq: number) => boolean;
  /** Abort any active request and invalidate pending completions. */
  cancel: () => void;
  /** Helper to run an async task safely and return undefined if superseded or aborted. */
  run: <T>(fn: (signal: AbortSignal) => Promise<T>) => Promise<{ latest: boolean; data?: T }>;
}

export function isAbortError(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  const e = err as { name?: string; code?: string };
  return e.name === "AbortError" || e.name === "CanceledError" || e.code === "ERR_CANCELED";
}

export function useLatestAsync(): LatestAsyncRunner {
  let currentSeq = 0;
  let controller: AbortController | null = null;
  let unmounted = false;

  function cancel() {
    currentSeq += 1;
    if (controller) {
      controller.abort();
      controller = null;
    }
  }

  function next() {
    currentSeq += 1;
    if (controller) {
      controller.abort();
    }
    controller = new AbortController();
    return { seq: currentSeq, signal: controller.signal };
  }

  function isLatest(seq: number) {
    return !unmounted && seq === currentSeq;
  }

  async function run<T>(fn: (signal: AbortSignal) => Promise<T>): Promise<{ latest: boolean; data?: T }> {
    const { seq, signal } = next();
    try {
      const data = await fn(signal);
      return { latest: isLatest(seq), data };
    } catch (err) {
      if (isAbortError(err) || !isLatest(seq)) {
        return { latest: false };
      }
      throw err;
    }
  }

  onUnmounted(() => {
    unmounted = true;
    cancel();
  });

  return { next, isLatest, cancel, run };
}

/**
 * Simple debounced callback with automatic unmount cleanup.
 */
export function useDebouncedFn<Args extends unknown[]>(fn: (...args: Args) => void, delayMs = 280) {
  let timer: ReturnType<typeof setTimeout> | null = null;

  function cancel() {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
  }

  function trigger(...args: Args) {
    cancel();
    timer = setTimeout(() => {
      timer = null;
      fn(...args);
    }, delayMs);
  }

  onUnmounted(cancel);

  return { trigger, cancel };
}
