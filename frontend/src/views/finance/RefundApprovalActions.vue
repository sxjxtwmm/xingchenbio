<template>
  <div class="refund-approval-actions">
    <template v-if="refund.status === 'PENDING'">
      <template v-if="canApprove">
        <el-button link type="success" size="small" :loading="loading" @click="onApprove">
          通过
        </el-button>
        <el-button link type="danger" size="small" :loading="loading" @click="onReject">
          驳回
        </el-button>
      </template>
      <span v-else class="muted">待审批</span>
    </template>
    <el-tooltip
      v-else-if="refund.reviewed_at || refund.review_remark"
      :content="reviewTooltip"
      placement="top"
    >
      <el-tag size="small" :type="refund.status === 'REJECTED' ? 'danger' : 'info'">
        {{ refund.status === "REJECTED" ? "驳回记录" : "已审批" }}
      </el-tag>
    </el-tooltip>
    <span v-else class="muted">-</span>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { orderApi } from "@/api/order";
import { getErrorStatus } from "@/composables/useIdempotencyToken";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { Refund } from "@/types/api";
import { formatDateTime, formatMoney } from "@/utils/format";

const props = defineProps<{ refund: Refund }>();
const emit = defineEmits<{ (e: "done"): void }>();

const appStore = useAppStore();
const authStore = useAuthStore();
const canApprove = computed(() => authStore.hasPerm("finance:approve"));
const isCreditMemo = computed(
  () => (props.refund.refund_method || "").toLowerCase() === "credit_memo",
);
const kindLabel = computed(() => (isCreditMemo.value ? "月结应收冲减" : "现金退款"));

const loading = ref(false);

const reviewTooltip = computed(() => {
  const parts: string[] = [];
  if (props.refund.reviewed_by) {
    parts.push(`审批人：${appStore.employeeName(props.refund.reviewed_by)}`);
  }
  if (props.refund.reviewed_at) {
    parts.push(`时间：${formatDateTime(props.refund.reviewed_at)}`);
  }
  if (props.refund.review_remark) {
    parts.push(`意见：${props.refund.review_remark}`);
  }
  return parts.join(" · ") || "已审批";
});

async function onApprove() {
  const summary = `单号 ${props.refund.refund_no}（订单 ${props.refund.order_no || `#${props.refund.order_id}`}），${kindLabel.value} ${formatMoney(props.refund.refund_amount)}。通过后将正式入账，确认审批通过？`;
  let remark = "";
  try {
    const res = await ElMessageBox.prompt(summary, `审批通过 · ${kindLabel.value}`, {
      confirmButtonText: "通过并入账",
      cancelButtonText: "取消",
      inputType: "text",
      inputPlaceholder: "审批意见（选填，最多255字）",
      inputValue: "",
      inputValidator: (v: string) =>
        (v || "").trim().length <= 255 ? true : "审批意见最多 255 个字符",
    });
    remark = (res.value || "").trim();
  } catch {
    return;
  }
  loading.value = true;
  try {
    await orderApi.approveRefund(props.refund.id, remark);
    ElMessage.success("已审批通过并入账");
    emit("done");
  } catch (err) {
    const st = getErrorStatus(err);
    if (st === 400 || st === 409) {
      // Another reviewer already transitioned this record -> refresh list
      emit("done");
    }
  } finally {
    loading.value = false;
  }
}

async function onReject() {
  const summary = `单号 ${props.refund.refund_no}（${kindLabel.value} ${formatMoney(props.refund.refund_amount)}）。请填写驳回原因（必填），驳回后不产生入账。`;
  let reason = "";
  try {
    const res = await ElMessageBox.prompt(summary, `驳回 · ${kindLabel.value}`, {
      confirmButtonText: "确认驳回",
      cancelButtonText: "取消",
      inputType: "textarea",
      inputPlaceholder: "如：凭证不足 / 金额不符，请补充后重新提交",
      inputValidator: (v: string) => {
        const clean = (v || "").trim();
        if (!clean) return "驳回原因不能为空";
        if (clean.length > 255) return "驳回原因最多 255 个字符";
        return true;
      },
    });
    reason = (res.value || "").trim();
  } catch {
    return;
  }
  loading.value = true;
  try {
    await orderApi.rejectRefund(props.refund.id, reason);
    ElMessage.success("已驳回");
    emit("done");
  } catch (err) {
    const st = getErrorStatus(err);
    if (st === 400 || st === 409) {
      emit("done");
    }
  } finally {
    loading.value = false;
  }
}
</script>

<style scoped>
.refund-approval-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.muted {
  color: var(--el-text-color-placeholder);
}
</style>
