<template>
  <div
    class="admin-shell"
    :class="{ 'is-collapsed': appStore.sidebarCollapsed, 'is-menu-open': mobileNavOpen }"
    @keydown.esc="closeMobileNav"
  >
    <div v-if="mobileNavOpen" class="mobile-backdrop" aria-hidden="true" @click="closeMobileNav" />

    <aside id="main-navigation" class="admin-aside" ref="sidebar">
      <RouterLink class="brand" to="/dashboard" aria-label="山西星尘生物科技有限公司 首页" @click="closeMobileNav">
        <span class="brand-mark" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" width="20" height="20">
            <path
              d="M12 2.5L20 7.1V16.9L12 21.5L4 16.9V7.1L12 2.5Z"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linejoin="round"
            />
            <path
              d="M12 7.5V16.5M12 12C12 9.8 13.8 8.4 16 8.4M12 14C12 12 10.2 10.8 8 10.8"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
            />
          </svg>
        </span>
        <span class="brand-copy">
          <span class="brand-name" title="山西星尘生物科技有限公司">山西星尘生物科技有限公司</span>
        </span>
      </RouterLink>
      <button class="nav-toggle mobile-close" type="button" aria-label="关闭导航" @click="closeMobileNav">
        <el-icon :size="17" aria-hidden="true"><Close /></el-icon>
      </button>

      <nav class="admin-menu" aria-label="工作台导航">
        <div v-for="group in menuGroups" :key="group.title" class="nav-group">
          <p class="nav-group-label">{{ group.title }}</p>
          <RouterLink
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            :title="item.title"
            :aria-label="item.title"
            class="nav-link"
            @click="closeMobileNav"
          >
            <el-icon :size="17" aria-hidden="true"><component :is="item.icon" /></el-icon>
            <span class="nav-link-label">{{ item.title }}</span>
          </RouterLink>
        </div>
      </nav>
    </aside>

    <div class="admin-main" :inert="mobileNavOpen">
      <header class="admin-header">
        <div class="header-location">
          <button
            class="nav-toggle desktop-toggle"
            type="button"
            :aria-label="appStore.sidebarCollapsed ? '展开导航' : '收起导航'"
            :aria-expanded="!appStore.sidebarCollapsed"
            aria-controls="main-navigation"
            @click="appStore.toggleSidebar"
          >
            <el-icon :size="18" aria-hidden="true">
              <Expand v-if="appStore.sidebarCollapsed" />
              <Fold v-else />
            </el-icon>
          </button>
          <button
            ref="mobileToggle"
            class="nav-toggle mobile-toggle"
            type="button"
            :aria-label="mobileNavOpen ? '关闭导航' : '打开导航'"
            :aria-expanded="mobileNavOpen"
            aria-controls="main-navigation"
            @click="toggleMobileNav"
          >
            <el-icon :size="19" aria-hidden="true"><Menu /></el-icon>
          </button>
          <span class="breadcrumb-root">{{ currentGroup || "工作台" }}</span>
          <el-icon class="breadcrumb-divider" aria-hidden="true"><ArrowRight /></el-icon>
          <span class="breadcrumb-page">{{ pageTitle }}</span>
        </div>

        <div class="header-account">
          <div v-if="authStore.user" class="tenant" :title="tenantName">
            <el-icon :size="16" aria-hidden="true"><OfficeBuilding /></el-icon>
            <span>{{ tenantName }}</span>
          </div>
          <ThemeToggle />
          <el-dropdown trigger="click" @command="onUserCommand">
            <button class="user-trigger" type="button" :aria-label="`${username}，账户菜单`">
              <span class="user-avatar" aria-hidden="true">{{ username.slice(0, 1).toUpperCase() }}</span>
              <span class="user-copy">
                <span class="user-name">{{ username }}</span>
                <span class="user-scope">{{ scopeLabel(authStore.user?.data_scope) }}</span>
              </span>
              <el-icon aria-hidden="true"><ArrowDown /></el-icon>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="refresh">刷新基础数据</el-dropdown-item>
                <el-dropdown-item command="password">修改登录密码</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main ref="content" class="admin-content" tabindex="0">
        <div class="content-frame">
          <h1 v-if="route.name !== 'Dashboard'" class="page-heading">{{ pageTitle }}</h1>
          <RouterView />
        </div>
      </main>
    </div>

    <el-dialog v-model="pwdDialog" title="修改当前账号密码" width="420px">
      <el-form :model="pwdForm" label-width="85px">
        <el-form-item label="原密码" required>
          <el-input v-model="pwdForm.old_password" type="password" show-password placeholder="请输入当前密码" />
        </el-form-item>
        <el-form-item label="新密码" required>
          <el-input v-model="pwdForm.new_password" type="password" show-password placeholder="至少8位，须包含字母和数字" />
        </el-form-item>
        <el-form-item label="确认密码" required>
          <el-input v-model="pwdForm.confirm_password" type="password" show-password placeholder="请再次输入新密码" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="pwdDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingPwd" @click="submitChangePassword">确认修改</el-button>
      </template>
    </el-dialog>

    <GlobalWatermark />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { useAuthStore } from "@/stores/auth";
import { useAppStore } from "@/stores/app";
import { confirmAction } from "@/utils/confirm";
import ThemeToggle from "@/components/ThemeToggle.vue";
import GlobalWatermark from "@/components/GlobalWatermark.vue";

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();
const appStore = useAppStore();
const mobileNavOpen = ref(false);
const sidebar = ref<HTMLElement>();
const mobileToggle = ref<HTMLButtonElement>();
const content = ref<HTMLElement>();
const mobileViewport = window.matchMedia("(max-width: 760px)");

interface NavMenuItem {
  path: string;
  title: string;
  icon: string;
  perms?: string[];
}

const allMenuGroups: Array<{ title: string; items: NavMenuItem[] }> = [
  {
    title: "工作台",
    items: [{ path: "/dashboard", title: "经营看板", icon: "DataAnalysis" }],
  },
  {
    title: "交易与履约",
    items: [
      { path: "/orders", title: "订单与打样", icon: "Tickets" },
      { path: "/samples", title: "客户打样", icon: "DocumentChecked" },
      { path: "/fulfillment", title: "发退货管理", icon: "Van" },
      { path: "/inventory", title: "批次库存与效期", icon: "Box" },
      {
        path: "/purchases",
        title: "采购管理",
        icon: "ShoppingCart",
        perms: ["purchase:read", "purchase:write", "purchase:receive"],
      },
    ],
  },
  {
    title: "基础资料",
    items: [
      { path: "/customers", title: "客户管理", icon: "UserFilled" },
      { path: "/follow-ups", title: "客户跟进", icon: "ChatDotRound" },
      {
        path: "/suppliers",
        title: "供应商与报价",
        icon: "OfficeBuilding",
        perms: ["supplier:read", "supplier:write"],
      },
      { path: "/products", title: "原料商品库", icon: "Goods" },
    ],
  },
  {
    title: "财务与系统",
    items: [
      {
        path: "/finance",
        title: "财务收退与刷单",
        icon: "Wallet",
        perms: ["finance:read", "finance:write"],
      },
      {
        path: "/org",
        title: "组织店铺与字典",
        icon: "Setting",
        perms: ["org:read", "org:write"],
      },
      {
        path: "/system/rbac",
        title: "账号权限与审计",
        icon: "Lock",
        perms: ["auth:manage", "auth:audit"],
      },
    ],
  },
];

const menuGroups = computed(() =>
  allMenuGroups
    .map((group) => ({
      title: group.title,
      items: group.items.filter((item) => !item.perms || authStore.hasAnyPerm(item.perms)),
    }))
    .filter((group) => group.items.length > 0),
);

const currentGroup = computed(
  () => menuGroups.value.find((group) => group.items.some((item) => item.path === route.path))?.title,
);
const pageTitle = computed(() => route.meta.title || "控制台");
const username = computed(() => authStore.user?.username || "用户");
const tenantName = computed(() => {
  const user = authStore.user;
  return user?.company_name || (user ? `租户 #${user.company_id}` : "");
});

watch(
  () => route.path,
  () => content.value?.scrollTo(0, 0),
  { flush: "post" },
);

async function toggleMobileNav() {
  if (mobileNavOpen.value) {
    closeMobileNav();
    return;
  }

  mobileNavOpen.value = true;
  await nextTick();
  (sidebar.value?.querySelector<HTMLElement>('[aria-current="page"]')
    || sidebar.value?.querySelector<HTMLElement>("a"))?.focus();
}

function closeMobileNav() {
  if (!mobileNavOpen.value) return;
  mobileNavOpen.value = false;
  if (mobileViewport.matches) {
    nextTick(() => mobileToggle.value?.focus());
  }
}

function scopeLabel(scope?: string): string {
  if (scope === "COMPANY") return "全公司";
  if (scope === "SHOP") return "本店铺";
  return "仅本人";
}

const pwdDialog = ref(false);
const savingPwd = ref(false);
const pwdForm = reactive({
  old_password: "",
  new_password: "",
  confirm_password: "",
});

async function submitChangePassword() {
  if (!pwdForm.old_password) {
    ElMessage.warning("请输入原密码");
    return;
  }
  if (pwdForm.new_password.length < 8 || !/[A-Za-z]/.test(pwdForm.new_password) || !/\d/.test(pwdForm.new_password)) {
    ElMessage.warning("新密码至少 8 位，且必须同时包含字母和数字");
    return;
  }
  if (pwdForm.new_password !== pwdForm.confirm_password) {
    ElMessage.warning("两次输入的新密码不一致");
    return;
  }
  savingPwd.value = true;
  try {
    await authStore.changePassword(pwdForm.old_password, pwdForm.new_password);
    pwdDialog.value = false;
    ElMessage.success("密码已修改，其他设备登录已自动失效");
  } finally {
    savingPwd.value = false;
  }
}

async function onUserCommand(cmd: string) {
  if (cmd === "logout") {
    if (!(await confirmAction("确认退出当前账号登录？", "退出登录"))) return;
    authStore.logout();
    appStore.reset();
    router.replace("/login");
  } else if (cmd === "password") {
    Object.assign(pwdForm, { old_password: "", new_password: "", confirm_password: "" });
    pwdDialog.value = true;
  } else if (cmd === "refresh") {
    await Promise.all([authStore.fetchMe().catch(() => {}), appStore.loadBaseOptions()]);
    ElMessage.success("权限状态与基础字典缓存已刷新");
  }
}

onMounted(() => {
  mobileViewport.addEventListener("change", closeMobileNav);
  authStore.fetchMe().catch(() => {});
  appStore.loadBaseOptions().catch(() => {});
});

onUnmounted(() => {
  mobileViewport.removeEventListener("change", closeMobileNav);
});
</script>

<style scoped>
.admin-shell {
  --sidebar-width: 272px;
  --header-height: 65px;
  display: grid;
  grid-template-columns: var(--sidebar-width) minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  height: 100vh;
  height: 100dvh;
}

.admin-aside {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-right: 1px solid var(--xc-border);
  background: var(--xc-aside-bg);
  color: var(--xc-text);
}

.brand {
  display: flex;
  flex: none;
  align-items: center;
  gap: 11px;
  min-height: 82px;
  margin: 0 16px;
  padding-inline: 7px;
  border-bottom: 1px solid var(--xc-border);
  color: var(--xc-text);
  text-decoration: none;
}

.brand-copy,
.user-copy {
  display: grid;
  min-width: 0;
  gap: 3px;
}

.brand-name {
  font-size: 13.5px;
  font-weight: 700;
  line-height: 1.3;
}

.brand-caption {
  color: var(--xc-text-muted);
  font-size: 11px;
  letter-spacing: 0.07em;
}

.admin-menu {
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--xc-scrollbar) transparent;
  padding: 18px 13px 24px;
}

.nav-group + .nav-group {
  margin-top: 18px;
}

.nav-group-label {
  margin: 0 0 7px;
  padding-inline: 11px;
  color: var(--xc-text-muted);
  font-size: 11px;
  font-weight: 650;
  letter-spacing: 0.07em;
}

.nav-link {
  display: flex;
  align-items: center;
  gap: 11px;
  min-height: 40px;
  margin-bottom: 3px;
  padding: 7px 11px;
  border: 1px solid transparent;
  border-radius: 10px;
  color: var(--xc-nav-text);
  font-size: 13px;
  text-decoration: none;
  white-space: nowrap;
}

.nav-link .el-icon {
  flex: none;
  color: var(--xc-nav-icon);
}

.nav-link:hover {
  background: var(--xc-nav-hover-bg);
  color: var(--xc-text);
}

.nav-link.router-link-exact-active {
  border-color: var(--xc-nav-active-border);
  background: var(--xc-nav-active-bg);
  color: var(--xc-nav-active-text);
  font-weight: 700;
}

.nav-link.router-link-exact-active .el-icon {
  color: var(--xc-primary);
}

.nav-link:focus-visible,
.brand:focus-visible {
  outline: 2px solid var(--xc-primary);
  outline-offset: -2px;
}

.admin-main {
  display: grid;
  grid-template-rows: var(--header-height) minmax(0, 1fr);
  min-width: 0;
  background: var(--xc-main-bg);
}

.admin-header,
.header-location,
.header-account {
  display: flex;
  align-items: center;
  min-width: 0;
}

.admin-header {
  justify-content: space-between;
  gap: 16px;
  padding: 0 clamp(16px, 2.45vw, 36px);
  border-bottom: 1px solid var(--xc-border);
  background: var(--xc-header-bg);
  backdrop-filter: blur(18px) saturate(1.35);
}

.header-location {
  gap: 11px;
  font-size: 13px;
}

.header-account {
  flex: 0 1 auto;
  gap: 15px;
}

.nav-toggle,
.user-trigger {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  border: 1px solid transparent;
  border-radius: 10px;
  background: none;
  color: var(--xc-text);
  font: inherit;
  cursor: pointer;
}

.nav-toggle {
  width: 36px;
  height: 36px;
  border-color: var(--xc-border);
  background: var(--xc-control-bg);
}

.nav-toggle:hover,
.user-trigger:hover {
  background: var(--xc-surface-muted);
}

.nav-toggle:focus-visible,
.user-trigger:focus-visible {
  outline: 2px solid var(--xc-primary);
  outline-offset: 2px;
}

.breadcrumb-root,
.breadcrumb-divider {
  flex: none;
  color: var(--xc-text-muted);
}

.breadcrumb-page,
.tenant span,
.user-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.breadcrumb-page,
.user-name {
  font-weight: 650;
}

.tenant {
  display: inline-flex;
  align-items: center;
  min-width: 0;
  gap: 7px;
  max-width: 220px;
  padding: 6px 9px;
  border: 1px solid var(--xc-border);
  border-radius: 999px;
  background: var(--xc-pill-bg);
  color: var(--xc-text-muted);
  font-size: 12px;
}

.tenant .el-icon {
  flex: none;
}

.user-trigger {
  gap: 9px;
  padding: 4px 6px 4px 4px;
  text-align: left;
}

.user-avatar {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: var(--xc-primary-soft);
  color: var(--xc-primary);
  font-size: 15px;
  font-weight: 750;
}

.user-copy {
  max-width: 110px;
}

.user-name {
  font-size: 13px;
}

.user-scope {
  color: var(--xc-text-muted);
  font-size: 11px;
}

.admin-content {
  min-width: 0;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--xc-scrollbar) transparent;
  scrollbar-gutter: stable;
  padding: clamp(19px, 2.5vw, 38px) clamp(14px, 2.45vw, 36px) 38px;
}

.admin-content:focus-visible {
  outline: 2px solid var(--xc-primary);
  outline-offset: -2px;
}

.content-frame {
  width: 100%;
  max-width: 1620px;
  margin-inline: auto;
}

.mobile-toggle,
.mobile-close,
.mobile-backdrop {
  display: none;
}

@media (min-width: 761px) {
  .is-collapsed {
    --sidebar-width: 70px;
  }

  .is-collapsed :is(.brand-copy, .nav-link-label, .nav-group-label) {
    display: none;
  }

  .is-collapsed .brand,
  .is-collapsed .nav-link {
    justify-content: center;
    padding-inline: 0;
  }

  .is-collapsed .brand {
    margin-inline: 9px;
  }

  .is-collapsed .admin-menu {
    padding-inline: 10px;
  }

  .is-collapsed .nav-group + .nav-group {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid var(--xc-border);
  }
}

@media (max-width: 760px) {
  .admin-shell {
    --header-height: 57px;
    grid-template-columns: minmax(0, 1fr);
  }

  .admin-aside {
    position: fixed;
    z-index: 1001;
    inset: 0 auto 0 0;
    width: min(var(--sidebar-width), 85vw);
    visibility: hidden;
    box-shadow: 12px 0 36px rgb(33 44 68 / 15%);
  }

  .is-menu-open .admin-aside {
    visibility: visible;
  }

  .mobile-backdrop {
    position: fixed;
    z-index: 1000;
    inset: 0;
    display: block;
    background: var(--xc-backdrop);
  }

  .mobile-toggle {
    display: inline-flex;
  }

  .mobile-close {
    position: absolute;
    top: 24px;
    right: 16px;
    display: inline-flex;
  }

  .brand {
    margin-right: 60px;
  }

  .desktop-toggle,
  .breadcrumb-root,
  .breadcrumb-divider {
    display: none;
  }

  .header-account {
    gap: 6px;
  }

  .tenant {
    max-width: min(28vw, 160px);
  }
}

@media (max-width: 480px) {
  .admin-header {
    gap: 8px;
  }

  .header-location {
    gap: 8px;
  }

  .tenant .el-icon,
  .user-copy {
    display: none;
  }
}
</style>
