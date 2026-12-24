/**
 * Formatting helpers and re-exports of canonical ERP status/enum/permission maps.
 */

import type { ShipPaymentWarning } from "@/types/api";

export * from "@/constants/enums";
export * from "@/constants/permissions";

export function formatMoney(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "¥0.00";
  return `¥${num.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function formatPercent(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0.00%";
  return `${(num * 100).toFixed(2)}%`;
}

export function formatDateTime(val: string | null | undefined): string {
  if (!val) return "-";
  return val.replace("T", " ").slice(0, 19);
}

export function formatPayMethod(val?: string | null): string {
  if (!val) return "-";
  const upper = val.trim().toUpperCase();
  const map: Record<string, string> = {
    BANK: "对公转账",
    BANK_TRANSFER: "对公转账",
    "1688": "1688 平台收款",
    ALIPAY: "支付宝",
    WECHAT: "微信支付",
    CASH: "现金",
    ORDER_AUTO: "下单自动收款",
    CREDIT_MEMO: "月结应收冲减",
    OTHER: "其他",
  };
  return map[upper] || val;
}

/**
 * Formats structured backend `payment_warning` object (or legacy string) into human-readable Chinese text.
 */
export function formatPaymentWarning(warning?: ShipPaymentWarning | string | null): string {
  if (!warning) return "";
  if (typeof warning === "string") return warning;
  const unpaid = formatMoney(warning.unpaid_amount ?? 0);
  if (warning.action === "override") {
    return `先款后货订单尚有未收余额 ${unpaid}，本次已按财务/管理员权限放行发货。`;
  }
  return `先款后货订单尚有未收余额 ${unpaid}，请尽快跟进客户收款（审计已记录）。`;
}

/**
 * Inclusive calendar-day span check matching backend `validate_date_range(..., max_days=366)`:
 * `(end - start).days + 1 > maxDays`.
 */
export function isDateSpanExceedingDays(
  startDate?: string | null,
  endDate?: string | null,
  maxDays = 366,
): boolean {
  if (!startDate || !endDate) return false;
  const [sy, sm, sd] = startDate.slice(0, 10).split("-").map(Number);
  const [ey, em, ed] = endDate.slice(0, 10).split("-").map(Number);
  if (!sy || !sm || !sd || !ey || !em || !ed) return false;
  const startUtc = Date.UTC(sy, sm - 1, sd);
  const endUtc = Date.UTC(ey, em - 1, ed);
  if (endUtc < startUtc) return false;
  const inclusiveDays = Math.floor((endUtc - startUtc) / 86_400_000) + 1;
  return inclusiveDays > maxDays;
}

/**
 * Returns [start, end] YYYY-MM-DD for the inclusive trailing `days` window ending today.
 */
export function defaultRecentDateRange(days = 30): [string, string] {
  const end = new Date();
  const start = new Date(end.getFullYear(), end.getMonth(), end.getDate() - Math.max(days - 1, 0));
  const fmt = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return [fmt(start), fmt(end)];
}

export interface InterestedProductGroup {
  name: string;
  specs: string[];
  shortSpec: string;
  count: number;
}

export function parseInterestedProduct(raw: string): { name: string; spec: string } {
  const text = (raw || "").trim();
  const m = text.match(/^(.+?)\s*[（(]([^）)]+)[）)]$/);
  if (!m) {
    return { name: text, spec: "" };
  }
  const name = m[1].trim();
  const parts = m[2]
    .split(/\s*·\s*/)
    .map((s) => s.trim())
    .filter((s) => s && s.toLowerCase() !== name.toLowerCase());
  return { name, spec: parts.join(" · ") };
}

export function cleanInterestedProductLabel(raw: string): string {
  const { name, spec } = parseInterestedProduct(raw);
  return spec ? `${name}（${spec}）` : name;
}

export function groupInterestedProducts(items?: string[] | null): InterestedProductGroup[] {
  if (!items || !items.length) return [];
  const map = new Map<string, { name: string; specs: string[]; count: number }>();
  for (const raw of items) {
    const { name, spec } = parseInterestedProduct(raw);
    if (!name) continue;
    const existing = map.get(name);
    if (existing) {
      existing.count += 1;
      if (spec && !existing.specs.includes(spec)) {
        existing.specs.push(spec);
      }
    } else {
      map.set(name, { name, specs: spec ? [spec] : [], count: 1 });
    }
  }
  return Array.from(map.values()).map((g) => {
    const firstSpec = g.specs[0] || "";
    const shortSpec = g.specs.length === 1 ? firstSpec.split(/\s*·\s*/)[0] || "" : "";
    return {
      name: g.name,
      specs: g.specs,
      shortSpec,
      count: g.count,
    };
  });
}
