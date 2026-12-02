/**
 * Formatting helpers and business status badge mappers.
 */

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

export const ORDER_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" | "danger" }> = {
  PAID: { label: "已付款", type: "primary" },
  DELIVERED: { label: "已发货", type: "primary" },
  FINISHED: { label: "已完结", type: "success" },
  CANCELLED: { label: "已取消", type: "info" },
};

export const PURCHASE_STATUS_MAP: Record<number, { label: string; type: "info" | "warning" | "primary" | "success" | "danger" }> = {
  1: { label: "待入库", type: "warning" },
  2: { label: "部分入库", type: "primary" },
  3: { label: "全部入库", type: "success" },
  4: { label: "已取消", type: "info" },
};

export const LOGISTICS_COMPANY_OPTIONS = [
  "顺丰速运",
  "京东快递",
  "德邦快递",
  "安能物流",
  "中通速运",
  "中通快运",
] as const;

export type LogisticsCompany = (typeof LOGISTICS_COMPANY_OPTIONS)[number];

export const DEFAULT_LOGISTICS_COMPANY: LogisticsCompany = "中通速运";

export const DELIVERY_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" }> = {
  PENDING: { label: "待发货", type: "warning" },
  SHIPPED: { label: "已发货", type: "primary" },
  SIGNED: { label: "已签收", type: "success" },
};

export const RETURN_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" | "danger" }> = {
  APPLY: { label: "申请中", type: "warning" },
  RECEIVED: { label: "已签收", type: "primary" },
  STORED: { label: "已入库", type: "primary" },
  REFUNDED: { label: "已退款", type: "success" },
  REJECTED: { label: "已拒绝", type: "danger" },
};

export const SAMPLE_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" }> = {
  INIT: { label: "待处理", type: "warning" },
  PROCESSING: { label: "制作中", type: "primary" },
  SHIPPED: { label: "已寄出", type: "primary" },
  FINISHED: { label: "已完成", type: "success" },
  CANCELLED: { label: "已取消", type: "info" },
};

