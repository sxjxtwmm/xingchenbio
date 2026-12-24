<template>
  <el-drawer
    :model-value="modelValue"
    :title="`客户跟进时间轴 - ${customerDetail?.customer_name || customerName || ''}`"
    size="620px"
    destroy-on-close
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="followup-drawer-body">
      <!-- Customer summary strip -->
      <div v-if="customerDetail" class="customer-brief">
        <div class="brief-row">
          <span class="brief-name">{{ customerDetail.customer_name }}</span>
          <el-tag
            :type="FOLLOW_STAGE_MAP[customerDetail.follow_stage || 'LEAD']?.type || 'info'"
            size="small"
          >
            {{ FOLLOW_STAGE_MAP[customerDetail.follow_stage || 'LEAD']?.label || '新线索' }}
          </el-tag>
          <el-tag v-if="customerDetail.is_public_pool === 1 || customerDetail.customer_type === 3" type="success" size="small">
            公海客户
          </el-tag>
          <el-tag v-else type="info" size="small" effect="plain">
            {{ customerDetail.owner_shop_name || "未指定店铺" }}
          </el-tag>
        </div>
        <div class="brief-meta">
          <span>联系人：{{ customerDetail.contact_person || "-" }} {{ customerDetail.phone || "" }}</span>
          <span v-if="customerDetail.next_follow_at" :class="{ 'overdue-text': customerDetail.is_follow_overdue }">
            下次跟进：{{ formatDateTime(customerDetail.next_follow_at) }}
            <template v-if="customerDetail.is_follow_overdue">
              （已逾期 {{ customerDetail.follow_overdue_days }} 天）
            </template>
          </span>
        </div>
        <div v-if="customerDetail.interested_products?.length" class="brief-products">
          <span class="brief-label">关注商品：</span>
          <el-tag
            v-for="p in customerDetail.interested_products"
            :key="p"
            size="small"
            type="info"
            effect="plain"
          >
            {{ cleanInterestedProductLabel(p) }}
          </el-tag>
        </div>
      </div>

      <!-- Quick add follow-up form -->
      <div v-if="canWrite" class="quick-form-card">
        <div class="section-title">新增跟进记录</div>
        <el-form :model="form" label-width="82px" size="small">
          <el-row :gutter="10">
            <el-col :span="12">
              <el-form-item label="跟进方式" required>
                <el-select v-model="form.follow_type" style="width: 100%">
                  <el-option
                    v-for="(label, val) in FOLLOW_TYPE_MAP"
                    :key="val"
                    :label="label"
                    :value="val"
                  />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="当前阶段" required>
                <el-select v-model="form.stage" style="width: 100%">
                  <el-option
                    v-for="(meta, val) in FOLLOW_STAGE_MAP"
                    :key="val"
                    :label="meta.label"
                    :value="val"
                  />
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item label="沟通纪要" required>
            <el-input
              v-model="form.content"
              type="textarea"
              :rows="3"
              maxlength="2000"
              show-word-limit
              placeholder="记录本次沟通重点：客户需求规格、报价反馈、异议点等"
            />
          </el-form-item>
          <el-row :gutter="10">
            <el-col :span="12">
              <el-form-item label="下次跟进">
                <el-date-picker
                  v-model="form.next_follow_at"
                  type="datetime"
                  value-format="YYYY-MM-DDTHH:mm:ss"
                  format="YYYY-MM-DD HH:mm"
                  placeholder="设置下次提醒时间"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="下一步计划">
                <el-input v-model="form.next_plan" placeholder="如：发COA/寄样/二次报价" />
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item label="补充商品">
            <InterestedProductPicker
              v-model="form.interested_products"
              placeholder="选填，点击选择本次新聊到的关注商品（自动同步到客户档案）"
            />
          </el-form-item>
          <div style="text-align: right">
            <el-button type="primary" :loading="submitting" @click="submitFollowUp">提交跟进记录</el-button>
          </div>
        </el-form>
      </div>

      <!-- 360° Timeline -->
      <div class="timeline-section">
        <div class="section-title">360° 客户互动时间轴（共 {{ events.length }} 条）</div>
        <el-empty v-if="!events.length" description="暂无跟进或业务动态" :image-size="64" />
        <el-timeline v-else>
          <el-timeline-item
            v-for="ev in events"
            :key="ev.id"
            :timestamp="formatDateTime(ev.timestamp)"
            :type="eventDotType(ev)"
            placement="top"
          >
            <div class="timeline-card">
              <div class="timeline-head">
                <div class="timeline-tags">
                  <el-tag v-if="ev.event_type === 'FOLLOW_UP'" size="small" type="primary">
                    {{ FOLLOW_TYPE_MAP[ev.follow_type || "OTHER"] || ev.follow_type }}
                  </el-tag>
                  <el-tag
                    v-if="ev.event_type === 'FOLLOW_UP' && ev.stage"
                    size="small"
                    :type="FOLLOW_STAGE_MAP[ev.stage]?.type || 'info'"
                    effect="plain"
                  >
                    {{ FOLLOW_STAGE_MAP[ev.stage]?.label || ev.stage }}
                  </el-tag>
                  <el-tag v-else-if="ev.event_type === 'SAMPLE'" size="small" type="warning">客户打样</el-tag>
                  <el-tag v-else-if="ev.event_type === 'ORDER'" size="small" type="success">成交订单</el-tag>
                  <el-tag v-else-if="ev.event_type === 'POOL'" size="small" type="info">公海流转</el-tag>
                  <span v-if="ev.operator_name" class="timeline-op">{{ ev.operator_name }}</span>
                </div>
                <el-button
                  v-if="ev.event_type === 'FOLLOW_UP' && ev.follow_up_id && canDeleteFollowUp"
                  link
                  type="danger"
                  size="small"
                  @click="removeFollowUp(ev.follow_up_id)"
                >
                  删除
                </el-button>
              </div>
              <div class="timeline-content">{{ ev.content }}</div>
              <div v-if="ev.next_follow_at || ev.next_plan" class="timeline-next">
                <span v-if="ev.next_follow_at">下次跟进：{{ formatDateTime(ev.next_follow_at) }}</span>
                <span v-if="ev.next_plan"> · 计划：{{ ev.next_plan }}</span>
              </div>
            </div>
          </el-timeline-item>
        </el-timeline>
      </div>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import InterestedProductPicker from "@/components/InterestedProductPicker.vue";
import { partnerApi } from "@/api/partner";
import { useAuthStore } from "@/stores/auth";
import type {
  Customer,
  CustomerFollowStage,
  CustomerTimelineEvent,
  FollowUpType,
} from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  cleanInterestedProductLabel,
  FOLLOW_STAGE_MAP,
  FOLLOW_TYPE_MAP,
  formatDateTime,
} from "@/utils/format";

const props = defineProps<{
  modelValue: boolean;
  customerId: number | null;
  customerName?: string;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", val: boolean): void;
  (e: "updated"): void;
}>();

const authStore = useAuthStore();

const loading = ref(false);
const submitting = ref(false);
const customerDetail = ref<Customer | null>(null);
const events = ref<CustomerTimelineEvent[]>([]);

const canWrite = computed(() => authStore.hasPerm("customer:write"));
const canDeleteFollowUp = computed(() => {
  const u = authStore.user;
  if (!u || !authStore.hasPerm("customer:write")) return false;
  if (u.is_super_admin || u.data_scope === "COMPANY") return true;
  return (u.roles || []).some((r) =>
    ["admin", "general_manager", "sales_manager"].includes(String(r).trim().toLowerCase()),
  );
});

const form = reactive<{
  follow_type: FollowUpType;
  stage: CustomerFollowStage;
  content: string;
  next_follow_at: string;
  next_plan: string;
  interested_products: string[];
}>({
  follow_type: "WECHAT",
  stage: "CONTACTING",
  content: "",
  next_follow_at: "",
  next_plan: "",
  interested_products: [],
});

function eventDotType(ev: CustomerTimelineEvent): "primary" | "success" | "warning" | "info" {
  if (ev.event_type === "ORDER") return "success";
  if (ev.event_type === "SAMPLE") return "warning";
  if (ev.event_type === "POOL") return "info";
  return "primary";
}

async function loadTimeline() {
  if (!props.customerId) return;
  loading.value = true;
  try {
    const res = await partnerApi.getCustomerTimeline(props.customerId);
    customerDetail.value = res.customer;
    events.value = res.events;
    form.stage = (res.customer.follow_stage as CustomerFollowStage) || "CONTACTING";
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.modelValue, props.customerId] as const,
  ([open, cid]) => {
    if (open && cid) {
      form.content = "";
      form.next_follow_at = "";
      form.next_plan = "";
      form.interested_products = [];
      loadTimeline();
    }
  },
  { immediate: true },
);

async function submitFollowUp() {
  if (!props.customerId) return;
  if (!form.content.trim()) {
    ElMessage.warning("请填写本次沟通纪要");
    return;
  }
  submitting.value = true;
  try {
    await partnerApi.createFollowUp(props.customerId, {
      follow_type: form.follow_type,
      stage: form.stage,
      content: form.content.trim(),
      next_follow_at: form.next_follow_at || null,
      next_plan: form.next_plan.trim(),
      interested_products: form.interested_products.length ? form.interested_products : undefined,
    });
    ElMessage.success("跟进记录已提交");
    form.content = "";
    form.next_follow_at = "";
    form.next_plan = "";
    form.interested_products = [];
    await loadTimeline();
    emit("updated");
  } catch {
    // Error toast handled by interceptor
  } finally {
    submitting.value = false;
  }
}

async function removeFollowUp(id: number) {
  if (!(await confirmAction("确认删除该条跟进记录？", "删除跟进记录"))) return;
  try {
    await partnerApi.deleteFollowUp(id);
    ElMessage.success("已删除");
    await loadTimeline();
    emit("updated");
  } catch {
    // Error toast handled by interceptor
  }
}
</script>

<style scoped>
.followup-drawer-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.customer-brief {
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--xc-surface-soft, #f8fafc);
  border: 1px solid var(--xc-border, #e5e7eb);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.brief-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.brief-name {
  font-weight: 600;
  font-size: 15px;
}
.brief-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--xc-text-muted);
}
.overdue-text {
  color: var(--xc-negative, #dc2626);
  font-weight: 600;
}
.brief-products {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12px;
}
.brief-label {
  color: var(--xc-text-muted);
}
.quick-form-card {
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid var(--xc-border, #e5e7eb);
}
.section-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 10px;
  color: var(--xc-text);
}
.timeline-card {
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--xc-surface-soft, #f8fafc);
  border: 1px solid var(--xc-border, #e5e7eb);
}
.timeline-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}
.timeline-tags {
  display: flex;
  align-items: center;
  gap: 6px;
}
.timeline-op {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.timeline-content {
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
}
.timeline-next {
  margin-top: 6px;
  font-size: 12px;
  color: var(--xc-text-muted);
}
</style>
