import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";
import { orgApi } from "@/api/org";
import { partnerApi } from "@/api/partner";
import type { Customer, Employee, Shop, Supplier, Warehouse } from "@/types/api";

export type ThemeMode = "light" | "dark" | "system";

const THEME_STORAGE_KEY = "xc_theme_mode";

function readStoredTheme(): ThemeMode {
  try {
    const raw = localStorage.getItem(THEME_STORAGE_KEY);
    if (raw === "light" || raw === "dark" || raw === "system") {
      return raw;
    }
  } catch {
    // Ignore storage read errors in restricted environments
  }
  return "system";
}

export const useAppStore = defineStore("app", () => {
  const sidebarCollapsed = ref(false);
  const shops = ref<Shop[]>([]);
  const warehouses = ref<Warehouse[]>([]);
  const employees = ref<Employee[]>([]);
  const customers = ref<Customer[]>([]);
  const suppliers = ref<Supplier[]>([]);

  const themeMode = ref<ThemeMode>(readStoredTheme());
  const colorSchemeMedia =
    typeof window !== "undefined" ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  const systemDark = ref<boolean>(colorSchemeMedia?.matches ?? false);

  colorSchemeMedia?.addEventListener("change", (event) => {
    systemDark.value = event.matches;
  });

  const isDark = computed(
    () => themeMode.value === "dark" || (themeMode.value === "system" && systemDark.value),
  );

  function applyTheme(dark: boolean) {
    if (typeof document === "undefined") return;
    document.documentElement.classList.toggle("dark", dark);
    document.documentElement.style.colorScheme = dark ? "dark" : "light";
  }

  watch(isDark, applyTheme, { immediate: true });

  function setThemeMode(mode: ThemeMode) {
    themeMode.value = mode;
    try {
      localStorage.setItem(THEME_STORAGE_KEY, mode);
    } catch {
      // Ignore storage write errors in restricted environments
    }
  }

  function toggleTheme() {
    setThemeMode(isDark.value ? "light" : "dark");
  }

  function toggleSidebar() {
    sidebarCollapsed.value = !sidebarCollapsed.value;
  }

  function shopName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null) return "-";
    return shops.value.find((s) => s.id === id)?.shop_name || `店铺 #${id}`;
  }

  function customerName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null) return "-";
    return customers.value.find((c) => c.id === id)?.customer_name || `客户 #${id}`;
  }

  function employeeName(id?: number | null, fallbackName?: string | null, emptyText = "未分配"): string {
    if (fallbackName) return fallbackName;
    if (id == null) return emptyText;
    return employees.value.find((e) => e.id === id)?.name || `员工 #${id}`;
  }

  function supplierName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null || id === 0) return "-";
    return suppliers.value.find((s) => s.id === id)?.supplier_name || `供应商 #${id}`;
  }

  function warehouseName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null || id === 0) return "未指定";
    return warehouses.value.find((w) => w.id === id)?.warehouse_name || `仓库 #${id}`;
  }

  async function loadBaseOptions() {
    const [shopList, whList, empList, customerRes, supplierRes] = await Promise.all([
      orgApi.listShops(),
      orgApi.listWarehouses(),
      orgApi.listEmployees(),
      partnerApi.listCustomers({ page: 1, page_size: 200 }).catch(() => ({ items: [] as Customer[] })),
      partnerApi.listSuppliers({ page: 1, page_size: 200 }).catch(() => ({ items: [] as Supplier[] })),
    ]);
    shops.value = shopList;
    warehouses.value = whList;
    employees.value = empList;
    customers.value = customerRes.items;
    suppliers.value = supplierRes.items;
  }

  return {
    sidebarCollapsed,
    shops,
    warehouses,
    employees,
    customers,
    suppliers,
    themeMode,
    isDark,
    setThemeMode,
    toggleTheme,
    toggleSidebar,
    shopName,
    customerName,
    employeeName,
    supplierName,
    warehouseName,
    loadBaseOptions,
  };
});
