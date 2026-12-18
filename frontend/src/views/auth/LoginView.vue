<template>
  <main class="login-shell">
    <header class="login-topbar">
      <ThemeToggle />
    </header>

    <section class="login-stage">
      <div class="login-card">
        <div class="card-brand">
          <div class="logo-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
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
          </div>
          <h1>山西星尘生物科技有限公司</h1>
        </div>

        <el-form
          :model="loginForm"
          label-position="top"
          hide-required-asterisk
          size="large"
          class="login-form"
          @submit.prevent="handleLogin"
        >
          <transition name="slide-fade">
            <el-form-item v-if="showCompanyInput" label="公司编码" class="company-field">
              <el-input
                ref="companyInputRef"
                v-model="loginForm.company_code"
                prefix-icon="OfficeBuilding"
                placeholder="例如 XC001"
                @keyup.enter="confirmCompanyCode"
              >
                <template #suffix>
                  <button type="button" class="inline-action" @click="confirmCompanyCode">完成</button>
                </template>
              </el-input>
            </el-form-item>
          </transition>

          <el-form-item label="账号">
            <el-input
              v-model="loginForm.username"
              prefix-icon="User"
              autocomplete="username"
              placeholder="员工用户名"
              clearable
            />
          </el-form-item>

          <el-form-item label="密码">
            <el-input
              v-model="loginForm.password"
              prefix-icon="Lock"
              type="password"
              autocomplete="current-password"
              show-password
              placeholder="登录密码"
            />
          </el-form-item>

          <el-button
            type="primary"
            native-type="submit"
            :loading="loading"
            class="login-submit"
          >
            {{ loading ? "正在登录" : "登录" }}
          </el-button>
        </el-form>

        <div class="card-footer">
          <span class="tenant-indicator">
            <span class="status-dot" aria-hidden="true" />
            <span>公司编码</span>
            <strong class="mono">{{ loginForm.company_code }}</strong>
          </span>
          <button
            type="button"
            class="switch-btn"
            @click="toggleCompanyInput"
          >
            {{ showCompanyInput ? "收起" : "切换" }}
          </button>
        </div>
      </div>

      <footer class="login-footnote">
        山西星尘生物科技有限公司 · 内部管理系统
      </footer>
    </section>
  </main>
</template>

<script setup lang="ts">
import { nextTick, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage, type InputInstance } from "element-plus";
import { useAuthStore } from "@/stores/auth";
import ThemeToggle from "@/components/ThemeToggle.vue";

const LAST_COMPANY_KEY = "xc_last_company_code";
const DEFAULT_COMPANY_CODE =
  (import.meta.env.VITE_DEFAULT_COMPANY_CODE as string | undefined)?.trim() || "XC001";

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();

const loading = ref(false);
const showCompanyInput = ref(false);
const companyInputRef = ref<InputInstance | null>(null);

const savedCompanyCode = localStorage.getItem(LAST_COMPANY_KEY)?.trim() || DEFAULT_COMPANY_CODE;

const loginForm = reactive({
  company_code: savedCompanyCode,
  username: "",
  password: "",
});

async function toggleCompanyInput() {
  if (showCompanyInput.value) {
    confirmCompanyCode();
    return;
  }
  showCompanyInput.value = true;
  await nextTick();
  companyInputRef.value?.focus();
}

function confirmCompanyCode() {
  const code = loginForm.company_code.trim();
  if (!code) {
    ElMessage.warning("请先填写公司编码");
    return;
  }
  loginForm.company_code = code;
  showCompanyInput.value = false;
}

async function handleLogin() {
  const companyCode = loginForm.company_code.trim();
  const username = loginForm.username.trim();
  if (!companyCode || !username || !loginForm.password) {
    ElMessage.warning("请完整填写账号和密码");
    return;
  }
  loading.value = true;
  try {
    await authStore.login(companyCode, username, loginForm.password);
    localStorage.setItem(LAST_COMPANY_KEY, companyCode);
    ElMessage.success("登录成功");
    const redirect = (route.query.redirect as string) || "/dashboard";
    router.replace(redirect);
  } finally {
    loading.value = false;
  }
}
</script>

<style scoped>
.login-shell {
  position: relative;
  min-height: 100svh;
  display: grid;
  place-items: center;
  padding: 24px;
  background: var(--xc-page-bg);
}

.login-topbar {
  position: fixed;
  top: 20px;
  right: 24px;
  z-index: 10;
}

.login-stage {
  width: 100%;
  max-width: 400px;
  display: flex;
  flex-direction: column;
  align-items: center;
  animation: card-enter 280ms var(--xc-ease) both;
}

.login-card {
  width: 100%;
  padding: 32px 32px 24px;
  border: 1px solid var(--xc-border);
  border-radius: 16px;
  background: var(--xc-card-bg);
  box-shadow: 0 1px 2px rgb(0 0 0 / 4%), 0 8px 24px rgb(0 0 0 / 4%);
}

:global(html.dark) .login-card {
  box-shadow: none;
}

.card-brand {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-bottom: 28px;
  text-align: center;
}

.logo-mark {
  display: grid;
  place-items: center;
  flex: none;
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: var(--xc-primary);
  color: #ffffff;
}

:global(html.dark) .logo-mark {
  color: #0e1714;
}

.logo-mark svg {
  width: 20px;
  height: 20px;
}

.card-brand h1 {
  margin: 0;
  font-size: 18px;
  line-height: 1.35;
  font-weight: 600;
  letter-spacing: -0.01em;
  text-wrap: balance;
  color: var(--xc-text);
}

.login-form :deep(.el-form-item) {
  margin-bottom: 16px;
}

.login-form :deep(.el-form-item__label) {
  padding-bottom: 6px;
  line-height: 1.4;
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0;
  color: var(--xc-text-secondary);
}

.login-form :deep(.el-input__wrapper) {
  min-height: 44px;
  padding: 0 12px;
  border-radius: 8px;
  box-shadow: 0 0 0 1px var(--el-border-color) inset;
  background-color: var(--xc-card-bg);
  transition: box-shadow 150ms var(--xc-ease), background-color 150ms var(--xc-ease);
}

.login-form :deep(.el-input__wrapper:hover) {
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--xc-text) 24%, transparent) inset;
}

.login-form :deep(.el-input__wrapper.is-focus) {
  box-shadow:
    0 0 0 1.5px var(--xc-primary) inset,
    0 0 0 3px var(--xc-primary-soft);
}

.login-form :deep(.el-input__prefix) {
  color: var(--xc-text-muted);
}

.inline-action {
  border: 0;
  padding: 2px 8px;
  border-radius: 6px;
  background: transparent;
  color: var(--xc-primary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 150ms var(--xc-ease);
}

.inline-action:hover {
  background: var(--xc-primary-soft);
}

.login-submit {
  width: 100%;
  height: 44px;
  margin-top: 8px;
  border: 0;
  border-radius: 8px;
  font-size: 15px;
  font-weight: 500;
  letter-spacing: 0.02em;
  background: var(--xc-primary);
  color: #ffffff;
  transition: background-color 150ms var(--xc-ease), transform 120ms var(--xc-ease);
}

.login-submit:hover {
  background: var(--xc-primary-hover);
}

.login-submit:active {
  transform: scale(0.985);
}

:global(html.dark) .login-submit {
  background: #ededec;
  color: #141514;
}

:global(html.dark) .login-submit:hover {
  background: #ffffff;
}

.card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid var(--xc-border);
  font-size: 12px;
  color: var(--xc-text-muted);
}

.tenant-indicator {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--xc-positive);
}

.tenant-indicator strong {
  color: var(--xc-text);
  font-weight: 500;
}

.switch-btn {
  border: 0;
  padding: 4px 8px;
  border-radius: 6px;
  background: transparent;
  color: var(--xc-text-secondary);
  font: inherit;
  font-weight: 500;
  cursor: pointer;
  transition: color 150ms var(--xc-ease), background-color 150ms var(--xc-ease);
}

.switch-btn:hover {
  color: var(--xc-primary);
  background: var(--xc-primary-soft);
}

.login-footnote {
  margin-top: 16px;
  font-size: 12px;
  color: var(--xc-text-muted);
}

.slide-fade-enter-active,
.slide-fade-leave-active {
  transition: opacity 180ms var(--xc-ease), transform 180ms var(--xc-ease);
}

.slide-fade-enter-from,
.slide-fade-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

@keyframes card-enter {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@media (prefers-reduced-motion: reduce) {
  .login-stage {
    animation: none;
  }
}

@media (max-width: 480px) {
  .login-card {
    padding: 24px 20px 20px;
  }

  .login-topbar {
    top: 16px;
    right: 16px;
  }
}
</style>
