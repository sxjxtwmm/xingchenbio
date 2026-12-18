import { createRouter, createWebHistory, type RouteRecordRaw } from "vue-router";
import { ElMessage } from "element-plus";
import { useAuthStore } from "@/stores/auth";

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
        meta: { title: "经营看板", icon: "DataAnalysis" },
      },
      {
        path: "orders",
        name: "Orders",
        component: () => import("@/views/order/OrderListView.vue"),
        meta: { title: "订单与打样", icon: "Tickets" },
      },
      {
        path: "samples",
        name: "Samples",
        component: () => import("@/views/order/SampleListView.vue"),
        meta: { title: "客户打样", icon: "DocumentChecked" },
      },
      {
        path: "fulfillment",
        name: "Fulfillment",
        component: () => import("@/views/fulfillment/FulfillmentView.vue"),
        meta: { title: "发退货管理", icon: "Van" },
      },
      {
        path: "inventory",
        name: "Inventory",
        component: () => import("@/views/inventory/InventoryView.vue"),
        meta: { title: "批次库存与效期", icon: "Box" },
      },
      {
        path: "purchases",
        name: "Purchases",
        component: () => import("@/views/purchase/PurchaseListView.vue"),
        meta: {
          title: "采购管理",
          icon: "ShoppingCart",
          perms: ["purchase:read", "purchase:write", "purchase:receive"],
        },
      },
      {
        path: "customers",
        name: "Customers",
        component: () => import("@/views/partner/CustomerListView.vue"),
        meta: { title: "客户管理", icon: "UserFilled" },
      },
      {
        path: "follow-ups",
        name: "CustomerFollowUps",
        component: () => import("@/views/partner/CustomerFollowUpView.vue"),
        meta: { title: "客户跟进", icon: "ChatDotRound" },
      },
      {
        path: "suppliers",
        name: "Suppliers",
        component: () => import("@/views/partner/SupplierListView.vue"),
        meta: {
          title: "供应商与报价",
          icon: "OfficeBuilding",
          perms: ["supplier:read", "supplier:write"],
        },
      },
      {
        path: "products",
        name: "Products",
        component: () => import("@/views/product/ProductListView.vue"),
        meta: { title: "原料商品库", icon: "Goods" },
      },
      {
        path: "finance",
        name: "Finance",
        component: () => import("@/views/finance/FinanceView.vue"),
        meta: {
          title: "财务收退与刷单",
          icon: "Wallet",
          perms: ["finance:read", "finance:write"],
        },
      },
      {
        path: "org",
        name: "Org",
        component: () => import("@/views/org/OrgManageView.vue"),
        meta: {
          title: "组织店铺与字典",
          icon: "Setting",
          perms: ["org:read", "org:write"],
        },
      },
      {
        path: "system/rbac",
        name: "Rbac",
        component: () => import("@/views/system/RbacManageView.vue"),
        meta: {
          title: "账号权限与审计",
          icon: "Lock",
          perms: ["auth:manage", "auth:audit"],
        },
      },
    ],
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

router.beforeEach((to) => {
  const auth = useAuthStore();
  if (!to.meta.public && !auth.isAuthenticated) {
    return { name: "Login", query: { redirect: to.fullPath } };
  }
  if (to.name === "Login" && auth.isAuthenticated) {
    return { name: "Dashboard" };
  }
  const requiredPerms = to.meta.perms as string[] | undefined;
  if (requiredPerms?.length && !auth.hasAnyPerm(requiredPerms)) {
    ElMessage.warning("当前账号暂无访问该模块的权限");
    return { name: "Dashboard" };
  }
  if (to.meta.title) {
    document.title = `${String(to.meta.title)} - 山西星尘生物科技有限公司`;
  }
  return true;
});

export default router;
