/**
 * Safe single-flight idempotency token lifecycle for write forms.
 *
 * Guarantees:
 * 1. Opening a dialog and immediately clicking Submit share ONE in-flight token promise (no double-issue race).
 * 2. Switching `bizType` (e.g., SINGLE -> SPLIT ship mode) automatically discards and re-issues the proper token.
 * 3. On HTTP 409 (conflict / replay), the token is NOT cleared automatically so editing after a timeout cannot
 *    accidentally re-post a duplicate document; caller explicitly calls `reset()` after user confirms or closes.
 * 4. On HTTP 400 invalid/expired token error, `handleSubmitError` clears the stale token so next retry re-issues.
 */

import { ref } from "vue";
import { authApi } from "@/api/auth";

export interface HttpLikeError {
  status?: number;
  response?: { status?: number; data?: { code?: number; message?: string } };
  code?: number | string;
  message?: string;
}

export function getErrorStatus(err: unknown): number | undefined {
  if (!err || typeof err !== "object") return undefined;
  const e = err as HttpLikeError;
  return e.status ?? e.response?.status;
}

export function getErrorMessage(err: unknown): string {
  if (!err || typeof err !== "object") return "";
  const e = err as HttpLikeError;
  return e.response?.data?.message || e.message || "";
}

export function useIdempotencyToken(defaultBizType: string) {
  const token = ref("");
  const currentBizType = ref(defaultBizType);
  const conflictNotice = ref("");
  let inflight: Promise<string> | null = null;
  let inflightBizType = "";

  async function ensure(bizType?: string): Promise<string> {
    const target = bizType || currentBizType.value;
    if (target !== currentBizType.value) {
      reset(target);
    }
    if (token.value) {
      return token.value;
    }
    if (inflight && inflightBizType === target) {
      return inflight;
    }
    inflightBizType = target;
    inflight = authApi
      .issueIdempotencyToken(target)
      .then((res) => {
        if (currentBizType.value === target) {
          token.value = res.idempotency_key;
        }
        return res.idempotency_key;
      })
      .finally(() => {
        if (inflightBizType === target) {
          inflight = null;
        }
      });
    return inflight;
  }

  function prefetch(bizType?: string) {
    ensure(bizType).catch(() => {});
  }

  function reset(nextBizType?: string) {
    if (nextBizType) {
      currentBizType.value = nextBizType;
    }
    token.value = "";
    conflictNotice.value = "";
    inflight = null;
    inflightBizType = "";
  }

  /**
   * Call inside submit `catch(err)`:
   * - 409 Conflict: KEEP current token to prevent double-submit after timeout; record user-facing notice.
   * - 400 Invalid/Expired idempotency token: clear token so next retry issues a fresh one.
   */
  function handleSubmitError(err: unknown): { isConflict: boolean } {
    const status = getErrorStatus(err);
    const msg = getErrorMessage(err);
    if (status === 409) {
      conflictNotice.value =
        msg || "该提交可能已在后台受理或发生并发冲突，请先刷新列表确认结果，避免重复提交。";
      return { isConflict: true };
    }
    if (status === 400 && /幂等|idempotency|令牌/i.test(msg)) {
      token.value = "";
    }
    return { isConflict: false };
  }

  return {
    token,
    currentBizType,
    conflictNotice,
    ensure,
    prefetch,
    reset,
    handleSubmitError,
  };
}
