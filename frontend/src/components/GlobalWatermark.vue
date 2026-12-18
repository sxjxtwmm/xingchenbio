<template>
  <Teleport to="body">
    <div
      v-if="authStore.user"
      ref="overlayRef"
      class="xc-global-watermark"
      aria-hidden="true"
    >
      <el-watermark
        :key="renderKey"
        :content="watermarkLines"
        :font="watermarkFont"
        :rotate="-22"
        :gap="[110, 95]"
        :offset="[55, 48]"
        :z-index="3000"
        style="width: 100%; height: 100%"
      >
        <div style="width: 100%; height: 100%" />
      </el-watermark>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";

const authStore = useAuthStore();
const appStore = useAppStore();

const overlayRef = ref<HTMLElement | null>(null);
const isDark = ref(document.documentElement.classList.contains("dark"));
const renderKey = ref(0);
const nowText = ref(formatNow());

function formatNow(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  return `${y}-${m}-${day} ${hh}:${mm}:${ss}`;
}

const employeeDisplay = computed(() => {
  const u = authStore.user;
  if (!u) return "";
  if (u.employee_id) {
    const emp = appStore.employees.find((e) => e.id === u.employee_id);
    if (emp?.name) return `${emp.name} (${u.username})`;
  }
  return u.username;
});

const companyLabel = computed(() => {
  const name = authStore.user?.company_name || "山西星尘生物";
  return name.replace(/科技有限公司$/, "");
});

const watermarkLines = computed<string[]>(() => [
  `${companyLabel.value} · ${employeeDisplay.value}`,
  nowText.value,
]);

const watermarkFont = computed(() => ({
  color: isDark.value ? "rgba(255, 255, 255, 0.075)" : "rgba(23, 23, 23, 0.06)",
  fontSize: 13,
  fontWeight: 500,
  fontFamily:
    '"PingFang SC", "Noto Sans SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif',
}));

let themeObserver: MutationObserver | null = null;
let tamperObserver: MutationObserver | null = null;
let dateTimer: ReturnType<typeof setInterval> | null = null;

function enforceOverlayStyle(el: HTMLElement) {
  el.style.setProperty("position", "fixed", "important");
  el.style.setProperty("inset", "0", "important");
  el.style.setProperty("width", "100vw", "important");
  el.style.setProperty("height", "100vh", "important");
  el.style.setProperty("pointer-events", "none", "important");
  el.style.setProperty("z-index", "3000", "important");
  el.style.setProperty("display", "block", "important");
  el.style.setProperty("visibility", "visible", "important");
  el.style.setProperty("opacity", "1", "important");
}

onMounted(() => {
  themeObserver = new MutationObserver(() => {
    isDark.value = document.documentElement.classList.contains("dark");
  });
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["class"],
  });

  // Anti-tamper guard: restore overlay if removed or hidden via DevTools
  tamperObserver = new MutationObserver((mutations) => {
    const el = overlayRef.value;
    for (const m of mutations) {
      if (m.type === "childList" && el && !document.body.contains(el)) {
        document.body.appendChild(el);
        renderKey.value += 1;
        return;
      }
      if (m.type === "attributes" && el && m.target === el) {
        enforceOverlayStyle(el);
      }
    }
  });
  tamperObserver.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["style", "class", "hidden"],
  });

  dateTimer = setInterval(() => {
    nowText.value = formatNow();
  }, 1000);
});

onUnmounted(() => {
  themeObserver?.disconnect();
  tamperObserver?.disconnect();
  if (dateTimer) clearInterval(dateTimer);
});
</script>

<style>
.xc-global-watermark {
  position: fixed !important;
  inset: 0 !important;
  width: 100vw !important;
  height: 100vh !important;
  pointer-events: none !important;
  z-index: 3000 !important;
  user-select: none !important;
  overflow: hidden !important;
}
</style>
