import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { authApi } from "@/api/auth";
import type { CurrentUser } from "@/types/api";
import { tokenStorage, TOKEN_REFRESH_EVENT } from "@/utils/request";

const USER_STORAGE_KEY = "xc_current_user";

export const useAuthStore = defineStore("auth", () => {
  const accessToken = ref<string>(tokenStorage.getAccess());
  if (typeof window !== "undefined") {
    window.addEventListener(TOKEN_REFRESH_EVENT, (ev: Event) => {
      const next = (ev as CustomEvent<string>).detail || "";
      accessToken.value = next;
    });
  }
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

  const isAuthenticated = computed(() => Boolean(accessToken.value));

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

  async function login(companyCode: string, username: string, password: string) {
    const res = await authApi.login({ company_code: companyCode, username, password });
    accessToken.value = res.access_token;
    user.value = res.user;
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

  async function fetchMe() {
    if (!accessToken.value) return;
    const me = await authApi.me();
    user.value = { ...(user.value || {}), ...me };
    localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(user.value));
  }

  function logout() {
    accessToken.value = "";
    user.value = null;
    tokenStorage.clear();
    localStorage.removeItem(USER_STORAGE_KEY);
  }

  return {
    accessToken,
    user,
    isAuthenticated,
    hasPerm,
    hasAnyPerm,
    login,
    changePassword,
    fetchMe,
    logout,
  };
});
