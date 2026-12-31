import { createRouter, createWebHistory, type RouteRecordRaw } from "vue-router";
import { ElMessage } from "element-plus";
import {
  CONTRACT_MODULE_PERMS,
  FINANCE_VIEW_PERMS,
  ORG_VIEW_PERMS,
  PURCHASE_MODULE_PERMS,
  PURCHASE_RETURN_VIEW_PERMS,
  REPORT_VIEW_PERMS,
  SUPPLIER_CLAIM_VIEW_PERMS,
  SUPPLIER_VIEW_PERMS,
} from "@/constants/permissions";
import { useAuthStore } from "@/stores/auth";

export const NAV_GROUP_ORDER = ["工作台", "交易与履约", "基础资料", "财务与系统"] as const;

const routes: RouteRecordRaw[] = [
  {
    path: "/login",
    name: "Login",
    component: () => import("@/views/auth/LoginView.vue"),
    meta: { title: "登录", public: true },
  },
  {
    path: "/",
    component: () => import("@/layouts/AdminLayout.vue"),
    redirect: "/dashboard",
    children: [
      {
        path: "dashboard",
        name: "Dashboard",
        component: () => import("@/views/dashboard/DashboardView.vue"),
        meta: { title: "经营看板", icon: "DataAnalysis", navGroup: "工作台" },
      },
      {
        path: "orders",
        name: "Orders",
        component: () => import("@/views/order/OrderListView.vue"),
        meta: { title: "销售订单", icon: "Tickets", navGroup: "交易与履约" },
      },
      {
        path: "contracts",
        name: "Contracts",
        component: () => import("@/views/contract/ContractListView.vue"),
        meta: {
          title: "合同管理",
          icon: "Document",
          navGroup: "交易与履约",
          perms: CONTRACT_MODULE_PERMS,
        },
      },
      {
        path: "contracts/editor/:id?",
        name: "ContractEditor",
        component: () => import("@/views/contract/ContractEditorView.vue"),
        meta: {
          title: "合同在线制作",
          navGroup: "交易与履约",
          hideInMenu: true,
          hidePageHeading: true,
          perms: ["contract:write", "contract:purchase_write"],
        },
      },
      {
        path: "samples",
        name: "Samples",
        component: () => import("@/views/order/SampleListView.vue"),
        meta: { title: "客户打样", icon: "DocumentChecked", navGroup: "交易与履约" },
      },
      {
        path: "fulfillment",
        name: "Fulfillment",
        component: () => import("@/views/fulfillment/FulfillmentView.vue"),
        meta: { title: "发退货管理", icon: "Van", navGroup: "交易与履约" },
      },
      {
        path: "inventory",
        name: "Inventory",
        component: () => import("@/views/inventory/InventoryView.vue"),
        meta: { title: "批次库存与效期", icon: "Box", navGroup: "交易与履约" },
      },
      {
        path: "purchases",
        name: "Purchases",
        component: () => import("@/views/purchase/PurchaseListView.vue"),
        meta: {
          title: "采购管理",
          icon: "ShoppingCart",
          navGroup: "交易与履约",
          perms: PURCHASE_MODULE_PERMS,
        },
      },
      {
        path: "purchase-returns",
        name: "PurchaseReturns",
        component: () => import("@/views/purchase/PurchaseReturnView.vue"),
        meta: {
          title: "采购退供应商",
          icon: "RefreshLeft",
          navGroup: "交易与履约",
          perms: PURCHASE_RETURN_VIEW_PERMS,
        },
      },
      {
        path: "supplier-claims",
        name: "SupplierClaims",
        component: () => import("@/views/purchase/SupplierClaimView.vue"),
        meta: {
          title: "供应商索赔",
          icon: "Coin",
          navGroup: "交易与履约",
          perms: SUPPLIER_CLAIM_VIEW_PERMS,
        },
      },
      {
        path: "customers",
        name: "Customers",
        component: () => import("@/views/partner/CustomerListView.vue"),
        meta: { title: "客户管理", icon: "UserFilled", navGroup: "基础资料" },
      },
      {
        path: "follow-ups",
        name: "CustomerFollowUps",
        component: () => import("@/views/partner/CustomerFollowUpView.vue"),
        meta: { title: "客户跟进", icon: "ChatDotRound", navGroup: "基础资料" },
      },
      {
        path: "suppliers",
        name: "Suppliers",
        component: () => import("@/views/partner/SupplierListView.vue"),
        meta: {
          title: "供应商与报价",
          icon: "OfficeBuilding",
          navGroup: "基础资料",
          perms: SUPPLIER_VIEW_PERMS,
        },
      },
      {
        path: "products",
        name: "Products",
        component: () => import("@/views/product/ProductListView.vue"),
        meta: { title: "原料商品库", icon: "Goods", navGroup: "基础资料" },
      },
      {
        path: "finance",
        name: "Finance",
        component: () => import("@/views/finance/FinanceView.vue"),
        meta: {
          title: "财务收退与刷单",
          icon: "Wallet",
          navGroup: "财务与系统",
          perms: FINANCE_VIEW_PERMS,
        },
      },
      {
        path: "reports/gifts",
        name: "GiftSummary",
        component: () => import("@/views/report/GiftSummaryView.vue"),
        meta: {
          title: "赠品成本汇总",
          icon: "Present",
          navGroup: "财务与系统",
          perms: REPORT_VIEW_PERMS,
        },
      },
      {
        path: "org",
        name: "Org",
        component: () => import("@/views/org/OrgManageView.vue"),
        meta: {
          title: "组织店铺与字典",
          icon: "Setting",
          navGroup: "财务与系统",
          perms: ORG_VIEW_PERMS,
        },
      },
      {
        path: "system/rbac",
        name: "Rbac",
        component: () => import("@/views/system/RbacManageView.vue"),
        meta: {
          title: "账号权限与审计",
          icon: "Lock",
          navGroup: "财务与系统",
          superAdminOrPerm: "auth:audit",
        },
      },
    ],
  },
  {
    path: "/contracts/:id/print",
    name: "ContractPrint",
    component: () => import("@/views/contract/ContractPrintView.vue"),
    meta: {
      title: "合同打印预览",
      hideWatermark: true,
      perms: CONTRACT_MODULE_PERMS,
    },
  },
  {
    path: "/:pathMatch(.*)*",
    redirect: "/dashboard",
  },
];

const router = createRouter({
  history: createWebHistory(),
  routes,
});

router.beforeEach(async (to) => {
  const auth = useAuthStore();
  if (!to.meta.public && !auth.isAuthenticated) {
    return { name: "Login", query: { redirect: to.fullPath } };
  }
  if (to.name === "Login" && auth.isAuthenticated) {
    return { name: "Dashboard" };
  }
  if (!to.meta.public && auth.isAuthenticated && !auth.hydrated) {
    await auth.ensureHydrated();
    if (!auth.isAuthenticated) {
      return { name: "Login", query: { redirect: to.fullPath } };
    }
  }
  const requiredPerms = to.meta.perms as string[] | undefined;
  if (requiredPerms?.length && !auth.hasAnyPerm(requiredPerms)) {
    ElMessage.warning("当前账号暂无访问该模块的权限");
    return { name: "Dashboard" };
  }
  const superAdminOrPerm = to.meta.superAdminOrPerm as string | undefined;
  if (superAdminOrPerm && !auth.user?.is_super_admin && !auth.hasPerm(superAdminOrPerm)) {
    ElMessage.warning("当前账号暂无访问该模块的权限");
    return { name: "Dashboard" };
  }
  if (to.meta.title) {
    document.title = `${String(to.meta.title)} - 山西星尘生物科技有限公司`;
  }
  return true;
});

export default router;
