<template>
  <el-drawer
    :model-value="modelValue"
    title="物流轨迹详情"
    size="min(560px, 100vw)"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="trace-drawer-body">
      <template v-if="trace">
        <section class="trace-summary">
          <div class="trace-summary-top">
            <div class="trace-waybill">
              <span class="trace-carrier">{{ carrierLabel }}</span>
              <span v-if="trace.has_tracking" class="trace-tracking-no mono tabular">
                {{ trace.tracking_no }}
              </span>
              <span v-else class="trace-tracking-empty">暂未上传快递单号</span>
              <button
                v-if="trace.has_tracking"
                type="button"
                class="trace-copy-btn"
                :title="`复制快递单号 ${trace.tracking_no}`"
                @click="copyTrackingNo"
              >
                <el-icon><CopyDocument /></el-icon>
                <span>复制</span>
              </button>
            </div>
            <el-tag :type="transitMeta.type" size="small">
              {{ transitMeta.label }}
            </el-tag>
          </div>

          <div class="trace-meta-grid">
            <div class="trace-meta-item">
              <span class="trace-meta-label">发货单号</span>
              <span class="trace-meta-value mono tabular">{{ trace.delivery_no || "-" }}</span>
            </div>
            <div class="trace-meta-item">
              <span class="trace-meta-label">关联订单</span>
              <span class="trace-meta-value mono tabular">{{ trace.order_no || "-" }}</span>
            </div>
            <div class="trace-meta-item">
              <span class="trace-meta-label">发货状态</span>
              <span class="trace-meta-value">
                {{ DELIVERY_STATUS_MAP[trace.delivery_status]?.label || trace.delivery_status || "-" }}
              </span>
            </div>
            <div class="trace-meta-item">
              <span class="trace-meta-label">上次查询</span>
              <span class="trace-meta-value tabular">
                {{ trace.last_queried_at ? formatDateTime(trace.last_queried_at) : "尚未查询" }}
              </span>
            </div>
          </div>

          <div class="trace-summary-actions">
            <div class="trace-action-group">
              <el-button
                type="primary"
                plain
                size="small"
                icon="Refresh"
                :loading="refreshing"
                :disabled="!trace.has_tracking"
                @click="handleRefresh"
              >
                刷新路由
              </el-button>
              <a
                v-if="safeOfficialUrl"
                :href="safeOfficialUrl"
                target="_blank"
                rel="noopener noreferrer"
                class="trace-official-link"
              >
                <span>官网查询</span>
                <el-icon class="trace-official-icon"><ArrowRight /></el-icon>
              </a>
            </div>
            <div class="trace-action-hints">
              <span v-if="cooldownSeconds > 0" class="trace-hint tabular">
                冷却 {{ cooldownSeconds }}s
              </span>
              <span v-else-if="trace.is_terminal" class="trace-hint">已达终态</span>
              <span v-else-if="trace.needs_phone_tail" class="trace-hint">
                需收件手机尾号校验
              </span>
            </div>
          </div>
        </section>

        <el-alert
          v-if="trace.needs_sign_confirm"
          type="success"
          show-icon
          :closable="false"
          class="trace-alert"
          title="物流路由显示已签收，待仓管确认签收"
        >
          <div class="trace-sign-prompt">
            <span class="trace-sign-desc">
              系统仅提示路由签收结果，不会自动变更发货单状态，请核实后确认。
            </span>
            <el-button
              v-if="authStore.hasPerm('fulfillment:ship')"
              type="success"
              size="small"
              :loading="signing"
              @click="handleSignDelivery"
            >
              确认签收
            </el-button>
          </div>
        </el-alert>

        <el-alert
          v-if="trace.last_error"
          type="warning"
          show-icon
          :closable="false"
          class="trace-alert"
          title="物流查询提示"
          :description="trace.last_error"
        />

        <section class="trace-timeline-section">
          <div class="trace-section-head">
            <span class="trace-section-title">路由轨迹</span>
            <span v-if="trace.traces.length" class="trace-section-count tabular">
              共 {{ trace.traces.length }} 条
            </span>
          </div>

          <el-empty
            v-if="!trace.has_tracking"
            description="暂未上传快递单号，上传单号后可查询最新路由"
            :image-size="68"
          />
          <el-empty
            v-else-if="!trace.traces.length"
            description="暂无物流轨迹记录，可点击上方「刷新路由」获取最新节点"
            :image-size="68"
          />
          <el-timeline v-else class="trace-timeline">
            <el-timeline-item
              v-for="(node, idx) in trace.traces"
              :key="`${node.time}-${idx}`"
              :type="idx === 0 ? latestDotType : 'info'"
              :hollow="idx !== 0"
              hide-timestamp
            >
              <div class="trace-node" :class="{ 'is-latest': idx === 0 }">
                <div class="trace-node-head">
                  <span class="trace-node-time mono tabular">{{ node.time || "-" }}</span>
                  <span v-if="node.location" class="trace-node-location">{{ node.location }}</span>
                  <span v-if="node.status && node.status !== node.location" class="trace-node-status">
                    {{ node.status }}
                  </span>
                </div>
                <div class="trace-node-context">{{ node.context || "-" }}</div>
              </div>
            </el-timeline-item>
          </el-timeline>
        </section>
      </template>

      <el-empty v-else-if="!loading" description="暂无物流信息" :image-size="68" />
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAuthStore } from "@/stores/auth";
import type { DeliveryLogisticsTrace } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import { rethrowUnexpectedError } from "@/utils/contract";
import {
  DELIVERY_STATUS_MAP,
  formatDateTime,
  getLogisticsTransitStateMeta,
  type TagType,
} from "@/utils/format";

const props = defineProps<{
  modelValue: boolean;
  deliveryId: number | null;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "refreshed", trace: DeliveryLogisticsTrace): void;
  (e: "signed", deliveryId: number): void;
}>();

const authStore = useAuthStore();
const traceLoader = useLatestAsync();

const loading = ref(false);
const refreshing = ref(false);
const signing = ref(false);
const trace = ref<DeliveryLogisticsTrace | null>(null);
const cooldownSeconds = ref(0);
let cooldownTimer: number | null = null;

const carrierLabel = computed(
  () => trace.value?.carrier_name || trace.value?.logistics_company || "未指定物流",
);

const transitMeta = computed(() => getLogisticsTransitStateMeta(trace.value?.transit_state));

const latestDotType = computed<TagType>(() => {
  const state = trace.value?.transit_state;
  if (state === "SIGNED") return "success";
  if (state === "EXCEPTION" || state === "RETURNED") return "danger";
  if (state === "OUT_FOR_DELIVERY") return "warning";
  return "primary";
});

const safeOfficialUrl = computed(() => {
  const raw = (trace.value?.official_query_url || "").trim();
  return /^https?:\/\//i.test(raw) ? raw : "";
});

function stopCooldownTimer() {
  if (cooldownTimer !== null) {
    window.clearInterval(cooldownTimer);
    cooldownTimer = null;
  }
}

function syncCooldown(data: DeliveryLogisticsTrace | null) {
  stopCooldownTimer();
  const next = data?.cooldown_active ? Math.max(0, Math.floor(data.cooldown_remaining_seconds)) : 0;
  cooldownSeconds.value = next;
  if (next > 0) {
    cooldownTimer = window.setInterval(() => {
      if (cooldownSeconds.value <= 1) {
        cooldownSeconds.value = 0;
        stopCooldownTimer();
      } else {
        cooldownSeconds.value -= 1;
      }
    }, 1000);
  }
}

async function loadTrace(deliveryId: number) {
  loading.value = true;
  const { seq, signal } = traceLoader.next();
  try {
    const data = await fulfillmentApi.getDeliveryTrace(deliveryId, { signal });
    if (!traceLoader.isLatest(seq)) return;
    trace.value = data;
    syncCooldown(data);
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    if (traceLoader.isLatest(seq)) {
      loading.value = false;
    }
  }
}

async function handleRefresh() {
  if (!props.deliveryId || !trace.value?.has_tracking || refreshing.value) return;
  refreshing.value = true;
  try {
    const data = await fulfillmentApi.refreshDeliveryTrace(props.deliveryId);
    trace.value = data;
    syncCooldown(data);
    if (data.cooldown_active) {
      ElMessage.info(`刚查询过物流路由，请 ${data.cooldown_remaining_seconds} 秒后再刷新`);
    } else if (data.last_error) {
      ElMessage.warning(data.last_error);
    } else {
      ElMessage.success("物流路由已更新");
      emit("refreshed", data);
    }
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    refreshing.value = false;
  }
}

async function handleSignDelivery() {
  const current = trace.value;
  if (!current || signing.value) return;
  const confirmed = await confirmAction(
    `物流路由显示运单 ${current.tracking_no || current.delivery_no} 已签收，确认将发货单 ${current.delivery_no} 标记为已签收？`,
    "确认签收",
  );
  if (!confirmed) return;

  signing.value = true;
  try {
    await fulfillmentApi.signDelivery(current.delivery_id);
    ElMessage.success("发货单已确认签收");
    emit("signed", current.delivery_id);
    await loadTrace(current.delivery_id);
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    signing.value = false;
  }
}

function copyTextFallback(text: string): boolean {
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.top = "0";
  textarea.style.left = "-9999px";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  try {
    textarea.select();
    textarea.setSelectionRange(0, text.length);
    return document.execCommand("copy");
  } finally {
    textarea.remove();
  }
}

async function copyTrackingNo() {
  const value = trace.value?.tracking_no.trim() || "";
  if (!value) return;
  let copied = false;
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(value);
      copied = true;
    } catch (err) {
      if (!(err instanceof DOMException)) throw err;
      copied = copyTextFallback(value);
    }
  } else {
    copied = copyTextFallback(value);
  }
  if (copied) {
    ElMessage.success("已复制快递单号");
  } else {
    ElMessage.warning("复制失败，请手动复制");
  }
}

watch(
  () => [props.modelValue, props.deliveryId] as const,
  ([visible, deliveryId]) => {
    if (visible && deliveryId) {
      trace.value = null;
      syncCooldown(null);
      loadTrace(deliveryId);
    } else if (!visible) {
      traceLoader.cancel();
      stopCooldownTimer();
    }
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  traceLoader.cancel();
  stopCooldownTimer();
});
</script>

<style scoped>
.trace-drawer-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 180px;
}

.trace-summary {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border: 1px solid var(--xc-border);
  border-radius: 8px;
  background: var(--xc-surface-muted);
}

.trace-summary-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px 12px;
  flex-wrap: wrap;
}

.trace-waybill {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
  flex: 1 1 220px;
}

.trace-carrier {
  flex: 0 0 auto;
  padding: 2px 8px;
  border: 1px solid var(--xc-border);
  border-radius: 4px;
  background: var(--xc-card-bg);
  color: var(--xc-text-secondary);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.4;
}

.trace-tracking-no {
  color: var(--xc-text);
  font-size: 15px;
  font-weight: 600;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.trace-tracking-empty {
  color: var(--xc-text-muted);
  font-size: 13px;
}

.trace-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border: 1px solid var(--xc-border);
  border-radius: 4px;
  background: var(--xc-card-bg);
  color: var(--xc-text-secondary);
  font-size: 12px;
  line-height: 1.4;
  cursor: pointer;
}

.trace-copy-btn:hover {
  border-color: var(--xc-primary);
  color: var(--xc-primary);
}

.trace-meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 16px;
}

.trace-meta-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.trace-meta-label {
  color: var(--xc-text-muted);
  font-size: 11px;
  line-height: 1.4;
}

.trace-meta-value {
  color: var(--xc-text-secondary);
  font-size: 12.5px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.trace-summary-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding-top: 12px;
  border-top: 1px solid var(--xc-border);
}

.trace-action-group {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
}

.trace-official-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--xc-primary);
  font-size: 12.5px;
  font-weight: 500;
  text-decoration: none;
}

.trace-official-link:hover {
  text-decoration: underline;
}

.trace-official-icon {
  font-size: 12px;
}

.trace-action-hints {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.trace-hint {
  color: var(--xc-text-muted);
  font-size: 12px;
}

.trace-alert {
  border-radius: 8px;
}

.trace-sign-prompt {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-top: 4px;
}

.trace-sign-desc {
  color: var(--xc-text-secondary);
  font-size: 12px;
  line-height: 1.5;
  flex: 1 1 220px;
}

.trace-timeline-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.trace-section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.trace-section-title {
  color: var(--xc-text);
  font-size: 14px;
  font-weight: 600;
}

.trace-section-count {
  color: var(--xc-text-muted);
  font-size: 12px;
}

.trace-timeline {
  padding-left: 4px;
  margin: 0;
}

.trace-node {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.trace-node-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 8px;
}

.trace-node-time {
  color: var(--xc-text-muted);
  font-size: 12px;
  line-height: 1.4;
}

.trace-node-location {
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--xc-surface-muted);
  color: var(--xc-text-secondary);
  font-size: 11px;
  line-height: 1.45;
}

.trace-node-status {
  color: var(--xc-text-muted);
  font-size: 11px;
}

.trace-node-context {
  color: var(--xc-text-secondary);
  font-size: 13px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.trace-node.is-latest .trace-node-context {
  color: var(--xc-text);
  font-weight: 500;
}

@media (max-width: 480px) {
  .trace-summary {
    padding: 12px;
  }

  .trace-meta-grid {
    grid-template-columns: 1fr;
  }
}
</style>
