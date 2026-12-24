import { http, type HttpRequestConfig } from "@/utils/request";
import type {
  Employee,
  EmployeeShopCharge,
  LegalEntity,
  Shop,
  SysDict,
  Warehouse,
} from "@/types/api";

export interface LegalEntityQuery {
  taxpayer_type?: string;
  status?: number;
  keyword?: string;
}

export interface ShopListQuery {
  platform?: string;
  entity_id?: number;
  taxpayer_type?: string;
}

export interface ShopChargeQuery {
  shop_id?: number;
  employee_id?: number;
  is_valid?: number;
}

export interface ShopChargeCreatePayload {
  employee_id: number;
  shop_id: number;
  start_date?: string;
  end_date?: string | null;
}

export const orgApi = {
  listEntities: (params?: LegalEntityQuery, config?: HttpRequestConfig) =>
    http.get<LegalEntity[]>("/org/entities", params, config),
  createEntity: (data: Partial<LegalEntity>) => http.post<LegalEntity>("/org/entities", data),
  updateEntity: (id: number, data: Partial<LegalEntity>) =>
    http.put<LegalEntity>(`/org/entities/${id}`, data),
  deleteEntity: (id: number) => http.delete(`/org/entities/${id}`),

  listShops: (params?: string | ShopListQuery, config?: HttpRequestConfig) =>
    http.get<Shop[]>(
      "/org/shops",
      typeof params === "string" ? (params ? { platform: params } : undefined) : params,
      config,
    ),
  createShop: (data: Partial<Shop>) => http.post<Shop>("/org/shops", data),
  updateShop: (id: number, data: Partial<Shop>) => http.put<Shop>(`/org/shops/${id}`, data),
  deleteShop: (id: number) => http.delete(`/org/shops/${id}`),

  listWarehouses: (config?: HttpRequestConfig) =>
    http.get<Warehouse[]>("/org/warehouses", undefined, config),
  createWarehouse: (data: Partial<Warehouse>) => http.post<Warehouse>("/org/warehouses", data),
  updateWarehouse: (id: number, data: Partial<Warehouse>) =>
    http.put<Warehouse>(`/org/warehouses/${id}`, data),
  deleteWarehouse: (id: number) => http.delete(`/org/warehouses/${id}`),

  listEmployees: (status?: number, config?: HttpRequestConfig) =>
    http.get<Employee[]>("/org/employees", status !== undefined ? { status } : undefined, config),
  createEmployee: (data: Partial<Employee>) => http.post<Employee>("/org/employees", data),
  updateEmployee: (id: number, data: Pick<Employee, "phone" | "address">) =>
    http.put<Employee>(`/org/employees/${id}`, data),
  updateEmployeeStatus: (id: number, status: 0 | 1) =>
    http.patch<Employee>(`/org/employees/${id}/status`, { status }),

  listShopCharges: (params?: ShopChargeQuery, config?: HttpRequestConfig) =>
    http.get<EmployeeShopCharge[]>("/org/shop-charges", params, config),
  createShopCharge: (data: ShopChargeCreatePayload) =>
    http.post<EmployeeShopCharge>("/org/shop-charges", data),
  deactivateShopCharge: (id: number) =>
    http.patch<EmployeeShopCharge>(`/org/shop-charges/${id}/deactivate`),
  deleteShopCharge: (id: number) => http.delete(`/org/shop-charges/${id}`),

  listDicts: (dictType?: string, config?: HttpRequestConfig) =>
    http.get<SysDict[]>("/org/dicts", dictType ? { dict_type: dictType } : undefined, config),
  createDict: (data: Partial<SysDict>) => http.post<SysDict>("/org/dicts", data),
  updateDict: (id: number, data: Partial<SysDict>) => http.put<SysDict>(`/org/dicts/${id}`, data),
  deleteDict: (id: number) => http.delete(`/org/dicts/${id}`),
};
