import { http, type HttpRequestConfig } from "@/utils/request";
import type {
  InboundNoPreview,
  InboundType,
  InventoryBatch,
  InventoryLog,
  PaginatedData,
  StockSummaryRow,
} from "@/types/api";

export interface BatchListQuery {
  warehouse_id?: number;
  sku_id?: number;
  supplier_id?: number;
  in_stock_only?: boolean | 0 | 1;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface InboundSinglePayload {
  warehouse_id: number;
  sku_id: number;
  inbound_type?: InboundType;
  inbound_no?: string;
  batch_no: string;
  supplier_id?: number;
  production_date?: string;
  expire_date?: string;
  purchase_price?: string | number;
  qty: string | number;
  unit?: string;
  tracking_no?: string;
  remark?: string;
  idempotency_key?: string;
}

export interface InboundBulkPayload {
  warehouse_id: number;
  inbound_type: InboundType;
  biz_date?: string;
  inbound_no?: string;
  supplier_id?: number;
  tracking_no?: string;
  remark?: string;
  idempotency_key?: string;
  items: Array<{
    sku_id: number;
    batch_no?: string;
    supplier_id?: number;
    production_date?: string;
    expire_date?: string;
    purchase_price?: string | number;
    qty: string | number;
    unit?: string;
    weight?: string | number;
    goods_name?: string;
    spec?: string;
    remark?: string;
  }>;
}

export interface BatchLockPayload {
  batch_id: number;
  qty: string | number;
  ref_type?: string;
  ref_id?: number;
  remark?: string;
}

export interface ExpiryAlertQuery {
  warehouse_id?: number;
  warning_days?: number;
  days?: number;
}

export interface InventoryLogQuery {
  warehouse_id?: number;
  sku_id?: number;
  batch_id?: number;
  type?: string;
  limit?: number;
  page?: number;
  page_size?: number;
}

export const inventoryApi = {
  previewInboundNo: (params: { inbound_type?: InboundType; warehouse_id?: number; biz_date?: string }) =>
    http.get<InboundNoPreview>("/inventory/inbound-no/preview", params),
  nextInboundNo: (data: { inbound_type?: InboundType; warehouse_id?: number; biz_date?: string }) =>
    http.post<{ inbound_no: string }>("/inventory/inbound-no/next", data),
  listBatches: (params?: Omit<BatchListQuery, "page" | "page_size">, config?: HttpRequestConfig) =>
    http.get<InventoryBatch[]>("/inventory/batches", params, config),
  listBatchesPage: (
    params: BatchListQuery & { page: number; page_size: number },
    config?: HttpRequestConfig,
  ) => http.get<PaginatedData<InventoryBatch>>("/inventory/batches", params, config),
  inbound: (data: InboundSinglePayload) => http.post<InventoryBatch>("/inventory/inbound", data),
  inboundBatch: (data: InboundBulkPayload) =>
    http.post<{
      inbound_no: string;
      inbound_type: InboundType;
      warehouse_id: number;
      count: number;
      batches: InventoryBatch[];
    }>("/inventory/inbound/batch", data),
  fefoDeduct: (data: {
    warehouse_id: number;
    sku_id: number;
    qty: string | number;
    ref_type?: string;
    ref_id?: number;
    remark?: string;
  }) => http.post("/inventory/fefo-deduct", data),
  scrap: (data: { batch_id: number; qty: number | string; reason?: string; from_locked?: boolean }) =>
    http.post<InventoryBatch>("/inventory/scrap", data),
  lockBatch: (data: BatchLockPayload) => http.post<InventoryBatch>("/inventory/lock", data),
  unlockBatch: (data: BatchLockPayload) => http.post<InventoryBatch>("/inventory/unlock", data),
  stockSummary: (
    warehouseId?: number,
    opts?: { exclude_expired?: boolean },
    config?: HttpRequestConfig,
  ) => {
    const params: { warehouse_id?: number; exclude_expired?: 1 } = {};
    if (warehouseId !== undefined) params.warehouse_id = warehouseId;
    if (opts?.exclude_expired) params.exclude_expired = 1;
    return http.get<StockSummaryRow[]>(
      "/inventory/summary",
      Object.keys(params).length ? params : undefined,
      config,
    );
  },
  expiryAlerts: (params?: ExpiryAlertQuery, config?: HttpRequestConfig) =>
    http.get<InventoryBatch[]>("/inventory/expiry-alerts", params, config),
  listLogs: (params?: Omit<InventoryLogQuery, "page" | "page_size">, config?: HttpRequestConfig) =>
    http.get<InventoryLog[]>("/inventory/logs", params, config),
  listLogsPage: (
    params: InventoryLogQuery & { page: number; page_size: number },
    config?: HttpRequestConfig,
  ) => http.get<PaginatedData<InventoryLog>>("/inventory/logs", params, config),
};
