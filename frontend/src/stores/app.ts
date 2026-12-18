import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";
import { orgApi } from "@/api/org";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import { useAuthStore } from "@/stores/auth";
import type {
  Customer,
  Employee,
  LegalEntity,
  Shop,
  SkuCostItem,
  Supplier,
  Warehouse,
} from "@/types/api";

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
  const entities = ref<LegalEntity[]>([]);
  const shops = ref<Shop[]>([]);
  const warehouses = ref<Warehouse[]>([]);
  const employees = ref<Employee[]>([]);
  const customers = ref<Customer[]>([]);
  const suppliers = ref<Supplier[]>([]);
  const skus = ref<SkuCostItem[]>([]);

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

  function entityName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null) return "-";
    return entities.value.find((e) => e.id === id)?.entity_name || `主体 #${id}`;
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

  function skuLabel(skuId?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (skuId == null) return "-";
    const found = skus.value.find((s) => s.sku_id === skuId);
    if (!found) return `SKU #${skuId}`;
    const spec = found.package_size ? ` (${found.package_size})` : "";
    return `${found.sku_code} · ${found.product_name}${spec}`;
  }

  function reset() {
    entities.value = [];
    shops.value = [];
    warehouses.value = [];
    employees.value = [];
    customers.value = [];
    suppliers.value = [];
    skus.value = [];
  }

  async function loadBaseOptions() {
    const authStore = useAuthStore();
    const canLoadSuppliers = authStore.hasAnyPerm([
      "supplier:read",
      "supplier:write",
      "purchase:read",
      "purchase:write",
      "inventory:write",
      "fulfillment:ship",
    ]);
    const [entityList, shopList, whList, empList, customerRes, supplierRes, skuList] =
      await Promise.all([
        orgApi.listEntities().catch(() => [] as LegalEntity[]),
        orgApi.listShops().catch(() => [] as Shop[]),
        orgApi.listWarehouses().catch(() => [] as Warehouse[]),
        orgApi.listEmployees().catch(() => [] as Employee[]),
        partnerApi.listCustomers({ page: 1, page_size: 100 }).catch(() => ({ items: [] as Customer[] })),
        canLoadSuppliers
          ? partnerApi.listSuppliers({ page: 1, page_size: 100 }).catch(() => ({ items: [] as Supplier[] }))
          : Promise.resolve({ items: [] as Supplier[] }),
        productApi.listSkuCostCatalog().catch(() => [] as SkuCostItem[]),
      ]);
    entities.value = entityList;
    shops.value = shopList;
    warehouses.value = whList;
    employees.value = empList;
    customers.value = customerRes.items;
    suppliers.value = supplierRes.items;
    skus.value = skuList;
  }

  return {
    sidebarCollapsed,
    entities,
    shops,
    warehouses,
    employees,
    customers,
    suppliers,
    skus,
    themeMode,
    isDark,
    setThemeMode,
    toggleTheme,
    toggleSidebar,
    entityName,
    shopName,
    customerName,
    employeeName,
    supplierName,
    warehouseName,
    skuLabel,
    reset,
    loadBaseOptions,
  };
});
