<template>
  <main class="login-shell">
    <div class="login-backdrop" aria-hidden="true">
      <div class="glow glow-top" />
      <div class="glow glow-bottom" />
      <div class="dot-grid" />
    </div>

    <header class="login-topbar">
      <ThemeToggle />
    </header>

    <section class="login-stage">
      <div class="login-card">
        <div class="card-brand">
          <div class="logo-badge" aria-hidden="true">
            <svg viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
              <path
                d="M14 3.5L16.7 11.3L24.5 14L16.7 16.7L14 24.5L11.3 16.7L3.5 14L11.3 11.3L14 3.5Z"
                fill="currentColor"
                fill-opacity="0.95"
              />
              <circle cx="21.5" cy="6.5" r="1.75" fill="currentColor" fill-opacity="0.65" />
            </svg>
          </div>
          <div class="brand-text">
            <h1>山西星尘生物科技有限公司</h1>
          </div>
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
              placeholder="请输入员工用户名"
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
              placeholder="请输入登录密码"
            />
          </el-form-item>

          <el-button
            type="primary"
            native-type="submit"
            :loading="loading"
            class="login-submit"
          >
            {{ loading ? "正在登录..." : "登录" }}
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
  padding: 28px 20px;
  overflow: hidden;
  background: var(--xc-page-bg);
}

.login-backdrop {
  position: absolute;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
}

.glow {
  position: absolute;
  border-radius: 50%;
  filter: blur(88px);
  opacity: 0.55;
}

.glow-top {
  top: -180px;
  left: 50%;
  width: 680px;
  height: 420px;
  transform: translateX(-62%);
  background: radial-gradient(circle, rgb(20 100 216 / 18%) 0%, transparent 72%);
}

.glow-bottom {
  right: -120px;
  bottom: -180px;
  width: 540px;
  height: 420px;
  background: radial-gradient(circle, rgb(15 118 110 / 13%) 0%, transparent 72%);
}

.dot-grid {
  position: absolute;
  inset: 0;
  background-image: radial-gradient(rgb(28 30 38 / 6.5%) 1px, transparent 1px);
  background-size: 24px 24px;
  mask-image: radial-gradient(ellipse 68% 62% at 50% 45%, #000 35%, transparent 100%);
}

:global(html.dark) .glow-top {
  background: radial-gradient(circle, rgb(76 142 247 / 22%) 0%, transparent 72%);
}

:global(html.dark) .glow-bottom {
  background: radial-gradient(circle, rgb(52 211 153 / 12%) 0%, transparent 72%);
}

:global(html.dark) .dot-grid {
  background-image: radial-gradient(rgb(230 235 245 / 7%) 1px, transparent 1px);
}

.login-topbar {
  position: fixed;
  top: 20px;
  right: 24px;
  z-index: 10;
}

.login-stage {
  position: relative;
  z-index: 1;
  width: 100%;
  max-width: 424px;
  display: flex;
  flex-direction: column;
  align-items: center;
  animation: card-enter 0.38s cubic-bezier(0.16, 1, 0.3, 1) both;
}

.login-card {
  width: 100%;
  padding: 36px 34px 26px;
  border: 1px solid var(--xc-border);
  border-radius: 22px;
  background: color-mix(in srgb, var(--xc-card-bg) 92%, transparent);
  backdrop-filter: blur(18px);
  box-shadow:
    0 1px 2px rgb(16 24 40 / 4%),
    0 18px 44px -12px rgb(16 24 40 / 10%);
}

:global(html.dark) .login-card {
  box-shadow:
    0 1px 0 rgb(255 255 255 / 4%) inset,
    0 24px 56px -12px rgb(0 0 0 / 55%);
}

.card-brand {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-bottom: 30px;
  text-align: center;
}

.logo-badge {
  display: grid;
  place-items: center;
  flex: none;
  width: 44px;
  height: 44px;
  border-radius: 13px;
  background: linear-gradient(145deg, #1c71ea 0%, #0f56c2 62%, #0d6e6e 100%);
  color: #ffffff;
  box-shadow: 0 8px 20px -6px rgb(20 100 216 / 45%);
}

.logo-badge svg {
  width: 24px;
  height: 24px;
}

.brand-text h1 {
  margin: 0;
  font-size: 18.5px;
  line-height: 1.3;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--xc-text);
}

.login-form :deep(.el-form-item) {
  margin-bottom: 18px;
}

.login-form :deep(.el-form-item__label) {
  padding-bottom: 6px;
  line-height: 1.3;
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text-secondary);
}

.login-form :deep(.el-input__wrapper) {
  min-height: 44px;
  padding: 2px 13px;
  border-radius: 11px;
  box-shadow: 0 0 0 1px var(--xc-border) inset;
  background-color: var(--xc-card-bg);
  transition: box-shadow 0.18s ease, background-color 0.18s ease;
}

.login-form :deep(.el-input__wrapper:hover) {
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--xc-text-muted) 45%, var(--xc-border)) inset;
}

.login-form :deep(.el-input__wrapper.is-focus) {
  box-shadow:
    0 0 0 1.5px var(--xc-primary) inset,
    0 0 0 4px var(--xc-primary-soft);
}

.login-form :deep(.el-input__prefix) {
  color: var(--xc-text-muted);
}

.inline-action {
  border: 0;
  padding: 2px 6px;
  border-radius: 6px;
  background: transparent;
  color: var(--xc-primary);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 0.15s ease;
}

.inline-action:hover {
  background: var(--xc-primary-soft);
}

.login-submit {
  width: 100%;
  height: 44px;
  margin-top: 8px;
  border: 0;
  border-radius: 11px;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.04em;
  background: linear-gradient(180deg, #1b6fe8 0%, #1460d1 100%);
  box-shadow: 0 8px 20px -8px rgb(20 100 216 / 55%);
  transition: transform 0.14s ease, box-shadow 0.18s ease, filter 0.18s ease;
}

.login-submit:hover {
  filter: brightness(1.04);
  box-shadow: 0 10px 24px -8px rgb(20 100 216 / 65%);
}

.login-submit:active {
  transform: translateY(1px);
}

.card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 22px;
  padding-top: 16px;
  border-top: 1px solid color-mix(in srgb, var(--xc-border) 75%, transparent);
  font-size: 12.5px;
  color: var(--xc-text-muted);
}

.tenant-indicator {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--xc-positive);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--xc-positive) 18%, transparent);
}

.tenant-indicator strong {
  color: var(--xc-text);
  font-weight: 600;
}

.switch-btn {
  border: 0;
  padding: 4px 8px;
  border-radius: 7px;
  background: transparent;
  color: var(--xc-text-secondary);
  font: inherit;
  font-weight: 500;
  cursor: pointer;
  transition: color 0.15s ease, background-color 0.15s ease;
}

.switch-btn:hover {
  color: var(--xc-primary);
  background: var(--xc-primary-soft);
}

.login-footnote {
  margin-top: 20px;
  font-size: 12px;
  color: var(--xc-text-muted);
  letter-spacing: 0.02em;
}

.slide-fade-enter-active,
.slide-fade-leave-active {
  transition: opacity 0.18s ease, transform 0.18s ease;
}

.slide-fade-enter-from,
.slide-fade-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

@keyframes card-enter {
  from {
    opacity: 0;
    transform: translateY(10px);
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
    padding: 28px 22px 22px;
    border-radius: 18px;
  }

  .login-topbar {
    top: 14px;
    right: 14px;
  }
}
</style>
