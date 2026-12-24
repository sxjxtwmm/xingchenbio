<template>
  <el-dialog
    :model-value="modelValue"
    title="应收调整（红冲 / 折让 / 坏账）"
    width="560px"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
    @closed="onClosed"
  >
    <el-alert
      v-if="idem.conflictNotice.value"
      type="warning"
      show-icon
      :closable="false"
      class="adjust-tip"
      :title="idem.conflictNotice.value"
    />
    <el-alert
      type="warning"
      :closable="false"
      show-icon
      class="adjust-tip"
      title="不退还现金，只冲减该订单尚未收回的赊销应收；已收现部分的减免请走“登记退款”。大额调整达到审批阈值时需经财务审批（finance:approve）后正式入账。"
    />

    <el-form ref="formRef" :model="form" :rules="rules" label-width="92px" @submit.prevent>
      <el-form-item label="关联订单" prop="order_id">
        <el-select
          v-model="form.order_id"
          filterable
          remote
          reserve-keyword
          :remote-method="(q: string) => debouncedSearch.trigger(q)"
          :loading="searching"
          placeholder="输入订单号或客户名搜索"
          style="width: 100%"
          @change="onOrderChange"
        >
          <el-option
            v-for="o in orderOptions"
            :key="o.id"
            :label="`${o.order_no}${o.customer_name ? ' · ' + o.customer_name : ''}`"
            :value="o.id"
          >
            <span class="mono">{{ o.order_no }}</span>
            <span class="opt-customer">{{ o.customer_name || "" }}</span>
            <span class="opt-amount">{{ formatMoney(o.pay_amount) }}</span>
          </el-option>
        </el-select>
      </el-form-item>

      <el-form-item v-if="selectedOrder" label="订单应收">
        <el-input :model-value="orderUnpaidHint || `${formatMoney(selectedOrder.pay_amount)}`" disabled />
      </el-form-item>

      <el-alert
        v-if="form.order_id && !loadingDetail && orderUnpaid <= 0"
        type="info"
        :closable="false"
        show-icon
        class="adjust-tip"
        title="该订单剩余未收赊销为 ¥0.00，无需应收调整；如需退还已收现金请使用「登记退款」。"
      />

      <el-form-item label="调整类型" prop="adjust_kind">
        <el-select v-model="form.adjust_kind" style="width: 100%">
          <el-option
            v-for="opt in RECEIVABLE_ADJUST_KIND_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
      </el-form-item>

      <el-form-item label="调整金额" prop="amount">
        <el-input-number
          v-model="form.amount"
          :min="0.01"
          :max="orderUnpaid > 0 ? orderUnpaid : undefined"
          :disabled="Boolean(form.order_id && !loadingDetail && orderUnpaid <= 0)"
          :precision="2"
          :step="100"
          style="width: 100%"
        />
      </el-form-item>

      <el-form-item label="调整原因" prop="reason">
        <el-input
          v-model="form.reason"
          type="textarea"
          :rows="3"
          maxlength="255"
          show-word-limit
          placeholder="如：批量到货折让 / 质量赔偿 / 尾款坏账核销"
        />
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button
        type="primary"
        :loading="submitting"
        :disabled="Boolean(form.order_id && !loadingDetail && orderUnpaid <= 0)"
        @click="submit"
      >
        确认调整
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { orderApi } from "@/api/order";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import type { OrderInfo } from "@/types/api";
import { formatMoney, RECEIVABLE_ADJUST_KIND_OPTIONS } from "@/utils/format";

const props = defineProps<{ modelValue: boolean }>();
const emit = defineEmits<{
  (e: "update:modelValue", v: boolean): void;
  (e: "saved"): void;
}>();

const searchLoader = useLatestAsync();
const detailLoader = useLatestAsync();
const idem = useIdempotencyToken("order_adjustment");

const formRef = ref<FormInstance>();
const orderOptions = ref<OrderInfo[]>([]);
const selectedOrder = ref<OrderInfo | null>(null);
const orderUnpaidHint = ref("");
const orderUnpaid = ref(0);
const searching = ref(false);
const loadingDetail = ref(false);
const submitting = ref(false);

const form = reactive({
  order_id: undefined as number | undefined,
  amount: 0,
  adjust_kind: "PRICE_DIFF",
  reason: "",
});

const rules: FormRules = {
  order_id: [{ required: true, message: "请选择关联订单", trigger: "change" }],
  adjust_kind: [{ required: true, message: "请选择调整类型", trigger: "change" }],
  amount: [{ required: true, type: "number", min: 0.01, message: "调整金额必须大于 0", trigger: "change" }],
  reason: [{ required: true, whitespace: true, message: "请填写调整原因", trigger: "blur" }],
};

async function searchOrders(keyword = "") {
  searching.value = true;
  const { seq, signal } = searchLoader.next();
  try {
    const res = await orderApi.list(
      { page: 1, page_size: 20, keyword: keyword.trim() || undefined },
      { silent: true, signal },
    );
    if (!searchLoader.isLatest(seq)) return;
    orderOptions.value = res.items.filter((o) => o.order_status !== "CANCELLED");
  } catch {
    if (searchLoader.isLatest(seq)) orderOptions.value = [];
  } finally {
    if (searchLoader.isLatest(seq)) searching.value = false;
  }
}

const debouncedSearch = useDebouncedFn((q: string) => {
  searchOrders(q);
}, 260);

async function onOrderChange(id: number | undefined) {
  detailLoader.cancel();
  selectedOrder.value = id ? orderOptions.value.find((o) => o.id === id) || null : null;
  orderUnpaidHint.value = "";
  orderUnpaid.value = 0;
  if (!id) return;
  loadingDetail.value = true;
  const { seq, signal } = detailLoader.next();
  try {
    const detail = await orderApi.get(id, { silent: true, signal });
    if (!detailLoader.isLatest(seq)) return;
    const totalPayable = Number(detail.pay_amount ?? 0);
    const unpaid = Math.max(Number(detail.unpaid_amount ?? 0), 0);
    orderUnpaid.value = unpaid;
    orderUnpaidHint.value = `订单总额 ${formatMoney(totalPayable)} · 剩余未收赊销 ${formatMoney(unpaid)}`;
    form.amount = unpaid > 0 ? unpaid : 0;
  } catch {
    // Handled silently
  } finally {
    if (detailLoader.isLatest(seq)) loadingDetail.value = false;
  }
}

function resetForm() {
  searchLoader.cancel();
  detailLoader.cancel();
  idem.reset("order_adjustment");
  formRef.value?.clearValidate();
  form.order_id = undefined;
  form.amount = 0;
  form.adjust_kind = "PRICE_DIFF";
  form.reason = "";
  selectedOrder.value = null;
  orderUnpaidHint.value = "";
  orderUnpaid.value = 0;
}

function onClosed() {
  resetForm();
}

async function submit() {
  const valid = await formRef.value?.validate().catch(() => false);
  if (!valid || !form.order_id) return;
  if (orderUnpaid.value <= 0) {
    ElMessage.warning("该订单无未收赊销余额可冲减");
    return;
  }
  if (form.amount > orderUnpaid.value + 0.0001) {
    ElMessage.warning(`调整金额不能超过剩余未收赊销 ${formatMoney(orderUnpaid.value)}`);
    return;
  }
  submitting.value = true;
  try {
    const key = await idem.ensure("order_adjustment").catch(() => "");
    const res = await orderApi.createAdjustment({
      order_id: form.order_id,
      amount: form.amount.toFixed(2),
      adjust_kind: form.adjust_kind,
      reason: form.reason.trim(),
      idempotency_key: key || undefined,
    });
    idem.reset("order_adjustment");
    if (res.status === "PENDING") {
      ElMessage.warning("应收调整金额达到审批阈值，已提交财务审批（审批通过后正式冲减应收）");
    } else {
      ElMessage.success("应收调整已入账");
    }
    emit("update:modelValue", false);
    emit("saved");
  } catch (err) {
    idem.handleSubmitError(err);
  } finally {
    submitting.value = false;
  }
}

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) {
      idem.reset("order_adjustment");
      idem.prefetch();
      searchOrders();
    }
  },
);
</script>

<style scoped>
.adjust-tip {
  margin-bottom: 14px;
}
.opt-customer {
  margin-left: 8px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.opt-amount {
  float: right;
  color: var(--el-color-danger);
  font-size: 12px;
}
.mono {
  font-family: var(--el-font-family-mono, monospace);
}
</style>
