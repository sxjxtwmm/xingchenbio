import { http } from "@/utils/request";
import type { PaginatedData, PurchaseOrder } from "@/types/api";

export const purchaseApi = {
  list: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<PurchaseOrder>>("/purchases", params),
  get: (id: number) => http.get<PurchaseOrder>(`/purchases/${id}`),
  create: (data: Record<string, unknown>) => http.post<PurchaseOrder>("/purchases", data),
  update: (id: number, data: Record<string, unknown>) =>
    http.put<PurchaseOrder>(`/purchases/${id}`, data),
  cancel: (id: number) => http.patch<PurchaseOrder>(`/purchases/${id}/cancel`),
  delete: (id: number) => http.delete(`/purchases/${id}`),
  receive: (id: number, data: Record<string, unknown>) =>
    http.post<{ inbound_no: string; purchase_order: PurchaseOrder; received_batches: unknown[] }>(
      `/purchases/${id}/receive`,
      data,
    ),
};
