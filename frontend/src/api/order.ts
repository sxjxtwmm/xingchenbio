import { http, type HttpRequestConfig } from "@/utils/request";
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

export interface OrderListQuery {
  shop_id?: number;
  entity_id?: number;
  taxpayer_type?: string;
  customer_id?: number;
  employee_id?: number;
  order_status?: string;
  order_type?: string;
  order_channel?: string;
  settlement_type?: string;
  include_brush?: boolean;
  keyword?: string;
  start_date?: string;
  end_date?: string;
  page?: number;
  page_size?: number;
}

export interface OrderCreateItemPayload {
  sku_id: number;
  quantity: string | number;
  unit?: string;
  unit_price?: string | number;
  markup_amount?: string | number;
  line_type?: "NORMAL" | "GIFT" | "SAMPLE" | "COMP";
  line_reason?: string;
  cost_price?: string | number;
}

export interface OrderCreatePayload {
  shop_id: number;
  order_channel: "ONLINE" | "OFFLINE";
  platform_order_no?: string;
  order_type?: "NORMAL" | "BRUSH";
  customer_id: number;
  employee_id?: number;
  consignee?: string;
  consignee_phone?: string;
  consignee_address?: string;
  settlement_type?: "PREPAID" | "MONTHLY";
  paid?: boolean;
  pay_method?: string;
  remark?: string;
  source_order_id?: number | null;
  source_return_id?: number | null;
  contract_id?: number | null;
  items: OrderCreateItemPayload[];
  idempotency_key?: string;
}

export interface OrderUpdatePayload {
  consignee?: string;
  consignee_phone?: string;
  consignee_address?: string;
  remark?: string;
}

export interface SalesPerformanceQuery {
  start_date?: string;
  end_date?: string;
  entity_id?: number;
  taxpayer_type?: string;
  shop_id?: number;
}

export interface PaymentListQuery {
  order_id?: number;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface PaymentCreatePayload {
  order_id: number;
  pay_amount: string | number;
  pay_method: string;
  third_party_no?: string;
  remark?: string;
  idempotency_key?: string;
}

export interface RefundListQuery {
  order_id?: number;
  status?: string;
  refund_kind?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface RefundCreatePayload {
  order_id: number;
  return_id?: number;
  refund_amount: string | number;
  refund_method: string;
  refund_kind?: string;
  third_party_no?: string;
  remark?: string;
  idempotency_key?: string;
}

export interface AdjustmentCreatePayload {
  order_id: number;
  amount: string;
  adjust_kind: string;
  reason: string;
  idempotency_key?: string;
}

export interface BrushCostListQuery {
  pay_status?: number;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface BrushCostCreatePayload {
  order_id: number;
  principal_amount: string | number;
  commission_amount: string | number;
  shipping_cost?: string | number;
  remark?: string;
  idempotency_key?: string;
}

export interface StatementListQuery {
  customer_id?: number;
  period?: string;
  status?: string;
  overdue_only?: boolean;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface StatementSettlePayload {
  pay_amount: string | number;
  pay_method: string;
  third_party_no?: string;
  remark?: string;
  idempotency_key?: string;
}

export const orderApi = {
  list: (params?: OrderListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<OrderInfo>>("/orders", params, config),
  get: (id: number, config?: HttpRequestConfig) =>
    http.get<OrderInfo>(`/orders/${id}`, undefined, config),
  create: (data: OrderCreatePayload) => http.post<OrderInfo>("/orders", data),
  update: (id: number, data: OrderUpdatePayload) => http.put<OrderInfo>(`/orders/${id}`, data),
  assignSales: (id: number, employeeId: number, reason = "") =>
    http.patch<OrderInfo>(`/orders/${id}/assign-sales`, { employee_id: employeeId, reason }),
  finish: (id: number) => http.patch<OrderInfo>(`/orders/${id}/finish`),
  cancel: (id: number) => http.patch<OrderInfo>(`/orders/${id}/cancel`),
  delete: (id: number) => http.delete(`/orders/${id}`),
  salesPerformance: (params?: SalesPerformanceQuery, config?: HttpRequestConfig) =>
    http.get<SalesPerformanceRow[]>("/orders/sales-performance", params, config),

  listPayments: (params?: PaymentListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<OrderPayment>>("/orders/payments", params, config),
  createPayment: (data: PaymentCreatePayload) =>
    http.post<OrderPayment>("/orders/payments", data),

  listRefunds: (params?: RefundListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<Refund>>("/orders/refunds", params, config),
  createRefund: (data: RefundCreatePayload) => http.post<Refund>("/orders/refunds", data),
  approveRefund: (id: number, remark = "") =>
    http.post<Refund>(`/orders/refunds/${id}/approve`, { remark }),
  rejectRefund: (id: number, reason: string) =>
    http.post<Refund>(`/orders/refunds/${id}/reject`, { reason }),
  createAdjustment: (data: AdjustmentCreatePayload) =>
    http.post<Refund>("/orders/adjustments", data),

  listBrushCosts: (params?: BrushCostListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<BrushOrderCost>>("/orders/brush-costs", params, config),
  createBrushCost: (data: BrushCostCreatePayload) =>
    http.post<BrushOrderCost>("/orders/brush-costs", data),
  settleBrushCost: (id: number) =>
    http.patch<BrushOrderCost>(`/orders/brush-costs/${id}/settle`),

  generateStatements: (data: { period: string; customer_id?: number; remark?: string }) =>
    http.post<{ count: number; statements: MonthlyStatement[] }>("/orders/statements/generate", data),
  listStatements: (params?: StatementListQuery, config?: HttpRequestConfig) =>
    http.get<MonthlyStatementListResponse>("/orders/statements", params, config),
  getStatement: (id: number, config?: HttpRequestConfig) =>
    http.get<MonthlyStatement>(`/orders/statements/${id}`, undefined, config),
  confirmStatement: (id: number) =>
    http.patch<MonthlyStatement>(`/orders/statements/${id}/confirm`),
  settleStatement: (id: number, data: StatementSettlePayload) =>
    http.post<MonthlyStatement>(`/orders/statements/${id}/settle`, data),
  exportStatement: (id: number, filename: string) =>
    http.download(`/orders/statements/${id}/export`, filename),
};
