import { http } from "@/utils/request";
import type {
  Employee,
  EmployeeShopCharge,
  LegalEntity,
  Shop,
  SysDict,
  Warehouse,
} from "@/types/api";

export const orgApi = {
  listEntities: (params?: Record<string, unknown>) =>
    http.get<LegalEntity[]>("/org/entities", params),
  createEntity: (data: Partial<LegalEntity>) => http.post<LegalEntity>("/org/entities", data),
  updateEntity: (id: number, data: Partial<LegalEntity>) =>
    http.put<LegalEntity>(`/org/entities/${id}`, data),
  deleteEntity: (id: number) => http.delete(`/org/entities/${id}`),

  listShops: (params?: string | Record<string, unknown>) =>
    http.get<Shop[]>(
      "/org/shops",
      typeof params === "string" ? (params ? { platform: params } : undefined) : params,
    ),
  createShop: (data: Partial<Shop>) => http.post<Shop>("/org/shops", data),
  updateShop: (id: number, data: Partial<Shop>) => http.put<Shop>(`/org/shops/${id}`, data),
  deleteShop: (id: number) => http.delete(`/org/shops/${id}`),

  listWarehouses: () => http.get<Warehouse[]>("/org/warehouses"),
  createWarehouse: (data: Partial<Warehouse>) => http.post<Warehouse>("/org/warehouses", data),
  updateWarehouse: (id: number, data: Partial<Warehouse>) =>
    http.put<Warehouse>(`/org/warehouses/${id}`, data),
  deleteWarehouse: (id: number) => http.delete(`/org/warehouses/${id}`),

  listEmployees: (status?: number) =>
    http.get<Employee[]>("/org/employees", status !== undefined ? { status } : undefined),
  createEmployee: (data: Partial<Employee>) => http.post<Employee>("/org/employees", data),
  updateEmployee: (id: number, data: Pick<Employee, "phone" | "address">) =>
    http.put<Employee>(`/org/employees/${id}`, data),
  updateEmployeeStatus: (id: number, status: 0 | 1) =>
    http.patch<Employee>(`/org/employees/${id}/status`, { status }),

  listShopCharges: (params?: Record<string, unknown>) =>
    http.get<EmployeeShopCharge[]>("/org/shop-charges", params),
  createShopCharge: (data: Record<string, unknown>) =>
    http.post<EmployeeShopCharge>("/org/shop-charges", data),
  deactivateShopCharge: (id: number) =>
    http.patch<EmployeeShopCharge>(`/org/shop-charges/${id}/deactivate`),
  deleteShopCharge: (id: number) => http.delete(`/org/shop-charges/${id}`),

  listDicts: (dictType?: string) =>
    http.get<SysDict[]>("/org/dicts", dictType ? { dict_type: dictType } : undefined),
  createDict: (data: Partial<SysDict>) => http.post<SysDict>("/org/dicts", data),
  updateDict: (id: number, data: Partial<SysDict>) => http.put<SysDict>(`/org/dicts/${id}`, data),
  deleteDict: (id: number) => http.delete(`/org/dicts/${id}`),
};
