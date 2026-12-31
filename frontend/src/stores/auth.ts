import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { authApi } from "@/api/auth";
import {
  PURCHASE_CONTRACT_VIEW_PERMS,
  SALES_CONTRACT_VIEW_PERMS,
  SUPPLIER_SOURCE_VIEW_PERMS,
} from "@/constants/permissions";
import type { CurrentUser } from "@/types/api";
import { tokenStorage, TOKEN_REFRESH_EVENT } from "@/utils/request";

const USER_STORAGE_KEY = "xc_current_user";

let tokenListenerBound = false;

export const useAuthStore = defineStore("auth", () => {
  const accessToken = ref<string>(tokenStorage.getAccess());
  const hydrated = ref(false);
  let hydratePromise: Promise<CurrentUser | null> | null = null;

  const user = ref<CurrentUser | null>(
    (() => {
      try {
        const raw = localStorage.getItem(USER_STORAGE_KEY);
        return raw ? (JSON.parse(raw) as CurrentUser) : null;
      } catch {
        return null;
      }
    })(),
  );

  if (typeof window !== "undefined" && !tokenListenerBound) {
    tokenListenerBound = true;
    window.addEventListener(TOKEN_REFRESH_EVENT, (ev: Event) => {
      const next = (ev as CustomEvent<string>).detail || "";
      accessToken.value = next;
      if (!next) {
        user.value = null;
        hydrated.value = false;
        hydratePromise = null;
      }
    });
  }

  const isAuthenticated = computed(() => Boolean(accessToken.value));
  const isSuperAdmin = computed(() => Boolean(user.value?.is_super_admin));
  const dataScope = computed<"SELF" | "SHOP" | "COMPANY">(
    () => user.value?.data_scope || "SELF",
  );
  const isCompanyScope = computed(
    () => isSuperAdmin.value || dataScope.value === "COMPANY",
  );
  const isShopScope = computed(() => dataScope.value === "SHOP");
  const isSelfScope = computed(() => !isSuperAdmin.value && dataScope.value === "SELF");

  function hasPerm(perm: string): boolean {
    if (!user.value) return false;
    if (user.value.is_super_admin || user.value.permissions.includes("*")) return true;
    return user.value.permissions.includes(perm);
  }

  function hasAnyPerm(perms: string | string[]): boolean {
    if (!perms || (Array.isArray(perms) && !perms.length)) return true;
    const list = Array.isArray(perms) ? perms : [perms];
    return list.some((p) => hasPerm(p));
  }

  const canViewSupplierSource = computed(() => hasAnyPerm(SUPPLIER_SOURCE_VIEW_PERMS));
  const canViewCrossShopStats = computed(
    () => isCompanyScope.value || hasPerm("report:read"),
  );
  const canViewAllFollowUps = computed(() => isCompanyScope.value);
  const canManageAllCustomers = computed(() => isCompanyScope.value);

  const canViewSalesContracts = computed(() => hasAnyPerm(SALES_CONTRACT_VIEW_PERMS));
  const canWriteSalesContracts = computed(() => hasPerm("contract:write"));
  const canApproveSalesContracts = computed(() => hasPerm("contract:approve"));
  const canViewPurchaseContracts = computed(
    () => canViewSupplierSource.value && hasAnyPerm(PURCHASE_CONTRACT_VIEW_PERMS),
  );
  const canWritePurchaseContracts = computed(
    () => canViewSupplierSource.value && hasPerm("contract:purchase_write"),
  );
  const canApprovePurchaseContracts = computed(
    () => canViewSupplierSource.value && hasPerm("contract:purchase_approve"),
  );

  async function login(username: string, password: string) {
    const res = await authApi.login({ username, password }, { silent: true });
    accessToken.value = res.access_token;
    user.value = res.user;
    hydrated.value = true;
    hydratePromise = null;
    tokenStorage.setTokens(res.access_token, res.refresh_token);
    localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(res.user));
  }

  async function changePassword(oldPassword: string, newPassword: string) {
    const res = await authApi.changePassword({
      old_password: oldPassword,
      new_password: newPassword,
    });
    accessToken.value = res.access_token;
    tokenStorage.setTokens(res.access_token, res.refresh_token);
  }

  async function fetchMe(): Promise<CurrentUser | null> {
    if (!accessToken.value) {
      user.value = null;
      hydrated.value = false;
      return null;
    }
    const me = await authApi.me({ silent: true });
    // Full replacement: prevents revoked roles/permissions/shop_ids from surviving in localStorage
    user.value = me;
    hydrated.value = true;
    localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(me));
    return me;
  }

  async function ensureHydrated(): Promise<CurrentUser | null> {
    if (!accessToken.value) return null;
    if (hydrated.value && user.value) return user.value;
    if (!hydratePromise) {
      hydratePromise = fetchMe()
        .catch(() => user.value)
        .finally(() => {
          hydratePromise = null;
        });
    }
    return hydratePromise;
  }

  function clearSession() {
    accessToken.value = "";
    user.value = null;
    hydrated.value = false;
    hydratePromise = null;
    tokenStorage.clear();
    localStorage.removeItem(USER_STORAGE_KEY);
  }

  async function logout() {
    if (accessToken.value) {
      await authApi.logout().catch(() => {});
    }
    clearSession();
  }

  return {
    accessToken,
    user,
    hydrated,
    isAuthenticated,
    isSuperAdmin,
    dataScope,
    isCompanyScope,
    isShopScope,
    isSelfScope,
    canViewSupplierSource,
    canViewCrossShopStats,
    canViewAllFollowUps,
    canManageAllCustomers,
    canViewSalesContracts,
    canWriteSalesContracts,
    canApproveSalesContracts,
    canViewPurchaseContracts,
    canWritePurchaseContracts,
    canApprovePurchaseContracts,
    hasPerm,
    hasAnyPerm,
    login,
    changePassword,
    fetchMe,
    ensureHydrated,
    clearSession,
    logout,
  };
});
