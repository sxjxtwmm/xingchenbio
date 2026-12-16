import { http } from "@/utils/request";
import type {
  BrushOrderCost,
  MonthlyStatement,
  MonthlyStatementListResponse,
  OrderInfo,
  OrderPayment,
  PaginatedData,
  Refund,
  SalesPerformanceRow,
} from "@/types/api";

export const orderApi = {
  list: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<OrderInfo>>("/orders", params),
  get: (id: number) => http.get<OrderInfo>(`/orders/${id}`),
  create: (data: Record<string, unknown>) => http.post<OrderInfo>("/orders", data),
  update: (id: number, data: Record<string, unknown>) => http.put<OrderInfo>(`/orders/${id}`, data),
  assignSales: (id: number, employeeId: number) =>
    http.patch<OrderInfo>(`/orders/${id}/assign-sales`, { employee_id: employeeId }),
  finish: (id: number) => http.patch<OrderInfo>(`/orders/${id}/finish`),
  cancel: (id: number) => http.patch<OrderInfo>(`/orders/${id}/cancel`),
  delete: (id: number) => http.delete(`/orders/${id}`),
  salesPerformance: (params?: Record<string, unknown>) =>
    http.get<SalesPerformanceRow[]>("/orders/sales-performance", params),

  listPayments: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<OrderPayment>>("/orders/payments", params),
  createPayment: (data: Record<string, unknown>) =>
    http.post<OrderPayment>("/orders/payments", data),

  listRefunds: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<Refund>>("/orders/refunds", params),
  createRefund: (data: Record<string, unknown>) => http.post<Refund>("/orders/refunds", data),

  listBrushCosts: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<BrushOrderCost>>("/orders/brush-costs", params),
  createBrushCost: (data: Record<string, unknown>) =>
    http.post<BrushOrderCost>("/orders/brush-costs", data),
  settleBrushCost: (id: number) =>
    http.patch<BrushOrderCost>(`/orders/brush-costs/${id}/settle`),

  generateStatements: (data: { period: string; customer_id?: number; remark?: string }) =>
    http.post<{ count: number; statements: MonthlyStatement[] }>("/orders/statements/generate", data),
  listStatements: (params?: Record<string, unknown>) =>
    http.get<MonthlyStatementListResponse>("/orders/statements", params),
  getStatement: (id: number) => http.get<MonthlyStatement>(`/orders/statements/${id}`),
  confirmStatement: (id: number) =>
    http.patch<MonthlyStatement>(`/orders/statements/${id}/confirm`),
  settleStatement: (id: number, data: Record<string, unknown>) =>
    http.post<MonthlyStatement>(`/orders/statements/${id}/settle`, data),
  exportStatement: (id: number, filename: string) =>
    http.download(`/orders/statements/${id}/export`, filename),
};
