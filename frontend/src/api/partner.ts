import { http, type HttpRequestConfig } from "@/utils/request";
import type {
  CompanyContact,
  CrossShopStat,
  Customer,
  CustomerCreditSummary,
  CustomerFollowStage,
  CustomerFollowUp,
  CustomerTimelineResponse,
  FollowUpFunnelResponse,
  FollowUpLostReason,
  FollowUpSummaryResponse,
  FollowUpTaskListResponse,
  FollowUpType,
  PaginatedData,
  Supplier,
  SupplierQuote,
} from "@/types/api";

export interface CustomerListQuery {
  keyword?: string;
  customer_type?: number;
  level?: string;
  pool_scope?: "ALL" | "PRIVATE" | "PUBLIC";
  owner_shop_id?: number;
  owner_employee_id?: number;
  settlement_type?: "PREPAID" | "MONTHLY";
  follow_stage?: string;
  follow_status?: string;
  page?: number;
  page_size?: number;
}

export interface CustomerWritePayload {
  customer_type?: number;
  customer_name?: string;
  license_name?: string;
  credit_code?: string;
  contact_person?: string;
  phone?: string;
  level?: "NORMAL" | "VIP" | "SVIP";
  owner_shop_id?: number | null;
  owner_employee_id?: number | null;
  is_public_pool?: number;
  interested_products?: string[];
  settlement_type?: "PREPAID" | "MONTHLY";
  monthly_due_day?: number;
  credit_limit?: string | number;
  status?: number;
}

export interface FollowUpCreatePayload {
  follow_type: FollowUpType;
  stage: CustomerFollowStage;
  contact_id?: number | null;
  expected_amount?: string | number | null;
  lost_reason?: FollowUpLostReason | null;
  content: string;
  next_follow_at?: string | null;
  next_plan?: string;
  interested_products?: string[];
}

export interface FollowUpUpdatePayload {
  follow_type?: FollowUpType;
  stage?: CustomerFollowStage;
  contact_id?: number | null;
  expected_amount?: string | number | null;
  lost_reason?: FollowUpLostReason | null;
  content?: string;
  next_follow_at?: string | null;
  next_plan?: string;
}

export interface FollowUpTaskQuery {
  bucket?: "ALL" | "OVERDUE" | "DUE_TODAY" | "STALE" | "POOL_RISK" | "NO_FOLLOW";
  shop_id?: number;
  employee_id?: number;
  stage?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface FollowUpFunnelQuery {
  shop_id?: number;
  employee_id?: number;
}

export interface FollowUpListQuery {
  customer_id?: number;
  shop_id?: number;
  employee_id?: number;
  stage?: string;
  follow_type?: string;
  start_date?: string;
  end_date?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export interface FollowUpSummaryQuery {
  shop_id?: number;
  start_date?: string;
  end_date?: string;
}

export interface ContactCreatePayload {
  contact_name: string;
  contact_phone: string;
  position?: string;
  is_default?: number;
  remark?: string;
}

export interface SupplierListQuery {
  keyword?: string;
  taxpayer_type?: string;
  status?: number;
  page?: number;
  page_size?: number;
}

export interface SupplierWritePayload {
  supplier_code?: string;
  supplier_name?: string;
  contact_person?: string;
  contact_phone?: string;
  address?: string;
  bank_name?: string;
  bank_account?: string;
  bank_cnaps?: string;
  credit_code?: string;
  taxpayer_type?: string | null;
  registered_capital?: string;
  status?: number;
}

export interface SupplierQuoteQuery {
  keyword?: string;
  supplier_id?: number;
  sku_id?: number;
  active_only?: boolean;
  page?: number;
  page_size?: number;
}

export interface SupplierQuoteWritePayload {
  supplier_id: number;
  sku_id: number;
  quote_price: string | number;
  is_tax_included?: number;
  min_order_qty?: string | number;
  quote_date?: string;
  valid_start_date?: string;
  valid_end_date?: string | null;
  remark?: string;
}

export interface SupplierQuotesBatchPayload {
  supplier_id: number;
  quote_date?: string;
  valid_start_date?: string;
  valid_end_date?: string | null;
  is_tax_included?: number;
  remark?: string;
  items: Array<{
    sku_id: number;
    quote_price: string | number;
    is_tax_included?: number;
    min_order_qty?: string | number;
    remark?: string;
  }>;
}

export const partnerApi = {
  listCustomers: (params?: CustomerListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<Customer>>("/partners/customers", params, config),
  getCustomer: (id: number, config?: HttpRequestConfig) =>
    http.get<Customer>(`/partners/customers/${id}`, undefined, config),
  createCustomer: (data: CustomerWritePayload) => http.post<Customer>("/partners/customers", data),
  updateCustomer: (id: number, data: CustomerWritePayload) =>
    http.put<Customer>(`/partners/customers/${id}`, data),
  releaseCustomer: (id: number) => http.post<Customer>(`/partners/customers/${id}/release`, {}),
  batchReleaseCustomers: (data: { customer_ids: number[]; reason?: string }) =>
    http.post<{ released_count: number; released_ids: number[]; skipped_ids: number[] }>(
      "/partners/customers/batch-release",
      data,
    ),
  claimCustomer: (id: number, data?: { shop_id?: number; customer_type?: number }) =>
    http.post<Customer>(`/partners/customers/${id}/claim`, data || {}),
  deleteCustomer: (id: number) => http.delete(`/partners/customers/${id}`),
  createFollowUp: (customerId: number, data: FollowUpCreatePayload) =>
    http.post<CustomerFollowUp>(`/partners/customers/${customerId}/follow-ups`, data),
  updateFollowUp: (followUpId: number, data: FollowUpUpdatePayload) =>
    http.put<CustomerFollowUp>(`/partners/follow-ups/${followUpId}`, data),
  commentFollowUp: (followUpId: number, comment: string) =>
    http.post<CustomerFollowUp>(`/partners/follow-ups/${followUpId}/comment`, { comment }),
  getCustomerTimeline: (
    customerId: number,
    params?: { event_type?: string },
    config?: HttpRequestConfig,
  ) => http.get<CustomerTimelineResponse>(`/partners/customers/${customerId}/timeline`, params, config),
  listFollowUps: (params?: FollowUpListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<CustomerFollowUp>>("/partners/follow-ups", params, config),
  listFollowUpTasks: (params?: FollowUpTaskQuery, config?: HttpRequestConfig) =>
    http.get<FollowUpTaskListResponse>("/partners/follow-ups/tasks", params, config),
  getFollowUpFunnel: (params?: FollowUpFunnelQuery, config?: HttpRequestConfig) =>
    http.get<FollowUpFunnelResponse>("/partners/follow-ups/funnel", params, config),
  exportFollowUps: (params?: FollowUpListQuery) =>
    http.download("/partners/follow-ups/export", "customer_follow_ups.xlsx", params),
  getFollowUpSummary: (params?: FollowUpSummaryQuery, config?: HttpRequestConfig) =>
    http.get<FollowUpSummaryResponse>("/partners/follow-ups/summary", params, config),
  deleteFollowUp: (followUpId: number) => http.delete(`/partners/follow-ups/${followUpId}`),
  getCrossShopStats: (id: number, includeBrush = false, config?: HttpRequestConfig) =>
    http.get<CrossShopStat>(
      `/partners/customers/${id}/cross-shop-stats`,
      { include_brush: includeBrush },
      config,
    ),
  getCreditSummary: (id: number, config?: HttpRequestConfig) =>
    http.get<CustomerCreditSummary>(`/partners/customers/${id}/credit-summary`, undefined, config),
  mergeCustomers: (sourceIds: number[], targetId: number) =>
    http.post("/partners/customers/merge", {
      source_customer_ids: sourceIds,
      target_customer_id: targetId,
    }),

  listCustomerContacts: (customerId: number, config?: HttpRequestConfig) =>
    http.get<CompanyContact[]>(`/partners/customers/${customerId}/contacts`, undefined, config),
  addCustomerContact: (customerId: number, data: ContactCreatePayload) =>
    http.post<CompanyContact>(`/partners/customers/${customerId}/contacts`, data),
  listSupplierContacts: (supplierId: number, config?: HttpRequestConfig) =>
    http.get<CompanyContact[]>(`/partners/suppliers/${supplierId}/contacts`, undefined, config),
  addSupplierContact: (supplierId: number, data: ContactCreatePayload) =>
    http.post<CompanyContact>(`/partners/suppliers/${supplierId}/contacts`, data),
  deleteContact: (contactId: number) => http.delete(`/partners/contacts/${contactId}`),

  listSuppliers: (params?: SupplierListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<Supplier>>("/partners/suppliers", params, config),
  createSupplier: (data: SupplierWritePayload) => http.post<Supplier>("/partners/suppliers", data),
  updateSupplier: (id: number, data: SupplierWritePayload) =>
    http.put<Supplier>(`/partners/suppliers/${id}`, data),
  deleteSupplier: (id: number) => http.delete(`/partners/suppliers/${id}`),

  listQuotes: (params?: SupplierQuoteQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<SupplierQuote>>("/partners/supplier-quotes", params, config),
  createQuote: (data: SupplierQuoteWritePayload) =>
    http.post<SupplierQuote>("/partners/supplier-quotes", data),
  createQuotesBatch: (data: SupplierQuotesBatchPayload) =>
    http.post<{ batch_quote_no: string; count: number; items: SupplierQuote[] }>(
      "/partners/supplier-quotes/batch",
      data,
    ),
  updateQuote: (id: number, data: Partial<SupplierQuoteWritePayload>) =>
    http.put<SupplierQuote>(`/partners/supplier-quotes/${id}`, data),
  voidQuote: (id: number) => http.patch<SupplierQuote>(`/partners/supplier-quotes/${id}/void`),
};
