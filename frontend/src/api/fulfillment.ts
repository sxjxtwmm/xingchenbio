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
  signDelivery: (id: number) =>
    http.patch<DeliveryNote>(`/fulfillment/deliveries/${id}/sign`),

  listReturns: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<SalesReturnNote>>("/fulfillment/returns", params),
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
