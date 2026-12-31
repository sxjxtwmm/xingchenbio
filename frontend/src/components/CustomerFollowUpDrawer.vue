<template>
  <el-drawer
    :model-value="modelValue"
    :title="`客户跟进 360° - ${customerDetail?.customer_name || customerName || ''}`"
    size="min(680px, 100vw)"
    destroy-on-close
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="followup-drawer-body">
      <div v-if="customerDetail" class="customer-brief">
        <div class="brief-top">
          <div class="brief-identity">
            <span class="brief-name">{{ customerDetail.customer_name }}</span>
            <el-tag
              :type="FOLLOW_STAGE_MAP[customerDetail.follow_stage || 'LEAD']?.type || 'info'"
              size="small"
            >
              {{ FOLLOW_STAGE_MAP[customerDetail.follow_stage || 'LEAD']?.label || '新线索' }}
            </el-tag>
            <el-tag
              v-if="customerDetail.is_public_pool === 1 || customerDetail.customer_type === 3"
              type="success"
              size="small"
            >
              公海客户
            </el-tag>
            <el-tag v-else type="info" size="small" effect="plain">
              {{ customerDetail.owner_shop_name || "未指定店铺" }}
            </el-tag>
            <el-tag
              v-if="customerDetail.is_pool_risk"
              type="danger"
              size="small"
              effect="plain"
            >
              沉睡 {{ customerDetail.stale_days }} 天 · 掉保预警
            </el-tag>
          </div>
          <div v-if="customerDetail.is_public_pool !== 1" class="brief-quick-actions">
            <el-button
              v-if="authStore.canWriteSalesContracts"
              size="small"
              type="primary"
              plain
              @click="goCreateContract"
            >
              做合同
            </el-button>
            <el-button
              v-if="authStore.hasPerm('fulfillment:sample')"
              size="small"
              plain
              @click="goCreateSample"
            >
              去打样
            </el-button>
            <el-button
              v-if="authStore.hasPerm('order:write')"
              size="small"
              type="primary"
              plain
              @click="goCreateOrder"
            >
              去建单
            </el-button>
          </div>
        </div>

        <div class="brief-meta">
          <span>
            主联系人：{{ customerDetail.contact_person || "-" }}
            <template v-if="customerDetail.phone">（{{ customerDetail.phone }}）</template>
          </span>
          <span v-if="customerDetail.expected_amount" class="num-text">
            意向金额：<strong>{{ formatMoney(customerDetail.expected_amount) }}</strong>
          </span>
          <span v-if="customerDetail.next_follow_at" :class="{ 'overdue-text': customerDetail.is_follow_overdue }">
            下次跟进：{{ formatDateTime(customerDetail.next_follow_at) }}
            <template v-if="customerDetail.is_follow_overdue">
              （逾期 {{ customerDetail.follow_overdue_days }} 天）
            </template>
          </span>
        </div>

        <div class="finance-strip">
          <span class="finance-item">
            结算：{{ customerDetail.settlement_type === "MONTHLY" ? `月结（次月${customerDetail.monthly_due_day || 15}日）` : "现结" }}
          </span>
          <span class="finance-item num-text">
            未收欠款：<strong>{{ formatMoney(customerDetail.unpaid_amount || 0) }}</strong>
          </span>
          <span
            v-if="Number(customerDetail.overdue_amount || 0) > 0"
            class="finance-item overdue-text num-text"
          >
            逾期欠款：{{ formatMoney(customerDetail.overdue_amount) }}（{{ customerDetail.overdue_count || 0 }} 笔）
          </span>
          <span v-if="customerDetail.available_credit !== null && customerDetail.available_credit !== undefined" class="finance-item num-text">
            可用授信：{{ formatMoney(customerDetail.available_credit) }}
          </span>
        </div>

        <div v-if="customerDetail.contacts?.length" class="brief-contacts">
          <span class="brief-label">客户联系人：</span>
          <span
            v-for="ct in customerDetail.contacts"
            :key="ct.id"
            class="contact-chip"
          >
            {{ ct.contact_name }}<template v-if="ct.position"> · {{ ct.position }}</template>
            <template v-if="ct.contact_phone"> {{ ct.contact_phone }}</template>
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

      <div v-if="canWrite" class="quick-form-card">
        <div class="form-header-row">
          <span class="section-title">{{ editingFollowUpId ? "编辑跟进记录" : "新增跟进记录" }}</span>
          <el-button
            v-if="editingFollowUpId"
            link
            type="info"
            size="small"
            @click="cancelEdit"
          >
            取消编辑
          </el-button>
        </div>

        <div v-if="!editingFollowUpId" class="template-row">
          <span class="template-label">快捷模板：</span>
          <el-button
            v-for="tpl in FOLLOW_TEMPLATES"
            :key="tpl.key"
            size="small"
            plain
            @click="applyTemplate(tpl)"
          >
            {{ tpl.label }}
          </el-button>
        </div>

        <el-form :model="form" label-width="82px" size="small">
          <el-row :gutter="10">
            <el-col :xs="24" :sm="12">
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
            <el-col :xs="24" :sm="12">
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

          <el-row :gutter="10">
            <el-col :xs="24" :sm="12">
              <el-form-item label="对接联系人">
                <el-select
                  v-model="form.contact_id"
                  clearable
                  placeholder="选填，关联具体联系人"
                  style="width: 100%"
                >
                  <el-option
                    v-for="ct in customerDetail?.contacts || []"
                    :key="ct.id"
                    :label="ct.position ? `${ct.contact_name}（${ct.position}）` : ct.contact_name"
                    :value="ct.id"
                  />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12">
              <el-form-item label="意向金额">
                <el-input-number
                  v-model="form.expected_amount"
                  :min="0"
                  :precision="2"
                  :step="500"
                  controls-position="right"
                  placeholder="预计成交/报价金额"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
          </el-row>

          <el-form-item v-if="form.stage === 'LOST'" label="流失原因">
            <el-select
              v-model="form.lost_reason"
              clearable
              placeholder="选择暂缓/流失原因便于复盘"
              style="width: 100%"
            >
              <el-option
                v-for="(label, val) in FOLLOW_LOST_REASON_MAP"
                :key="val"
                :label="label"
                :value="val"
              />
            </el-select>
          </el-form-item>

          <el-form-item label="沟通纪要" required>
            <el-input
              v-model="form.content"
              type="textarea"
              :rows="3"
              maxlength="2000"
              show-word-limit
              placeholder="记录本次沟通重点：需求规格/纯度、报价反馈、样品进度或异议点"
            />
          </el-form-item>

          <el-row :gutter="10">
            <el-col :xs="24" :sm="12">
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
            <el-col :xs="24" :sm="12">
              <el-form-item label="下一步计划">
                <el-input v-model="form.next_plan" placeholder="如：发COA/寄样/二次报价" />
              </el-form-item>
            </el-col>
          </el-row>

          <div class="shortcut-row">
            <span class="template-label">快捷提醒：</span>
            <el-button size="small" text bg @click="setNextFollowShortcut(1)">明天 10:00</el-button>
            <el-button size="small" text bg @click="setNextFollowShortcut(3)">3天后</el-button>
            <el-button size="small" text bg @click="setNextFollowShortcut(7)">7天后</el-button>
            <el-button size="small" text bg @click="setNextMondayShortcut">下周一</el-button>
            <el-button v-if="form.next_follow_at" size="small" link type="info" @click="form.next_follow_at = ''">
              清空
            </el-button>
          </div>

          <el-form-item v-if="!editingFollowUpId" label="补充商品">
            <InterestedProductPicker
              v-model="form.interested_products"
              placeholder="选填，选择本次新聊到的关注商品（同步至客户档案）"
            />
          </el-form-item>

          <div class="form-footer-actions">
            <el-button v-if="editingFollowUpId" size="small" @click="cancelEdit">取消</el-button>
            <el-button type="primary" size="small" :loading="submitting" @click="submitFollowUp">
              {{ editingFollowUpId ? "保存修改" : "提交跟进记录" }}
            </el-button>
          </div>
        </el-form>
      </div>

      <div class="timeline-section">
        <div class="timeline-header">
          <span class="section-title" style="margin-bottom: 0">
            360° 客户互动时间轴（{{ events.length }} 条）
          </span>
          <el-radio-group v-model="timelineFilter" size="small" @change="loadTimeline">
            <el-radio-button value="ALL">全部</el-radio-button>
            <el-radio-button value="FOLLOW_UP">跟进</el-radio-button>
            <el-radio-button value="TRADE">合同/订单/打样</el-radio-button>
            <el-radio-button value="FULFILLMENT">发/退货</el-radio-button>
            <el-radio-button value="FINANCE">收/退款</el-radio-button>
          </el-radio-group>
        </div>

        <el-empty v-if="!events.length" description="暂无匹配互动记录" :image-size="60" />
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
                  <el-tag v-else-if="ev.event_type === 'CONTRACT'" size="small" type="primary">销售合同</el-tag>
                  <el-tag
                    v-if="ev.event_type === 'CONTRACT' && ev.status"
                    size="small"
                    :type="CONTRACT_STATUS_MAP[ev.status]?.type || 'info'"
                    effect="plain"
                  >
                    {{ CONTRACT_STATUS_MAP[ev.status]?.label || ev.status }}
                  </el-tag>
                  <el-tag v-else-if="ev.event_type === 'ORDER'" size="small" type="success">成交订单</el-tag>
                  <el-tag v-else-if="ev.event_type === 'DELIVERY'" size="small" type="primary" effect="plain">发货记录</el-tag>
                  <el-tag v-else-if="ev.event_type === 'RETURN'" size="small" type="danger" effect="plain">销售退货</el-tag>
                  <el-tag v-else-if="ev.event_type === 'PAYMENT'" size="small" type="success" effect="plain">回款收款</el-tag>
                  <el-tag v-else-if="ev.event_type === 'REFUND'" size="small" type="danger" effect="plain">退款/冲减</el-tag>
                  <el-tag v-else-if="ev.event_type === 'POOL'" size="small" type="info">公海流转</el-tag>

                  <span v-if="ev.operator_name" class="timeline-op">{{ ev.operator_name }}</span>
                  <span v-if="ev.contact_name" class="timeline-op">
                    · 联系人 {{ ev.contact_name }}<template v-if="ev.contact_position">({{ ev.contact_position }})</template>
                  </span>
                  <span v-if="ev.expected_amount" class="timeline-amount num-text">
                    {{ formatMoney(ev.expected_amount) }}
                  </span>
                  <span v-else-if="ev.event_type === 'CONTRACT' && ev.total_amount" class="timeline-amount num-text">
                    {{ formatMoney(ev.total_amount) }}
                  </span>
                  <el-tag
                    v-if="ev.lost_reason"
                    size="small"
                    type="danger"
                    effect="plain"
                  >
                    {{ FOLLOW_LOST_REASON_MAP[ev.lost_reason] || ev.lost_reason }}
                  </el-tag>
                </div>

                <div class="timeline-actions">
                  <el-button
                    v-if="ev.contract_id && ev.event_type === 'CONTRACT'"
                    link
                    type="primary"
                    size="small"
                    @click="openLinkedContract(ev.contract_id)"
                  >
                    看合同
                  </el-button>
                  <el-button
                    v-if="ev.order_id && (ev.event_type === 'ORDER' || ev.event_type === 'DELIVERY' || ev.event_type === 'RETURN' || ev.event_type === 'PAYMENT' || ev.event_type === 'REFUND')"
                    link
                    type="primary"
                    size="small"
                    @click="openLinkedOrder(ev.order_id)"
                  >
                    看订单
                  </el-button>
                  <el-button
                    v-if="ev.sample_id && ev.event_type === 'SAMPLE'"
                    link
                    type="primary"
                    size="small"
                    @click="openLinkedSample(ev.sample_id)"
                  >
                    看打样
                  </el-button>
                  <el-button
                    v-if="ev.event_type === 'FOLLOW_UP' && ev.follow_up_id && canEditEvent(ev)"
                    link
                    type="primary"
                    size="small"
                    @click="startEditFollowUp(ev)"
                  >
                    编辑
                  </el-button>
                  <el-button
                    v-if="ev.event_type === 'FOLLOW_UP' && ev.follow_up_id && canManageFollowUps"
                    link
                    type="warning"
                    size="small"
                    @click="openCommentDialog(ev)"
                  >
                    {{ ev.manager_comment ? "改点评" : "点评" }}
                  </el-button>
                  <el-button
                    v-if="ev.event_type === 'FOLLOW_UP' && ev.follow_up_id && canManageFollowUps"
                    link
                    type="danger"
                    size="small"
                    @click="removeFollowUp(ev.follow_up_id)"
                  >
                    删除
                  </el-button>
                </div>
              </div>

              <div class="timeline-content">{{ ev.content }}</div>

              <div v-if="ev.next_follow_at || ev.next_plan" class="timeline-next">
                <span v-if="ev.next_follow_at">下次跟进：{{ formatDateTime(ev.next_follow_at) }}</span>
                <span v-if="ev.next_plan"> · 计划：{{ ev.next_plan }}</span>
              </div>

              <div v-if="ev.manager_comment" class="manager-comment-box">
                <span class="manager-comment-label">
                  主管点评（{{ ev.commented_by_name || "主管" }}
                  <template v-if="ev.commented_at"> · {{ formatDateTime(ev.commented_at) }}</template>）：
                </span>
                <span>{{ ev.manager_comment }}</span>
              </div>
            </div>
          </el-timeline-item>
        </el-timeline>
      </div>
    </div>

    <el-dialog v-model="commentDialogOpen" title="主管跟进点评" width="440px" append-to-body>
      <el-input
        v-model="commentDraft"
        type="textarea"
        :rows="3"
        maxlength="500"
        show-word-limit
        placeholder="输入指导意见、价格策略建议或重点盯办说明"
      />
      <template #footer>
        <el-button @click="commentDialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="commentSaving" @click="submitComment">保存点评</el-button>
      </template>
    </el-dialog>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import InterestedProductPicker from "@/components/InterestedProductPicker.vue";
import { partnerApi } from "@/api/partner";
import { useAuthStore } from "@/stores/auth";
import type {
  Customer,
  CustomerFollowStage,
  CustomerTimelineEvent,
  FollowUpLostReason,
  FollowUpType,
} from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  cleanInterestedProductLabel,
  CONTRACT_STATUS_MAP,
  FOLLOW_LOST_REASON_MAP,
  FOLLOW_STAGE_MAP,
  FOLLOW_TYPE_MAP,
  formatDateTime,
  formatMoney,
} from "@/utils/format";

interface FollowUpTemplate {
  key: string;
  label: string;
  follow_type: FollowUpType;
  stage: CustomerFollowStage;
  content: string;
  next_plan: string;
  daysLater: number;
}

const FOLLOW_TEMPLATES: FollowUpTemplate[] = [
  {
    key: "quote_coa",
    label: "报价/发COA",
    follow_type: "QUOTE",
    stage: "QUOTED",
    content: "已发送目标规格报价单及对应批次 COA 检测报告，等待客户研发与采购评估。",
    next_plan: "跟进报价反馈与试样意向",
    daysLater: 3,
  },
  {
    key: "sample_sent",
    label: "寄样跟进",
    follow_type: "SAMPLE",
    stage: "SAMPLING",
    content: "已确认客户寄样规格与收件信息，安排仓库寄样供研发小试。",
    next_plan: "确认样品签收并跟踪小试结果",
    daysLater: 5,
  },
  {
    key: "sample_feedback",
    label: "试样反馈",
    follow_type: "WECHAT",
    stage: "NEGOTIATING",
    content: "回访客户样品检测进展，核对含量/目数/色泽表现并洽谈批量采购价格与交期。",
    next_plan: "敲定首批合同数量与付款方式",
    daysLater: 2,
  },
  {
    key: "payment",
    label: "月结催款",
    follow_type: "PAYMENT",
    stage: "WON",
    content: "已发送月结对账单并核对回款计划，提醒按约定账期安排公户付款。",
    next_plan: "核对银行回款水单并销账",
    daysLater: 3,
  },
  {
    key: "repurchase",
    label: "复购回访",
    follow_type: "PHONE",
    stage: "CONTACTING",
    content: "回访上批原料使用情况与当前库存消耗进度，询问下一周期补货计划。",
    next_plan: "更新行情报价并推进复购订单",
    daysLater: 7,
  },
];

const props = defineProps<{
  modelValue: boolean;
  customerId: number | null;
  customerName?: string;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", val: boolean): void;
  (e: "updated"): void;
}>();

const router = useRouter();
const authStore = useAuthStore();

const loading = ref(false);
const submitting = ref(false);
const customerDetail = ref<Customer | null>(null);
const events = ref<CustomerTimelineEvent[]>([]);
const timelineFilter = ref<"ALL" | "FOLLOW_UP" | "TRADE" | "FULFILLMENT" | "FINANCE">("ALL");
const editingFollowUpId = ref<number | null>(null);

const commentDialogOpen = ref(false);
const commentTargetId = ref<number | null>(null);
const commentDraft = ref("");
const commentSaving = ref(false);

const canWrite = computed(() => authStore.hasPerm("customer:write"));
const canManageFollowUps = computed(
  () => authStore.hasPerm("customer:write") && authStore.canViewAllFollowUps,
);

function canEditEvent(ev: CustomerTimelineEvent): boolean {
  if (!authStore.hasPerm("customer:write")) return false;
  if (authStore.canViewAllFollowUps) return true;
  const myEmpId = authStore.user?.employee_id;
  return Boolean(myEmpId && ev.employee_id && Number(ev.employee_id) === Number(myEmpId));
}

const form = reactive<{
  follow_type: FollowUpType;
  stage: CustomerFollowStage;
  contact_id: number | undefined;
  expected_amount: number | undefined;
  lost_reason: FollowUpLostReason | undefined;
  content: string;
  next_follow_at: string;
  next_plan: string;
  interested_products: string[];
}>({
  follow_type: "WECHAT",
  stage: "CONTACTING",
  contact_id: undefined,
  expected_amount: undefined,
  lost_reason: undefined,
  content: "",
  next_follow_at: "",
  next_plan: "",
  interested_products: [],
});

function formatLocalIso(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:00`;
}

function setNextFollowShortcut(days: number) {
  const d = new Date();
  d.setDate(d.getDate() + days);
  d.setHours(10, 0, 0, 0);
  form.next_follow_at = formatLocalIso(d);
}

function setNextMondayShortcut() {
  const d = new Date();
  const day = d.getDay();
  const diff = day === 0 ? 1 : 8 - day;
  d.setDate(d.getDate() + diff);
  d.setHours(10, 0, 0, 0);
  form.next_follow_at = formatLocalIso(d);
}

function applyTemplate(tpl: FollowUpTemplate) {
  form.follow_type = tpl.follow_type;
  form.stage = tpl.stage;
  form.content = tpl.content;
  form.next_plan = tpl.next_plan;
  setNextFollowShortcut(tpl.daysLater);
}

function eventDotType(ev: CustomerTimelineEvent): "primary" | "success" | "warning" | "danger" | "info" {
  if (ev.event_type === "ORDER" || ev.event_type === "PAYMENT") return "success";
  if (ev.event_type === "CONTRACT") return ev.status === "VOIDED" ? "danger" : "primary";
  if (ev.event_type === "SAMPLE") return "warning";
  if (ev.event_type === "RETURN" || ev.event_type === "REFUND") return "danger";
  if (ev.event_type === "POOL") return "info";
  return "primary";
}

function resetForm(stage?: CustomerFollowStage) {
  editingFollowUpId.value = null;
  form.follow_type = "WECHAT";
  form.stage = stage || ((customerDetail.value?.follow_stage as CustomerFollowStage) || "CONTACTING");
  form.contact_id = undefined;
  form.expected_amount = customerDetail.value?.expected_amount
    ? Number(customerDetail.value.expected_amount)
    : undefined;
  form.lost_reason = undefined;
  form.content = "";
  form.next_follow_at = "";
  form.next_plan = "";
  form.interested_products = [];
}

async function loadTimeline() {
  if (!props.customerId) return;
  loading.value = true;
  try {
    const res = await partnerApi.getCustomerTimeline(props.customerId, {
      event_type: timelineFilter.value,
    });
    customerDetail.value = res.customer;
    events.value = res.events;
    if (!editingFollowUpId.value) {
      form.stage = (res.customer.follow_stage as CustomerFollowStage) || "CONTACTING";
      if (form.expected_amount === undefined && res.customer.expected_amount) {
        form.expected_amount = Number(res.customer.expected_amount);
      }
    }
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.modelValue, props.customerId] as const,
  ([open, cid]) => {
    if (open && cid) {
      timelineFilter.value = "ALL";
      resetForm("CONTACTING");
      loadTimeline();
    }
  },
  { immediate: true },
);

function startEditFollowUp(ev: CustomerTimelineEvent) {
  if (!ev.follow_up_id) return;
  editingFollowUpId.value = ev.follow_up_id;
  form.follow_type = ev.follow_type || "WECHAT";
  form.stage = ev.stage || "CONTACTING";
  form.contact_id = ev.contact_id ?? undefined;
  form.expected_amount = ev.expected_amount ? Number(ev.expected_amount) : undefined;
  form.lost_reason = (ev.lost_reason as FollowUpLostReason) || undefined;
  form.content = ev.content || "";
  form.next_follow_at = ev.next_follow_at ? ev.next_follow_at.slice(0, 19) : "";
  form.next_plan = ev.next_plan || "";
  form.interested_products = [];
}

function cancelEdit() {
  resetForm();
}

async function submitFollowUp() {
  if (!props.customerId) return;
  if (!form.content.trim()) {
    ElMessage.warning("请填写本次沟通纪要");
    return;
  }
  submitting.value = true;
  try {
    if (editingFollowUpId.value) {
      await partnerApi.updateFollowUp(editingFollowUpId.value, {
        follow_type: form.follow_type,
        stage: form.stage,
        contact_id: form.contact_id ?? 0,
        expected_amount: form.expected_amount ?? null,
        lost_reason: form.stage === "LOST" ? (form.lost_reason ?? null) : null,
        content: form.content.trim(),
        next_follow_at: form.next_follow_at || null,
        next_plan: form.next_plan.trim(),
      });
      ElMessage.success("跟进记录已更新");
    } else {
      await partnerApi.createFollowUp(props.customerId, {
        follow_type: form.follow_type,
        stage: form.stage,
        contact_id: form.contact_id ?? null,
        expected_amount: form.expected_amount ?? null,
        lost_reason: form.stage === "LOST" ? (form.lost_reason ?? null) : null,
        content: form.content.trim(),
        next_follow_at: form.next_follow_at || null,
        next_plan: form.next_plan.trim(),
        interested_products: form.interested_products.length ? form.interested_products : undefined,
      });
      ElMessage.success("跟进记录已提交");
    }
    resetForm(form.stage);
    await loadTimeline();
    emit("updated");
  } catch {
    // Error toast handled by interceptor
  } finally {
    submitting.value = false;
  }
}

function openCommentDialog(ev: CustomerTimelineEvent) {
  if (!ev.follow_up_id) return;
  commentTargetId.value = ev.follow_up_id;
  commentDraft.value = ev.manager_comment || "";
  commentDialogOpen.value = true;
}

async function submitComment() {
  if (!commentTargetId.value) return;
  if (!commentDraft.value.trim()) {
    ElMessage.warning("请输入主管点评内容");
    return;
  }
  commentSaving.value = true;
  try {
    await partnerApi.commentFollowUp(commentTargetId.value, commentDraft.value.trim());
    ElMessage.success("主管点评已保存");
    commentDialogOpen.value = false;
    await loadTimeline();
    emit("updated");
  } catch {
    // Error toast handled by interceptor
  } finally {
    commentSaving.value = false;
  }
}

async function removeFollowUp(id: number) {
  if (!(await confirmAction("确认删除该条跟进记录？", "删除跟进记录"))) return;
  try {
    await partnerApi.deleteFollowUp(id);
    ElMessage.success("已删除");
    if (editingFollowUpId.value === id) resetForm();
    await loadTimeline();
    emit("updated");
  } catch {
    // Error toast handled by interceptor
  }
}

function goCreateContract() {
  if (!props.customerId) return;
  emit("update:modelValue", false);
  router.push({
    path: "/contracts/editor",
    query: { direction: "SALES", customer_id: String(props.customerId) },
  });
}

function goCreateSample() {
  if (!props.customerId) return;
  emit("update:modelValue", false);
  router.push({ path: "/samples", query: { action: "create", customer_id: String(props.customerId) } });
}

function goCreateOrder() {
  if (!props.customerId) return;
  emit("update:modelValue", false);
  router.push({ path: "/orders", query: { action: "create", customer_id: String(props.customerId) } });
}

function openLinkedContract(contractId: number) {
  emit("update:modelValue", false);
  router.push({ path: "/contracts", query: { contract_id: String(contractId) } });
}

function openLinkedOrder(orderId: number) {
  emit("update:modelValue", false);
  router.push({ path: "/orders", query: { order_id: String(orderId) } });
}

function openLinkedSample(sampleId: number) {
  emit("update:modelValue", false);
  router.push({ path: "/samples", query: { sample_id: String(sampleId) } });
}
</script>

<style scoped>
.followup-drawer-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.customer-brief {
  padding: 14px 16px;
  border-radius: 10px;
  background: var(--xc-surface-muted);
  border: 1px solid var(--xc-border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.brief-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.brief-identity {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.brief-quick-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
.brief-name {
  font-weight: 600;
  font-size: 15px;
  color: var(--xc-text);
}
.brief-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: var(--xc-text-muted);
}
.finance-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--xc-card-bg);
  border: 1px solid var(--xc-border);
  font-size: 12px;
  color: var(--xc-text-secondary);
}
.finance-item strong {
  color: var(--xc-text);
  font-weight: 600;
}
.overdue-text {
  color: var(--xc-negative, #dc2626);
  font-weight: 600;
}
.num-text {
  font-variant-numeric: tabular-nums;
}
.brief-contacts,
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
.contact-chip {
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--xc-card-bg);
  border: 1px solid var(--xc-border);
  color: var(--xc-text-secondary);
}
.quick-form-card {
  padding: 14px 16px;
  border-radius: 10px;
  background: var(--xc-card-bg);
  border: 1px solid var(--xc-border);
}
.form-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.template-row,
.shortcut-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.template-label {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.form-footer-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.section-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}
.timeline-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}
.timeline-card {
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--xc-surface-muted);
  border: 1px solid var(--xc-border);
}
.timeline-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}
.timeline-tags {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.timeline-actions {
  display: flex;
  align-items: center;
  flex-shrink: 0;
  gap: 4px;
}
.timeline-op {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.timeline-amount {
  font-size: 12px;
  font-weight: 600;
  color: var(--xc-primary);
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
.manager-comment-box {
  margin-top: 8px;
  padding: 6px 10px;
  border-radius: 6px;
  border-left: 3px solid var(--xc-primary);
  background: var(--xc-card-bg);
  font-size: 12px;
  line-height: 1.5;
  color: var(--xc-text);
}
.manager-comment-label {
  font-weight: 600;
  color: var(--xc-primary);
}
</style>
