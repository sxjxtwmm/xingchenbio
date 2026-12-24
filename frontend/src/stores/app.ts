import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";
import { orgApi } from "@/api/org";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import { SUPPLIER_SOURCE_VIEW_PERMS } from "@/constants/permissions";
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

  let baseLoadPromise: Promise<void> | null = null;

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

  // --- O(1) lookup maps ---
  const entityMap = computed(() => new Map(entities.value.map((e) => [e.id, e])));
  const shopMap = computed(() => new Map(shops.value.map((s) => [s.id, s])));
  const warehouseMap = computed(() => new Map(warehouses.value.map((w) => [w.id, w])));
  const employeeMap = computed(() => new Map(employees.value.map((e) => [e.id, e])));
  const customerMap = computed(() => new Map(customers.value.map((c) => [c.id, c])));
  const supplierMap = computed(() => new Map(suppliers.value.map((s) => [s.id, s])));
  const skuMap = computed(() => new Map(skus.value.map((s) => [s.sku_id, s])));

  // --- Filtered active/writable option lists for write forms ---
  const activeEntities = computed(() => entities.value.filter((e) => e.status === 1));
  const activeShops = computed(() => shops.value.filter((s) => s.status === 1));
  const writableShops = computed(() => {
    const authStore = useAuthStore();
    const enabled = activeShops.value;
    if (authStore.isSuperAdmin || authStore.dataScope === "COMPANY") {
      return enabled;
    }
    const allowedIds = authStore.user?.shop_ids || [];
    if (authStore.dataScope === "SHOP" && allowedIds.length > 0) {
      const idSet = new Set(allowedIds);
      return enabled.filter((s) => idSet.has(s.id));
    }
    return enabled;
  });
  const activeWarehouses = computed(() => warehouses.value.filter((w) => w.is_enable === 1));
  const activeEmployees = computed(() => employees.value.filter((e) => e.status === 1));
  const activeSuppliers = computed(() => suppliers.value.filter((s) => s.status === 1));

  function entityName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null) return "-";
    return entityMap.value.get(id)?.entity_name || `主体 #${id}`;
  }

  function shopName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null) return "-";
    return shopMap.value.get(id)?.shop_name || `店铺 #${id}`;
  }

  function customerName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null) return "-";
    return customerMap.value.get(id)?.customer_name || `客户 #${id}`;
  }

  function employeeName(id?: number | null, fallbackName?: string | null, emptyText = "未分配"): string {
    if (fallbackName) return fallbackName;
    if (id == null) return emptyText;
    return employeeMap.value.get(id)?.name || `员工 #${id}`;
  }

  function supplierName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null || id === 0) return "-";
    return supplierMap.value.get(id)?.supplier_name || `供应商 #${id}`;
  }

  function warehouseName(id?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (id == null || id === 0) return "未指定";
    return warehouseMap.value.get(id)?.warehouse_name || `仓库 #${id}`;
  }

  function skuLabel(skuId?: number | null, fallbackName?: string | null): string {
    if (fallbackName) return fallbackName;
    if (skuId == null) return "-";
    const found = skuMap.value.get(skuId);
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
    baseLoadPromise = null;
  }

  // --- Granular resource refreshers (avoid 7-call reload storms after single-resource edits) ---
  async function refreshEntities() {
    entities.value = await orgApi.listEntities(undefined, { silent: true }).catch(() => entities.value);
  }
  async function refreshShops() {
    shops.value = await orgApi.listShops(undefined, { silent: true }).catch(() => shops.value);
  }
  async function refreshWarehouses() {
    warehouses.value = await orgApi.listWarehouses({ silent: true }).catch(() => warehouses.value);
  }
  async function refreshEmployees() {
    employees.value = await orgApi.listEmployees(undefined, { silent: true }).catch(() => employees.value);
  }
  async function refreshCustomers() {
    const res = await partnerApi
      .listCustomers({ page: 1, page_size: 100 }, { silent: true })
      .catch(() => null);
    if (res) customers.value = res.items;
  }
  async function refreshSuppliers() {
    const authStore = useAuthStore();
    if (!authStore.hasAnyPerm(SUPPLIER_SOURCE_VIEW_PERMS)) {
      suppliers.value = [];
      return;
    }
    const res = await partnerApi
      .listSuppliers({ page: 1, page_size: 100 }, { silent: true })
      .catch(() => null);
    if (res) suppliers.value = res.items;
  }
  async function refreshSkus() {
    skus.value = await productApi
      .listSkuCostCatalog({ limit: 500 }, { silent: true })
      .catch(() => skus.value);
  }

  async function loadBaseOptions(force = false): Promise<void> {
    if (baseLoadPromise && !force) {
      return baseLoadPromise;
    }
    const run = (async () => {
      const authStore = useAuthStore();
      await authStore.ensureHydrated();
      const canLoadSuppliers = authStore.hasAnyPerm(SUPPLIER_SOURCE_VIEW_PERMS);
      const [entityList, shopList, whList, empList, customerRes, supplierRes, skuList] =
        await Promise.all([
          orgApi.listEntities(undefined, { silent: true }).catch(() => [] as LegalEntity[]),
          orgApi.listShops(undefined, { silent: true }).catch(() => [] as Shop[]),
          orgApi.listWarehouses({ silent: true }).catch(() => [] as Warehouse[]),
          orgApi.listEmployees(undefined, { silent: true }).catch(() => [] as Employee[]),
          partnerApi
            .listCustomers({ page: 1, page_size: 100 }, { silent: true })
            .catch(() => ({ items: [] as Customer[] })),
          canLoadSuppliers
            ? partnerApi
                .listSuppliers({ page: 1, page_size: 100 }, { silent: true })
                .catch(() => ({ items: [] as Supplier[] }))
            : Promise.resolve({ items: [] as Supplier[] }),
          productApi
            .listSkuCostCatalog({ limit: 500 }, { silent: true })
            .catch(() => [] as SkuCostItem[]),
        ]);
      entities.value = entityList;
      shops.value = shopList;
      warehouses.value = whList;
      employees.value = empList;
      customers.value = customerRes.items;
      suppliers.value = supplierRes.items;
      skus.value = skuList;
    })();
    baseLoadPromise = run.finally(() => {
      if (baseLoadPromise === run) {
        baseLoadPromise = null;
      }
    });
    return baseLoadPromise;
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
    entityMap,
    shopMap,
    warehouseMap,
    employeeMap,
    customerMap,
    supplierMap,
    skuMap,
    activeEntities,
    activeShops,
    writableShops,
    activeWarehouses,
    activeEmployees,
    activeSuppliers,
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
    refreshEntities,
    refreshShops,
    refreshWarehouses,
    refreshEmployees,
    refreshCustomers,
    refreshSuppliers,
    refreshSkus,
    loadBaseOptions,
  };
});
