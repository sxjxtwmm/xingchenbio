import { http, type HttpRequestConfig } from "@/utils/request";
import type {
  ContractClause,
  ContractDetail,
  ContractDirection,
  ContractFreightPayer,
  ContractListResponse,
  ContractPartySnapshot,
  ContractSettlementType,
  ContractStatus,
  ContractTaxMode,
  ContractTemplate,
  ContractType,
} from "@/types/api";

export interface ContractTemplateQuery {
  direction?: ContractDirection;
  contract_type?: ContractType;
  status?: number;
}

export interface ContractTemplateCreatePayload {
  template_code: string;
  template_name: string;
  direction: ContractDirection;
  contract_type: ContractType;
  title_text: string;
  default_tax_mode: ContractTaxMode;
  clauses: ContractClause[];
  is_default?: number;
  status?: number;
}

export interface ContractTemplateUpdatePayload {
  template_name?: string;
  title_text?: string;
  default_tax_mode?: ContractTaxMode;
  clauses?: ContractClause[];
  is_default?: number;
  status?: number;
}

export interface ContractQuery {
  direction?: ContractDirection;
  contract_type?: ContractType;
  status?: ContractStatus;
  customer_id?: number;
  supplier_id?: number;
  shop_id?: number;
  employee_id?: number;
  start_date?: string;
  end_date?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}

export type PartySnapshotOverridePayload = Partial<ContractPartySnapshot>;

export interface ContractItemPayload {
  sku_id?: number | null;
  product_name: string;
  spec_text?: string;
  package_size?: string;
  unit: string;
  quantity: string | number;
  unit_price: string | number;
  quality_standard?: string;
  item_remark?: string;
}

export interface ContractCreatePayload {
  direction: ContractDirection;
  contract_type: ContractType;
  title?: string;
  template_id?: number | null;
  customer_id?: number | null;
  supplier_id?: number | null;
  contact_id?: number | null;
  shop_id?: number | null;
  entity_id?: number | null;
  employee_id?: number | null;
  source_order_id?: number | null;
  source_purchase_id?: number | null;
  sign_date?: string | null;
  valid_until?: string | null;
  sign_place?: string;
  tax_mode?: ContractTaxMode;
  tax_rate?: string | number | null;
  settlement_type?: ContractSettlementType;
  deposit_ratio?: string | number | null;
  monthly_due_day?: number | null;
  freight_payer?: ContractFreightPayer;
  delivery_days?: number | null;
  delivery_address?: string;
  delivery_contact?: string;
  delivery_phone?: string;
  party_a_override?: PartySnapshotOverridePayload | null;
  party_b_override?: PartySnapshotOverridePayload | null;
  clauses?: ContractClause[] | null;
  items: ContractItemPayload[];
  remark?: string;
}

export interface ContractUpdatePayload {
  contract_type?: ContractType;
  title?: string;
  template_id?: number | null;
  contact_id?: number | null;
  shop_id?: number | null;
  entity_id?: number | null;
  employee_id?: number | null;
  sign_date?: string | null;
  valid_until?: string | null;
  sign_place?: string;
  tax_mode?: ContractTaxMode;
  tax_rate?: string | number | null;
  settlement_type?: ContractSettlementType;
  deposit_ratio?: string | number | null;
  monthly_due_day?: number | null;
  freight_payer?: ContractFreightPayer;
  delivery_days?: number | null;
  delivery_address?: string;
  delivery_contact?: string;
  delivery_phone?: string;
  party_a_override?: PartySnapshotOverridePayload | null;
  party_b_override?: PartySnapshotOverridePayload | null;
  clauses?: ContractClause[] | null;
  items?: ContractItemPayload[];
  remark?: string;
}

export const contractApi = {
  listTemplates: (params?: ContractTemplateQuery, config?: HttpRequestConfig) =>
    http.get<ContractTemplate[]>("/contracts/templates", params, config),
  createTemplate: (data: ContractTemplateCreatePayload) =>
    http.post<ContractTemplate>("/contracts/templates", data),
  updateTemplate: (id: number, data: ContractTemplateUpdatePayload) =>
    http.put<ContractTemplate>(`/contracts/templates/${id}`, data),

  list: (params?: ContractQuery, config?: HttpRequestConfig) =>
    http.get<ContractListResponse>("/contracts", params, config),
  get: (id: number, config?: HttpRequestConfig) =>
    http.get<ContractDetail>(`/contracts/${id}`, undefined, config),
  create: (data: ContractCreatePayload) =>
    http.post<ContractDetail>("/contracts", data),
  update: (id: number, data: ContractUpdatePayload) =>
    http.put<ContractDetail>(`/contracts/${id}`, data),
  duplicate: (id: number) =>
    http.post<ContractDetail>(`/contracts/${id}/duplicate`, {}),

  submit: (id: number, remark = "") =>
    http.post<ContractDetail>(`/contracts/${id}/submit`, { remark }),
  approve: (id: number, remark = "") =>
    http.post<ContractDetail>(`/contracts/${id}/approve`, { remark }),
  reject: (id: number, remark: string) =>
    http.post<ContractDetail>(`/contracts/${id}/reject`, { remark }),
  markSent: (id: number, remark = "") =>
    http.post<ContractDetail>(`/contracts/${id}/mark-sent`, { remark }),
  markSigned: (id: number, payload: { sign_date?: string | null; remark?: string } = {}) =>
    http.post<ContractDetail>(`/contracts/${id}/mark-signed`, payload),
  complete: (id: number, remark = "") =>
    http.post<ContractDetail>(`/contracts/${id}/complete`, { remark }),
  voidContract: (id: number, reason: string) =>
    http.post<ContractDetail>(`/contracts/${id}/void`, { reason }),

  uploadSignedFile: (id: number, file: File, markSigned = false) => {
    const formData = new FormData();
    formData.append("file", file);
    if (markSigned) {
      formData.append("mark_signed", "true");
    }
    return http.post<ContractDetail>(`/contracts/${id}/signed-file`, formData, {
      timeout: 60_000,
    });
  },
  fetchSignedFileBlob: (id: number, download = false, config?: HttpRequestConfig) =>
    http.getBlob(
      `/contracts/${id}/signed-file`,
      download ? { download: 1 } : undefined,
      config,
    ),
  downloadSignedFile: (id: number, fallbackFilename: string) =>
    http.download(`/contracts/${id}/signed-file`, fallbackFilename, { download: 1 }),
};
