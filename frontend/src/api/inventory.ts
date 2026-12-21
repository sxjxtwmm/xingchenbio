import { http } from "@/utils/request";
import type {
  InboundNoPreview,
  InboundType,
  InventoryBatch,
  InventoryLog,
  StockSummaryRow,
} from "@/types/api";

export const inventoryApi = {
  previewInboundNo: (params: { inbound_type?: InboundType; warehouse_id?: number; biz_date?: string }) =>
    http.get<InboundNoPreview>("/inventory/inbound-no/preview", params),
  nextInboundNo: (data: { inbound_type?: InboundType; warehouse_id?: number; biz_date?: string }) =>
    http.post<{ inbound_no: string }>("/inventory/inbound-no/next", data),
  listBatches: (params?: Record<string, unknown>) =>
    http.get<InventoryBatch[]>("/inventory/batches", params),
  inbound: (data: Record<string, unknown>) => http.post<InventoryBatch>("/inventory/inbound", data),
  inboundBatch: (data: Record<string, unknown>) =>
    http.post<{
      inbound_no: string;
      inbound_type: InboundType;
      warehouse_id: number;
      count: number;
      batches: InventoryBatch[];
    }>("/inventory/inbound/batch", data),
  fefoDeduct: (data: Record<string, unknown>) => http.post("/inventory/fefo-deduct", data),
  scrap: (data: { batch_id: number; qty: number; reason?: string; from_locked?: boolean }) =>
    http.post<InventoryBatch>("/inventory/scrap", data),
  lockBatch: (data: Record<string, unknown>) => http.post<InventoryBatch>("/inventory/lock", data),
  unlockBatch: (data: Record<string, unknown>) =>
    http.post<InventoryBatch>("/inventory/unlock", data),
  stockSummary: (warehouseId?: number) =>
    http.get<StockSummaryRow[]>(
      "/inventory/summary",
      warehouseId !== undefined ? { warehouse_id: warehouseId } : undefined,
    ),
  expiryAlerts: (params?: Record<string, unknown>) =>
    http.get<InventoryBatch[]>("/inventory/expiry-alerts", params),
  listLogs: (params?: Record<string, unknown>) => http.get<InventoryLog[]>("/inventory/logs", params),
};
