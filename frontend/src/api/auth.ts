import { http, type HttpRequestConfig } from "@/utils/request";
import type {
  AuditLog,
  CurrentUser,
  LoginResponse,
  PaginatedData,
  Permission,
  Role,
  UserAccount,
} from "@/types/api";

export interface UserCreatePayload {
  username: string;
  password: string;
  employee_id?: number | null;
  data_scope?: string;
  is_super_admin?: number;
  role_ids?: number[];
}

export interface UserUpdatePayload {
  employee_id?: number | null;
  status?: number;
  data_scope?: string;
  is_super_admin?: number;
  new_password?: string;
}

export interface RoleCreatePayload {
  role_code: string;
  role_name: string;
  data_scope?: string;
  remark?: string;
}

export interface RoleUpdatePayload {
  role_name?: string;
  data_scope?: string;
  remark?: string;
}

export interface PermissionCreatePayload {
  perm_code: string;
  perm_name: string;
  resource: string;
  action: string;
}

export interface AuditLogQuery {
  module?: string;
  action?: string;
  biz_id?: string;
  operator_id?: number;
  page?: number;
  page_size?: number;
}

export const authApi = {
  login: (data: { username: string; password: string }, config?: HttpRequestConfig) =>
    http.post<LoginResponse>("/auth/login", data, config),
  logout: () => http.post<null>("/auth/logout"),
  me: (config?: HttpRequestConfig) => http.get<CurrentUser>("/auth/me", undefined, config),
  changePassword: (data: { old_password: string; new_password: string }) =>
    http.post<{ access_token: string; refresh_token: string }>("/auth/change-password", data),

  listUsers: (config?: HttpRequestConfig) =>
    http.get<UserAccount[]>("/auth/users", undefined, config),
  createUser: (data: UserCreatePayload) => http.post<UserAccount>("/auth/users", data),
  updateUser: (id: number, data: UserUpdatePayload) =>
    http.patch<UserAccount>(`/auth/users/${id}`, data),
  unlockUser: (id: number) => http.post<UserAccount>(`/auth/users/${id}/unlock`),
  deleteUser: (id: number) => http.delete(`/auth/users/${id}`),
  assignUserRoles: (id: number, ids: number[]) => http.post(`/auth/users/${id}/roles`, { ids }),

  listRoles: (config?: HttpRequestConfig) => http.get<Role[]>("/auth/roles", undefined, config),
  createRole: (data: RoleCreatePayload) => http.post<Role>("/auth/roles", data),
  seedPresetRoles: () => http.post<Role[]>("/auth/roles/seed-presets"),
  updateRole: (id: number, data: RoleUpdatePayload) => http.put<Role>(`/auth/roles/${id}`, data),
  deleteRole: (id: number) => http.delete(`/auth/roles/${id}`),
  assignRolePermissions: (id: number, ids: number[]) =>
    http.post(`/auth/roles/${id}/permissions`, { ids }),

  listPermissions: (config?: HttpRequestConfig) =>
    http.get<Permission[]>("/auth/permissions", undefined, config),
  createPermission: (data: PermissionCreatePayload) =>
    http.post<Permission>("/auth/permissions", data),

  listAuditLogs: (params?: AuditLogQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<AuditLog>>("/auth/audit-logs", params, config),

  issueIdempotencyToken: (bizType: string) =>
    http.post<{ idempotency_key: string; biz_type: string; issued_at: string }>(
      "/auth/idempotency-token",
      { biz_type: bizType },
    ),
};
