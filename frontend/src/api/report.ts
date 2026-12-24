import { http, type HttpRequestConfig } from "@/utils/request";
import type { DashboardSummary, SkuVelocityRow } from "@/types/api";

export interface DashboardQuery {
  start_date?: string;
  end_date?: string;
  entity_id?: number;
  taxpayer_type?: string;
  shop_id?: number;
}

export interface SkuVelocityQuery extends DashboardQuery {
  limit?: number;
}

export interface GiftTypeTotal {
  line_type: "GIFT" | "SAMPLE" | "COMP" | string;
  line_type_label: string;
  line_count: number;
  cost_amount: string;
}

export interface GiftSkuTotal {
  line_type: string;
  sku_id: number;
  sku_code: string;
  product_name: string;
  package_size: string;
  base_unit: string;
  line_count: number;
  base_quantity: string;
  cost_amount: string;
}

export interface GiftLineItem {
  order_item_id: number;
  order_id: number;
  order_no: string;
  order_time: string | null;
  shop_id: number | null;
  shop_name: string;
  customer_id: number | null;
  customer_name: string;
  line_type: string;
  line_type_label: string;
  line_reason: string;
  sku_id: number;
  sku_code: string;
  product_name: string;
  package_size: string;
  quantity: string;
  unit: string;
  base_quantity: string;
  base_unit: string;
  unit_cost: string;
  cost_amount: string;
}

export interface GiftSummaryData {
  summary: {
    line_count: number;
    total_cost: string;
    truncated: boolean;
    limit: number;
    by_type: GiftTypeTotal[];
  };
  by_sku: GiftSkuTotal[];
  items: GiftLineItem[];
}

export interface GiftSummaryQuery {
  start_date?: string;
  end_date?: string;
  entity_id?: number;
  taxpayer_type?: string;
  shop_id?: number;
  customer_id?: number;
  line_type?: "GIFT" | "SAMPLE" | "COMP" | "";
}

export const reportApi = {
  dashboard: (params?: DashboardQuery, config?: HttpRequestConfig) =>
    http.get<DashboardSummary>("/reports/dashboard", params, config),
  skuVelocity: (params?: SkuVelocityQuery, config?: HttpRequestConfig) =>
    http.get<SkuVelocityRow[]>("/reports/sku-velocity", params, config),
  exportSalesPerformance: (params?: DashboardQuery) =>
    http.download("/reports/sales-performance/export", "sales_performance.xlsx", params),
  exportCustomerStatement: (customerId: number, period?: string) =>
    http.download(
      `/reports/customers/${customerId}/statement/export`,
      `statement_${customerId}.xlsx`,
      period ? { period } : undefined,
    ),
  giftSummary: (params?: GiftSummaryQuery, config?: HttpRequestConfig) =>
    http.get<GiftSummaryData>("/reports/gift-summary", params, config),
  exportGiftSummary: (params?: GiftSummaryQuery) =>
    http.download("/reports/gift-summary/export", "gift_summary.xlsx", params),
};
