import { http } from "@/utils/request";
import type {
  AuditLog,
  CurrentUser,
  LoginResponse,
  PaginatedData,
  Permission,
  Role,
  UserAccount,
} from "@/types/api";

export const authApi = {
  bootstrap: (data: {
    company_code: string;
    company_name: string;
    username: string;
    password: string;
    employee_name?: string;
  }) => http.post("/auth/bootstrap", data),
  login: (data: { company_code: string; username: string; password: string }) =>
    http.post<LoginResponse>("/auth/login", data),
  me: () => http.get<CurrentUser>("/auth/me"),
  changePassword: (data: { old_password: string; new_password: string }) =>
    http.post<{ access_token: string; refresh_token: string }>("/auth/change-password", data),

  listUsers: () => http.get<UserAccount[]>("/auth/users"),
  createUser: (data: Record<string, unknown>) => http.post<UserAccount>("/auth/users", data),
  updateUser: (id: number, data: Record<string, unknown>) =>
    http.patch<UserAccount>(`/auth/users/${id}`, data),
  deleteUser: (id: number) => http.delete(`/auth/users/${id}`),
  assignUserRoles: (id: number, ids: number[]) => http.post(`/auth/users/${id}/roles`, { ids }),

  listRoles: () => http.get<Role[]>("/auth/roles"),
  createRole: (data: Record<string, unknown>) => http.post<Role>("/auth/roles", data),
  seedPresetRoles: () => http.post<Role[]>("/auth/roles/seed-presets"),
  updateRole: (id: number, data: Record<string, unknown>) => http.put<Role>(`/auth/roles/${id}`, data),
  deleteRole: (id: number) => http.delete(`/auth/roles/${id}`),
  assignRolePermissions: (id: number, ids: number[]) =>
    http.post(`/auth/roles/${id}/permissions`, { ids }),

  listPermissions: () => http.get<Permission[]>("/auth/permissions"),
  createPermission: (data: Record<string, unknown>) =>
    http.post<Permission>("/auth/permissions", data),

  listAuditLogs: (params?: Record<string, unknown>) =>
    http.get<PaginatedData<AuditLog>>("/auth/audit-logs", params),

  issueIdempotencyToken: (bizType: string) =>
    http.post<{ idempotency_key: string; biz_type: string; issued_at: string }>(
      "/auth/idempotency-token",
      { biz_type: bizType },
    ),
};
