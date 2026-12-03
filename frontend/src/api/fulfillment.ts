import { http } from "@/utils/request";
import type {
  DeliveryNote,
  PaginatedData,
  SalesReturnNote,
  SampleOrder,
} from "@/types/api";

export const fulfillmentApi = {
  listDeliveries: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<DeliveryNote>>("/fulfillment/deliveries", params),
  getDelivery: (id: number) => http.get<DeliveryNote>(`/fulfillment/deliveries/${id}`),
  shipOrder: (data: Record<string, unknown>) =>
    http.post<DeliveryNote>("/fulfillment/deliveries", data),
  shipOrderBatch: (data: Record<string, unknown>) =>
    http.post<{
      order_id: number;
      order_no: string;
      order_status: string;
      all_shipped: boolean;
      ship_progress: "PARTIAL" | "FULL";
      delivery_count: number;
      deliveries: DeliveryNote[];
    }>("/fulfillment/deliveries/batch", data),
  signDelivery: (id: number) =>
    http.patch<DeliveryNote>(`/fulfillment/deliveries/${id}/sign`),

  listReturns: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<SalesReturnNote>>("/fulfillment/returns", params),
  getReturn: (id: number) => http.get<SalesReturnNote>(`/fulfillment/returns/${id}`),
  createReturn: (data: Record<string, unknown>) =>
    http.post<SalesReturnNote>("/fulfillment/returns", data),
  updateReturnStatus: (id: number, status: string, remark = "") =>
    http.patch<SalesReturnNote>(`/fulfillment/returns/${id}/status`, { status, remark }),

  listSamples: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<SampleOrder>>("/fulfillment/samples", params),
  getSample: (id: number) => http.get<SampleOrder>(`/fulfillment/samples/${id}`),
  createSample: (data: Record<string, unknown>) =>
    http.post<SampleOrder>("/fulfillment/samples", data),
  updateSampleStatus: (id: number, data: Record<string, unknown>) =>
    http.patch<SampleOrder>(`/fulfillment/samples/${id}/status`, data),
};
