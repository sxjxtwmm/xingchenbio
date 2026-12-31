import { http, type HttpRequestConfig } from "@/utils/request";
import type {
  InventoryBatch,
  PaginatedData,
  PurchaseListResponse,
  PurchaseOrder,
  PurchaseReturnOrder,
  SupplierClaim,
} from "@/types/api";

export interface PurchaseListQuery {
  supplier_id?: number;
  warehouse_id?: number;
  status?: number;
  overdue_only?: boolean;
  start_date?: string;
  end_date?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface PurchaseCreateItemPayload {
  sku_id: number;
  quote_id?: number | null;
  quantity: string | number;
  unit?: string;
  unit_price?: string | number;
  total_price?: string | number;
  price_overridden?: boolean;
  remark?: string;
}

export interface PurchaseCreatePayload {
  supplier_id: number;
  warehouse_id: number;
  contract_id?: number | null;
  shipping_fee?: string | number;
  expect_arrive_date?: string | null;
  remark?: string;
  items: PurchaseCreateItemPayload[];
  idempotency_key?: string;
}

export interface PurchaseUpdatePayload {
  warehouse_id?: number;
  expect_arrive_date?: string | null;
  shipping_fee?: string | number;
  remark?: string;
}

export interface PurchaseReceiveItemPayload {
  purchase_item_id: number;
  inbound_qty: string | number;
  batch_no?: string;
  goods_name?: string;
  spec?: string;
  weight?: string | number;
  weight_unit?: string;
  production_date?: string;
  expire_date?: string;
  remark?: string;
}

export interface PurchaseReceivePayload {
  inbound_no?: string;
  tracking_no?: string;
  remark?: string;
  items: PurchaseReceiveItemPayload[];
  idempotency_key?: string;
}

export interface PurchaseReturnListQuery {
  supplier_id?: number;
  warehouse_id?: number;
  purchase_order_id?: number;
  status?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface PurchaseReturnCreatePayload {
  supplier_id: number;
  warehouse_id: number;
  purchase_order_id?: number | null;
  return_reason: string;
  remark?: string;
  items: Array<{
    sku_id?: number;
    batch_id: number;
    purchase_item_id?: number | null;
    quantity: string | number;
    unit?: string;
    reason?: string;
  }>;
  idempotency_key?: string;
}

export interface PurchaseReturnShipPayload {
  logistics_company?: string;
  tracking_no?: string;
  remark?: string;
}

export interface SupplierClaimListQuery {
  supplier_id?: number;
  purchase_return_id?: number;
  purchase_order_id?: number;
  status?: string;
  claim_type?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface SupplierClaimCreatePayload {
  supplier_id: number;
  purchase_return_id?: number | null;
  purchase_order_id?: number | null;
  claim_type: "DEDUCT" | "CASH" | "OTHER";
  amount: string | number;
  reason: string;
  remark?: string;
  idempotency_key?: string;
}

export interface SupplierClaimSettlePayload {
  amount: string | number;
  method: "PURCHASE_DEDUCT" | "CASH_RECEIVED" | "CREDIT_OFFSET";
  ref_no?: string;
  remark?: string;
  idempotency_key?: string;
}

export const purchaseApi = {
  list: (params?: PurchaseListQuery, config?: HttpRequestConfig) =>
    http.get<PurchaseListResponse>("/purchases", params, config),
  get: (id: number, config?: HttpRequestConfig) =>
    http.get<PurchaseOrder>(`/purchases/${id}`, undefined, config),
  create: (data: PurchaseCreatePayload) => http.post<PurchaseOrder>("/purchases", data),
  update: (id: number, data: PurchaseUpdatePayload) =>
    http.put<PurchaseOrder>(`/purchases/${id}`, data),
  cancel: (id: number) => http.patch<PurchaseOrder>(`/purchases/${id}/cancel`),
  delete: (id: number) => http.delete(`/purchases/${id}`),
  receive: (id: number, data: PurchaseReceivePayload) =>
    http.post<{ inbound_no: string; purchase_order: PurchaseOrder; received_batches: InventoryBatch[] }>(
      `/purchases/${id}/receive`,
      data,
    ),
};

export const purchaseReturnApi = {
  list: (params?: PurchaseReturnListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<PurchaseReturnOrder>>("/purchases/returns", params, config),
  get: (id: number, config?: HttpRequestConfig) =>
    http.get<PurchaseReturnOrder>(`/purchases/returns/${id}`, undefined, config),
  create: (data: PurchaseReturnCreatePayload) =>
    http.post<PurchaseReturnOrder>("/purchases/returns", data),
  approve: (id: number) =>
    http.post<PurchaseReturnOrder>(`/purchases/returns/${id}/approve`),
  reject: (id: number, reason: string) =>
    http.post<PurchaseReturnOrder>(`/purchases/returns/${id}/reject`, { reason }),
  ship: (id: number, data: PurchaseReturnShipPayload = {}) =>
    http.post<PurchaseReturnOrder>(`/purchases/returns/${id}/ship`, data),
  receive: (id: number, receive_remark = "") =>
    http.post<PurchaseReturnOrder>(`/purchases/returns/${id}/receive`, { receive_remark }),
  close: (id: number) =>
    http.post<PurchaseReturnOrder>(`/purchases/returns/${id}/close`),
  cancel: (id: number) =>
    http.post<PurchaseReturnOrder>(`/purchases/returns/${id}/cancel`),
};

export const supplierClaimApi = {
  list: (params?: SupplierClaimListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<SupplierClaim>>("/purchases/claims", params, config),
  get: (id: number, config?: HttpRequestConfig) =>
    http.get<SupplierClaim>(`/purchases/claims/${id}`, undefined, config),
  create: (data: SupplierClaimCreatePayload) =>
    http.post<SupplierClaim>("/purchases/claims", data),
  settle: (id: number, data: SupplierClaimSettlePayload) =>
    http.post<SupplierClaim>(`/purchases/claims/${id}/settle`, data),
  cancel: (id: number) =>
    http.post<SupplierClaim>(`/purchases/claims/${id}/cancel`),
};
