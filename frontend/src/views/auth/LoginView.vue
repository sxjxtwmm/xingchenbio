<template>
  <main class="login-page">
    <div class="login-theme-bar">
      <ThemeToggle />
    </div>
    <div class="login-content">
      <div class="login-panel">
        <div class="login-brand">
          <span class="brand-mark" aria-hidden="true">✦</span>
          <h1>星辰生物 ERP</h1>
        </div>

        <el-tabs v-model="activeTab" class="login-tabs" stretch>
          <el-tab-pane label="账号登录" name="login">
            <el-form :model="loginForm" label-position="top" size="large" @submit.prevent="handleLogin">
              <el-form-item label="公司编码" required>
                <el-input v-model="loginForm.company_code" prefix-icon="OfficeBuilding" placeholder="如 XC001" />
              </el-form-item>
              <el-form-item label="用户名" required>
                <el-input v-model="loginForm.username" prefix-icon="User" autocomplete="username" placeholder="请输入用户名" />
              </el-form-item>
              <el-form-item label="密码" required>
                <el-input
                  v-model="loginForm.password"
                  prefix-icon="Lock"
                  type="password"
                  autocomplete="current-password"
                  show-password
                  placeholder="请输入密码"
                />
              </el-form-item>
              <el-button
                type="primary"
                native-type="submit"
                :loading="loading"
                class="login-submit"
              >
                登录系统
              </el-button>
            </el-form>
          </el-tab-pane>

          <el-tab-pane label="初始化新租户" name="bootstrap">
            <el-form :model="bootForm" label-position="top" size="large" @submit.prevent="handleBootstrap">
              <el-form-item label="公司编码" required>
                <el-input v-model="bootForm.company_code" placeholder="如 XC001" />
              </el-form-item>
              <el-form-item label="公司全称" required>
                <el-input v-model="bootForm.company_name" placeholder="星辰生物科技有限公司" />
              </el-form-item>
              <el-form-item label="管理员账号" required>
                <el-input v-model="bootForm.username" autocomplete="username" placeholder="admin" />
              </el-form-item>
              <el-form-item label="管理员密码（至少6位）" required>
                <el-input v-model="bootForm.password" type="password" autocomplete="new-password" show-password />
              </el-form-item>
              <el-form-item label="管理员姓名">
                <el-input v-model="bootForm.employee_name" placeholder="系统管理员" />
              </el-form-item>
              <el-button
                type="primary"
                native-type="submit"
                :loading="loading"
                class="login-submit"
              >
                初始化租户并自动登录
              </el-button>
            </el-form>
          </el-tab-pane>
        </el-tabs>
      </div>
    </div>

    <div class="login-hero" aria-hidden="true">
      <img class="hero-image" :src="laboratoryImage" alt="" fetchpriority="high" />
      <div class="hero-copy">
        <p class="hero-title">原料贸易工作台</p>
        <p class="hero-description">在一个工作台管理销售、采购、批次库存与履约。</p>
      </div>
    </div>
  </main>
</template>

<script setup lang="ts">
import { reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { authApi } from "@/api/auth";
import { useAuthStore } from "@/stores/auth";
import ThemeToggle from "@/components/ThemeToggle.vue";
import laboratoryImage from "@/assets/login-laboratory.jpg";

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();

const activeTab = ref("login");
const loading = ref(false);

const loginForm = reactive({
  company_code: "XC001",
  username: "admin",
  password: "",
});

const bootForm = reactive({
  company_code: "XC001",
  company_name: "星辰生物科技有限公司",
  username: "admin",
  password: "",
  employee_name: "系统管理员",
});

async function handleLogin() {
  if (!loginForm.company_code || !loginForm.username || !loginForm.password) {
    ElMessage.warning("请完整填写公司编码、用户名和密码");
    return;
  }
  loading.value = true;
  try {
    await authStore.login(loginForm.company_code, loginForm.username, loginForm.password);
    ElMessage.success("登录成功");
    const redirect = (route.query.redirect as string) || "/dashboard";
    router.replace(redirect);
  } finally {
    loading.value = false;
  }
}

async function handleBootstrap() {
  if (!bootForm.company_code || !bootForm.company_name || !bootForm.username || !bootForm.password) {
    ElMessage.warning("请填写完整初始化信息");
    return;
  }
  loading.value = true;
  try {
    await authApi.bootstrap(bootForm);
    await authStore.login(bootForm.company_code, bootForm.username, bootForm.password);
    ElMessage.success("租户初始化完成，已自动登录");
    router.replace("/dashboard");
  } finally {
    loading.value = false;
  }
}
</script>

<style scoped>
.login-page {
  position: relative;
  min-height: 100svh;
  display: grid;
  grid-template-columns: minmax(0, 0.92fr) minmax(0, 1.08fr);
  align-items: center;
  padding: 32px max(28px, calc((100vw - 1350px) / 2));
  background:
    radial-gradient(ellipse at 20% 25%, var(--xc-login-glow) 8%, transparent 65%),
    var(--xc-page-bg);
}

.login-theme-bar {
  position: absolute;
  top: 20px;
  right: 24px;
  z-index: 2;
}

.login-hero {
  position: relative;
  isolation: isolate;
  display: flex;
  align-items: flex-end;
  min-height: clamp(540px, 82svh, 750px);
  overflow: hidden;
  border-radius: 30px;
  background: #182e3d;
  box-shadow: 0 20px 60px rgb(34 48 68 / 17%);
  color: #f8fbff;
}

.hero-image,
.login-hero::after {
  position: absolute;
  inset: 0;
  z-index: -1;
  width: 100%;
  height: 100%;
}

.hero-image {
  object-fit: cover;
  object-position: center 46%;
  filter: saturate(0.78);
}

.login-hero::after {
  content: "";
  background: linear-gradient(0deg, rgb(6 18 31 / 88%), rgb(6 18 31 / 14%) 45%, transparent 72%);
}

.hero-copy {
  padding: clamp(30px, 4.5vw, 68px);
}

.hero-title {
  margin: 0 0 12px;
  font-size: clamp(28px, 3.3vw, 52px);
  line-height: 1.15;
  font-weight: 700;
  letter-spacing: -0.045em;
}

.hero-description {
  margin: 0;
  color: #e0e7f2;
  font-size: 15px;
  line-height: 1.7;
}

.login-content {
  display: grid;
  place-items: center;
  padding: 28px clamp(28px, 4.2vw, 74px) 28px clamp(20px, 2.6vw, 44px);
}

.login-panel {
  width: 100%;
  max-width: 430px;
}

.login-brand {
  display: flex;
  align-items: flex-start;
  flex-direction: column;
  gap: 16px;
  margin-bottom: 28px;
}

.login-brand .brand-mark {
  width: 52px;
  height: 52px;
  border-radius: 15px;
  font-size: 34px;
}

.login-brand h1 {
  margin: 0;
  font-size: clamp(30px, 3.2vw, 45px);
  font-weight: 700;
  letter-spacing: -0.04em;
}

.login-tabs :deep(.el-tabs__header) {
  margin-bottom: 26px;
}

.login-tabs :deep(.el-tabs__nav-wrap) {
  padding: 4px;
  border: 1px solid var(--xc-border);
  border-radius: 12px;
  background: var(--xc-surface-muted);
}

.login-tabs :deep(.el-tabs__nav-wrap::after),
.login-tabs :deep(.el-tabs__active-bar) {
  display: none;
}

.login-tabs :deep(.el-tabs__nav) {
  gap: 4px;
}

.login-tabs :deep(.el-tabs__item) {
  height: 36px;
  padding: 0 6px;
  border-radius: 8px;
  color: var(--xc-text-muted);
  font-size: 13px;
  font-weight: 600;
}

.login-tabs :deep(.el-tabs__item.is-active) {
  background: var(--xc-card-bg);
  box-shadow: 0 1px 3px rgb(32 42 67 / 13%);
  color: var(--xc-text);
}

.login-tabs :deep(.el-form-item__label) {
  color: var(--xc-text);
  font-weight: 600;
}

.login-tabs :deep(.el-input__wrapper) {
  min-height: 43px;
  padding-inline: 13px;
}

.login-submit {
  width: 100%;
  min-height: 45px;
  margin-top: 4px;
  font-weight: 650;
  box-shadow: 0 4px 10px rgb(20 100 216 / 20%);
}

@media (max-width: 720px) {
  .login-page {
    grid-template-columns: minmax(0, 1fr);
    padding: 24px;
  }

  .login-hero {
    display: none;
  }

  .login-content {
    padding: 20px 0;
  }
}
</style>
