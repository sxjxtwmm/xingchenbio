import axios from "axios";
import type {
  ContractClause,
  ContractDirection,
  ContractSettlementType,
  ContractTaxMode,
  SkuCostItem,
} from "@/types/api";
import { ApiError } from "@/utils/request";

const CN_DIGITS = "零壹贰叁肆伍陆柒捌玖";
const CN_POS_UNITS = ["仟", "佰", "拾", ""] as const;
const CN_SECTION_UNITS = ["", "万", "亿", "兆"] as const;

const TAX_MODE_RATES: Record<ContractTaxMode, number> = {
  TAX_INCLUDED_13: 13,
  TAX_INCLUDED_3: 3,
  TAX_INCLUDED_1: 1,
  TAX_EXCLUDED: 0,
};

export const CONTRACT_APPROVAL_THRESHOLD_DEFAULT = 50000;

export function amountToCnyUpper(amount: number | string): string {
  const num = Number(amount);
  if (!Number.isFinite(num) || num < 0) return "零元整";

  const totalFen = Math.round(num * 100);
  if (totalFen === 0) return "零元整";

  const intPart = Math.floor(totalFen / 100);
  const fracPart = totalFen % 100;
  const jiao = Math.floor(fracPart / 10);
  const fen = fracPart % 10;

  const parts: string[] = [];
  if (intPart > 0) {
    const groups: number[] = [];
    let n = intPart;
    while (n > 0) {
      groups.push(n % 10000);
      n = Math.floor(n / 10000);
    }
    if (groups.length > CN_SECTION_UNITS.length) {
      return "金额超出范围";
    }

    let emittedAny = false;
    let pendingZero = false;
    for (let secIdx = groups.length - 1; secIdx >= 0; secIdx -= 1) {
      const g = groups[secIdx];
      if (g === 0) {
        if (emittedAny) pendingZero = true;
        continue;
      }

      const digits = [
        Math.floor(g / 1000) % 10,
        Math.floor(g / 100) % 10,
        Math.floor(g / 10) % 10,
        g % 10,
      ];
      if (emittedAny && (pendingZero || digits[0] === 0)) {
        parts.push("零");
      }
      pendingZero = false;

      let innerEmitted = false;
      let innerZero = false;
      for (let i = 0; i < 4; i += 1) {
        const d = digits[i];
        if (d === 0) {
          if (innerEmitted) innerZero = true;
        } else {
          if (innerZero) {
            parts.push("零");
            innerZero = false;
          }
          parts.push(`${CN_DIGITS[d]}${CN_POS_UNITS[i]}`);
          innerEmitted = true;
        }
      }

      parts.push(CN_SECTION_UNITS[secIdx]);
      emittedAny = true;
    }
    parts.push("元");
  }

  if (jiao === 0 && fen === 0) {
    parts.push("整");
  } else if (jiao > 0 && fen === 0) {
    parts.push(`${CN_DIGITS[jiao]}角`);
  } else if (jiao === 0 && fen > 0) {
    if (intPart > 0) parts.push("零");
    parts.push(`${CN_DIGITS[fen]}分`);
  } else {
    parts.push(`${CN_DIGITS[jiao]}角${CN_DIGITS[fen]}分`);
  }

  return parts.join("");
}

export function taxRateForMode(
  mode: ContractTaxMode,
  customRate?: number | string | null,
): number {
  if (mode === "TAX_EXCLUDED") return 0;
  if (customRate !== undefined && customRate !== null && customRate !== "") {
    const parsed = Number(customRate);
    if (Number.isFinite(parsed) && parsed >= 0 && parsed <= 100) {
      return Math.round(parsed * 100) / 100;
    }
  }
  return TAX_MODE_RATES[mode] ?? 13;
}

export interface DraftTotals {
  totalQty: number;
  totalAmount: number;
  totalAmountCn: string;
  lineAmounts: number[];
}

export function computeDraftTotals(
  items: Array<{ quantity: number | string; unit_price: number | string }>,
): DraftTotals {
  let totalQty = 0;
  let totalAmountCents = 0;
  const lineAmounts: number[] = [];

  for (const it of items) {
    const qty = Math.max(0, Number(it.quantity) || 0);
    const price = Math.max(0, Number(it.unit_price) || 0);
    const lineCents = Math.round(qty * price * 100);
    const lineAmount = lineCents / 100;
    lineAmounts.push(lineAmount);
    totalQty += qty;
    totalAmountCents += lineCents;
  }

  const totalAmount = totalAmountCents / 100;
  return {
    totalQty: Math.round(totalQty * 10000) / 10000,
    totalAmount,
    totalAmountCn: amountToCnyUpper(totalAmount),
    lineAmounts,
  };
}

export function clausesDifferFromTemplate(
  clauses: ContractClause[] | null | undefined,
  templateClauses: ContractClause[] | null | undefined,
): boolean {
  const a = (clauses || []).map((c) => `${(c.title || "").trim()}\u0000${(c.body || "").trim()}`);
  const b = (templateClauses || []).map(
    (c) => `${(c.title || "").trim()}\u0000${(c.body || "").trim()}`,
  );
  if (a.length !== b.length) return true;
  return a.some((val, idx) => val !== b[idx]);
}

export function evaluateDraftApprovalReasons(params: {
  direction: ContractDirection;
  settlementType: ContractSettlementType;
  totalAmount: number;
  clausesModified: boolean;
  approvalThreshold?: number;
  customerCreditLimit?: number | null;
  customerUnpaid?: number | null;
}): string[] {
  const reasons: string[] = [];
  const threshold = params.approvalThreshold ?? CONTRACT_APPROVAL_THRESHOLD_DEFAULT;
  const amt = Math.round((Number(params.totalAmount) || 0) * 100) / 100;

  if (params.clausesModified) {
    reasons.push("修改了标准模板条款");
  }
  if (params.settlementType === "MONTHLY") {
    reasons.push("采用月结结算方式");
  }
  if (threshold > 0 && amt > threshold) {
    reasons.push(`合同金额 ¥${amt.toFixed(2)} 超过免审阈值 ¥${threshold.toFixed(2)}`);
  }
  if (
    params.direction === "SALES" &&
    params.settlementType === "MONTHLY" &&
    params.customerCreditLimit !== null &&
    params.customerCreditLimit !== undefined
  ) {
    const limit = Number(params.customerCreditLimit) || 0;
    const unpaid = Number(params.customerUnpaid) || 0;
    if (limit > 0 && unpaid + amt > limit) {
      reasons.push(
        `月结合同叠加未结欠款（¥${(unpaid + amt).toFixed(2)}）超出授信额度（¥${limit.toFixed(2)}）`,
      );
    }
  }
  return reasons;
}

export function buildSkuSpecText(sku: SkuCostItem): string {
  const parts: string[] = [];
  if (sku.purity !== null && sku.purity !== undefined && Number(sku.purity) > 0) {
    const cleaned = String(Number(sku.purity));
    parts.push(`含量 ${cleaned}%`);
  }
  if (sku.mesh_size?.trim()) parts.push(sku.mesh_size.trim());
  if (sku.extraction_method?.trim()) parts.push(sku.extraction_method.trim());
  if (sku.grade?.trim()) parts.push(sku.grade.trim());
  if (sku.cas_no?.trim()) parts.push(`CAS ${sku.cas_no.trim()}`);
  return parts.join(" / ");
}

export function buildSkuQualityStandard(sku: SkuCostItem): string {
  const tm = (sku.test_method || "").trim();
  return tm ? `符合COA标准（检测方法：${tm}）` : "符合出厂COA检验标准";
}

export function formatFileSize(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function todayIsoDate(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function rethrowUnexpectedError(err: unknown): void {
  if (err instanceof ApiError) return;
  if (err === "cancel" || err === "close") return;
  if (axios.isCancel(err)) return;
  if (err && typeof err === "object") {
    const e = err as { name?: string; code?: string };
    if (e.name === "AbortError" || e.name === "CanceledError" || e.code === "ERR_CANCELED") {
      return;
    }
  }
  throw err;
}
