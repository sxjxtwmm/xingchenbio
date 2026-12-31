import { http, type HttpRequestConfig } from "@/utils/request";
import type {
  DeliveryLogisticsTrace,
  DeliveryNote,
  PaginatedData,
  SalesReturnDisposition,
  SalesReturnNote,
  SampleOrder,
  ShipPaymentWarning,
} from "@/types/api";

export interface DeliveryTrackingUpdatePayload {
  logistics_company: string;
  tracking_no: string;
}

export interface DeliveryListQuery {
  order_id?: number;
  status?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface ShipOrderItemPayload {
  order_item_id: number;
  sku_id?: number;
  quantity: string | number;
  unit?: string;
  order_fulfill_qty?: string | number;
  actual_sku_id?: number;
  batch_id?: number;
  drop_ship_cost_price?: string | number;
  remark?: string;
}

export interface ShipOrderPayload {
  order_id: number;
  delivery_type: "SELF" | "DROP_SHIP";
  warehouse_id?: number;
  supplier_id?: number;
  logistics_company?: string;
  tracking_no?: string;
  shipping_cost?: string | number;
  mark_completed?: boolean;
  remark?: string;
  items?: ShipOrderItemPayload[];
  idempotency_key?: string;
}

export interface ShipOrderBatchPackage {
  delivery_type: "SELF" | "DROP_SHIP";
  warehouse_id?: number;
  supplier_id?: number;
  logistics_company?: string;
  tracking_no?: string;
  shipping_cost?: string | number;
  remark?: string;
  items: ShipOrderItemPayload[];
}

export interface ShipOrderBatchPayload {
  order_id: number;
  mark_completed?: boolean;
  packages: ShipOrderBatchPackage[];
  idempotency_key?: string;
}

export interface ShipOrderBatchResponse {
  order_id: number;
  order_no: string;
  order_status: string;
  all_shipped: boolean;
  ship_progress: "PARTIAL" | "FULL";
  delivery_count: number;
  deliveries: DeliveryNote[];
  payment_warning?: ShipPaymentWarning | string | null;
}

export interface ReturnListQuery {
  order_id?: number;
  status?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface ReturnCreateItemPayload {
  order_item_id: number;
  return_qty: string | number;
  return_type: 1 | 2;
  batch_id?: number;
}

export interface ReturnCreatePayload {
  order_id: number;
  warehouse_id?: number;
  logistics_company?: string;
  tracking_no?: string;
  return_reason: string;
  remark?: string;
  items: ReturnCreateItemPayload[];
  idempotency_key?: string;
}

export interface ReturnInspectionPayload {
  status: "STORED";
  remark?: string;
  dispositions?: Array<{
    return_item_id: number;
    quantity: number | string;
    quality_status: 1 | 2 | 3;
    remark?: string;
  }>;
}

export interface SampleListQuery {
  status?: string;
  shop_id?: number;
  customer_id?: number;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface SampleCreatePayload {
  warehouse_id: number;
  shop_id: number;
  customer_id: number;
  consignee?: string;
  consignee_phone?: string;
  consignee_address?: string;
  sample_fee?: string | number;
  shipping_fee?: string | number;
  logistics_company?: string;
  tracking_no?: string;
  remark?: string;
  items: Array<{
    sku_id: number;
    quantity: string | number;
    unit?: string;
    batch_id?: number;
    sample_fee?: string | number;
  }>;
  idempotency_key?: string;
}

export interface SampleStatusUpdatePayload {
  status: SampleOrder["status"];
  warehouse_id?: number;
  logistics_company?: string;
  tracking_no?: string;
  shipping_fee?: string | number;
  remark?: string;
}

export const fulfillmentApi = {
  listDeliveries: (params?: DeliveryListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<DeliveryNote>>("/fulfillment/deliveries", params, config),
  getDelivery: (id: number, config?: HttpRequestConfig) =>
    http.get<DeliveryNote>(`/fulfillment/deliveries/${id}`, undefined, config),
  shipOrder: (data: ShipOrderPayload) =>
    http.post<DeliveryNote>("/fulfillment/deliveries", data),
  shipOrderBatch: (data: ShipOrderBatchPayload) =>
    http.post<ShipOrderBatchResponse>("/fulfillment/deliveries/batch", data),
  signDelivery: (id: number) =>
    http.patch<DeliveryNote>(`/fulfillment/deliveries/${id}/sign`),
  updateDeliveryTracking: (deliveryId: number, data: DeliveryTrackingUpdatePayload) =>
    http.patch<DeliveryNote>(`/fulfillment/deliveries/${deliveryId}/tracking`, data),
  getDeliveryTrace: (deliveryId: number, config?: HttpRequestConfig) =>
    http.get<DeliveryLogisticsTrace>(
      `/fulfillment/logistics/deliveries/${deliveryId}/trace`,
      undefined,
      config,
    ),
  refreshDeliveryTrace: (deliveryId: number) =>
    http.post<DeliveryLogisticsTrace>(`/fulfillment/logistics/deliveries/${deliveryId}/refresh`),

  listReturns: (params?: ReturnListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<SalesReturnNote>>("/fulfillment/returns", params, config),
  getReturn: (id: number, config?: HttpRequestConfig) =>
    http.get<SalesReturnNote>(`/fulfillment/returns/${id}`, undefined, config),
  createReturn: (data: ReturnCreatePayload) =>
    http.post<SalesReturnNote>("/fulfillment/returns", data),
  updateReturnStatus: (id: number, status: string, remark = "") =>
    http.patch<SalesReturnNote>(`/fulfillment/returns/${id}/status`, { status, remark }),
  submitReturnInspection: (id: number, payload: ReturnInspectionPayload) =>
    http.patch<
      SalesReturnNote & {
        dispositions?: SalesReturnDisposition[];
        credit_memo?: { refund_no: string; refund_amount: string } | null;
      }
    >(`/fulfillment/returns/${id}/status`, payload),

  listSamples: (params?: SampleListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<SampleOrder>>("/fulfillment/samples", params, config),
  getSample: (id: number, config?: HttpRequestConfig) =>
    http.get<SampleOrder>(`/fulfillment/samples/${id}`, undefined, config),
  createSample: (data: SampleCreatePayload) =>
    http.post<SampleOrder>("/fulfillment/samples", data),
  updateSampleStatus: (id: number, data: SampleStatusUpdatePayload) =>
    http.patch<SampleOrder>(`/fulfillment/samples/${id}/status`, data),
};
