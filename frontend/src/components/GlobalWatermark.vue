<template>
  <Teleport to="body">
    <div
      v-if="shouldRender"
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
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";

const route = useRoute();
const authStore = useAuthStore();
const appStore = useAppStore();

const overlayRef = ref<HTMLElement | null>(null);
const renderKey = ref(0);
const nowText = ref(formatMinuteNow());

const hideWatermark = computed(() => Boolean(route.meta.hideWatermark));
const shouldRender = computed(() => Boolean(authStore.user) && !hideWatermark.value);

function formatMinuteNow(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${y}-${m}-${day} ${hh}:${mm}`;
}

const employeeDisplay = computed(() => {
  const u = authStore.user;
  if (!u) return "";
  if (u.employee_id) {
    const emp = appStore.employeeMap.get(u.employee_id);
    if (emp?.name) return `${emp.name} (${u.username})`;
  }
  return u.username;
});

const watermarkLines = computed<string[]>(() => [
  `山西星尘生物 · ${employeeDisplay.value}`,
  nowText.value,
]);

const watermarkFont = computed(() => ({
  color: appStore.isDark ? "rgba(255, 255, 255, 0.075)" : "rgba(23, 23, 23, 0.06)",
  fontSize: 13,
  fontWeight: 500,
  fontFamily:
    '"PingFang SC", "Noto Sans SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif',
}));

let bodyChildObserver: MutationObserver | null = null;
let overlayAttrObserver: MutationObserver | null = null;
let dateTimer: ReturnType<typeof setInterval> | null = null;

function enforceOverlayStyle(el: HTMLElement) {
  if (!shouldRender.value) return;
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

function attachOverlayAttrObserver(el: HTMLElement | null) {
  overlayAttrObserver?.disconnect();
  overlayAttrObserver = null;
  if (!el || !shouldRender.value) return;
  overlayAttrObserver = new MutationObserver(() => {
    enforceOverlayStyle(el);
  });
  overlayAttrObserver.observe(el, {
    attributes: true,
    attributeFilter: ["style", "class", "hidden"],
  });
}

watch([overlayRef, shouldRender], ([el, visible]) => {
  attachOverlayAttrObserver(visible ? el : null);
});

onMounted(() => {
  // Watch direct children of body ONLY (subtree: false) to avoid firing on every app DOM update
  bodyChildObserver = new MutationObserver(() => {
    if (!shouldRender.value) return;
    const el = overlayRef.value;
    if (el && !document.body.contains(el)) {
      document.body.appendChild(el);
      renderKey.value += 1;
    }
  });
  bodyChildObserver.observe(document.body, {
    childList: true,
    subtree: false,
  });

  attachOverlayAttrObserver(shouldRender.value ? overlayRef.value : null);

  // Minute-level redraw (60s) instead of every second
  dateTimer = setInterval(() => {
    const next = formatMinuteNow();
    if (next !== nowText.value) {
      nowText.value = next;
    }
  }, 60_000);
});

onUnmounted(() => {
  bodyChildObserver?.disconnect();
  overlayAttrObserver?.disconnect();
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

@media print {
  .xc-global-watermark {
    display: none !important;
    visibility: hidden !important;
    opacity: 0 !important;
  }
}
</style>
