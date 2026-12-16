import { http } from "@/utils/request";
import type {
  CompanyContact,
  CrossShopStat,
  Customer,
  CustomerCreditSummary,
  CustomerFollowUp,
  CustomerTimelineResponse,
  FollowUpSummaryResponse,
  PaginatedData,
  Supplier,
  SupplierQuote,
} from "@/types/api";

export const partnerApi = {
  listCustomers: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<Customer>>("/partners/customers", params),
  getCustomer: (id: number) => http.get<Customer>(`/partners/customers/${id}`),
  createCustomer: (data: Record<string, unknown>) => http.post<Customer>("/partners/customers", data),
  updateCustomer: (id: number, data: Record<string, unknown>) =>
    http.put<Customer>(`/partners/customers/${id}`, data),
  releaseCustomer: (id: number) => http.post<Customer>(`/partners/customers/${id}/release`, {}),
  claimCustomer: (id: number, data?: { shop_id?: number; customer_type?: number }) =>
    http.post<Customer>(`/partners/customers/${id}/claim`, data || {}),
  deleteCustomer: (id: number) => http.delete(`/partners/customers/${id}`),
  createFollowUp: (customerId: number, data: Record<string, unknown>) =>
    http.post<CustomerFollowUp>(`/partners/customers/${customerId}/follow-ups`, data),
  getCustomerTimeline: (customerId: number) =>
    http.get<CustomerTimelineResponse>(`/partners/customers/${customerId}/timeline`),
  listFollowUps: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<CustomerFollowUp>>("/partners/follow-ups", params),
  getFollowUpSummary: (params?: Record<string, unknown>) =>
    http.get<FollowUpSummaryResponse>("/partners/follow-ups/summary", params),
  deleteFollowUp: (followUpId: number) => http.delete(`/partners/follow-ups/${followUpId}`),
  getCrossShopStats: (id: number, includeBrush = false) =>
    http.get<CrossShopStat>(`/partners/customers/${id}/cross-shop-stats`, {
      include_brush: includeBrush,
    }),
  getCreditSummary: (id: number) =>
    http.get<CustomerCreditSummary>(`/partners/customers/${id}/credit-summary`),
  mergeCustomers: (sourceIds: number[], targetId: number) =>
    http.post("/partners/customers/merge", {
      source_customer_ids: sourceIds,
      target_customer_id: targetId,
    }),

  listCustomerContacts: (customerId: number) =>
    http.get<CompanyContact[]>(`/partners/customers/${customerId}/contacts`),
  addCustomerContact: (customerId: number, data: Record<string, unknown>) =>
    http.post<CompanyContact>(`/partners/customers/${customerId}/contacts`, data),
  listSupplierContacts: (supplierId: number) =>
    http.get<CompanyContact[]>(`/partners/suppliers/${supplierId}/contacts`),
  addSupplierContact: (supplierId: number, data: Record<string, unknown>) =>
    http.post<CompanyContact>(`/partners/suppliers/${supplierId}/contacts`, data),
  deleteContact: (contactId: number) => http.delete(`/partners/contacts/${contactId}`),

  listSuppliers: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<Supplier>>("/partners/suppliers", params),
  createSupplier: (data: Record<string, unknown>) => http.post<Supplier>("/partners/suppliers", data),
  updateSupplier: (id: number, data: Record<string, unknown>) =>
    http.put<Supplier>(`/partners/suppliers/${id}`, data),
  deleteSupplier: (id: number) => http.delete(`/partners/suppliers/${id}`),

  listQuotes: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<SupplierQuote>>("/partners/supplier-quotes", params),
  createQuote: (data: Record<string, unknown>) =>
    http.post<SupplierQuote>("/partners/supplier-quotes", data),
  createQuotesBatch: (data: Record<string, unknown>) =>
    http.post<{ batch_quote_no: string; count: number; items: SupplierQuote[] }>(
      "/partners/supplier-quotes/batch",
      data,
    ),
  updateQuote: (id: number, data: Record<string, unknown>) =>
    http.put<SupplierQuote>(`/partners/supplier-quotes/${id}`, data),
  voidQuote: (id: number) => http.patch<SupplierQuote>(`/partners/supplier-quotes/${id}/void`),
};
