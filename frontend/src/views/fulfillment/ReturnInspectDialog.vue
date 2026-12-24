<template>
  <el-dialog
    :model-value="modelValue"
    title="收货质检与入库处置"
    width="900px"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
    @closed="onClosed"
  >
    <div v-loading="loading">
      <el-alert
        v-if="loadError"
        type="error"
        :closable="false"
        show-icon
        :title="loadError"
      />

      <template v-else-if="returnNote">
        <el-alert
          type="info"
          :closable="false"
          show-icon
          class="inspect-tip"
          title="按实际质检结果把每个自仓退货行拆分为良品 / 隔离 / 报废；三段数量合计必须等于申请退货数量。良品回库，次品进隔离批次，报废不回可用库存。"
        />

        <div class="meta-line">
          <span>退货单号：<b>{{ returnNote.return_no }}</b></span>
          <span>原订单：{{ returnNote.order_no || `#${returnNote.order_id}` }}</span>
          <span>客户：{{ returnNote.customer_name || "-" }}</span>
        </div>

        <template v-if="physicalLines.length">
          <el-table :data="rows" border size="small">
            <el-table-column label="自仓退货商品" min-width="200">
              <template #default="{ row }">
                <div>{{ row.product_name || `退货明细 #${row.return_item_id}` }}</div>
                <div class="sub-text">
                  <span v-if="row.sku_code">{{ row.sku_code }}</span>
                  <span v-if="row.batch_no"> · 批次 {{ row.batch_no }}</span>
                  <span v-if="!row.sku_code && !row.batch_no">
                    订单明细 #{{ row.order_item_id }}<span v-if="row.batch_id"> · 批次 #{{ row.batch_id }}</span>
                  </span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="退货量" width="110" align="right">
              <template #default="{ row }">
                {{ formatQtyNumber(row.expected) }}<span class="unit">{{ row.unit ? ` ${row.unit}` : "" }}</span>
              </template>
            </el-table-column>
            <el-table-column label="良品回库" width="140" align="center">
              <template #default="{ row }">
                <el-input-number v-model="row.good" :min="0" :precision="4" :value-on-clear="0" :controls="false" size="small" style="width: 110px" />
              </template>
            </el-table-column>
            <el-table-column label="次品隔离" width="140" align="center">
              <template #default="{ row }">
                <el-input-number v-model="row.defect" :min="0" :precision="4" :value-on-clear="0" :controls="false" size="small" style="width: 110px" />
              </template>
            </el-table-column>
            <el-table-column label="报废" width="130" align="center">
              <template #default="{ row }">
                <el-input-number v-model="row.scrap" :min="0" :precision="4" :value-on-clear="0" :controls="false" size="small" style="width: 100px" />
              </template>
            </el-table-column>
            <el-table-column label="合计校验" width="120" align="center">
              <template #default="{ row }">
                <el-tag :type="isBalanced(row) ? 'success' : 'danger'" size="small">
                  {{ formatQtyNumber(total(row)) }} / {{ formatQtyNumber(row.expected) }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>

          <el-alert
            v-if="dropShipLines.length"
            type="warning"
            :closable="false"
            show-icon
            style="margin-top: 10px"
          >
            <template #title>
              本退货单另含 {{ dropShipLines.length }} 条供应商代发退货明细（无自仓出库批次，提交时自动核验不回补自仓库存）：
            </template>
            <div style="font-size: 12px; margin-top: 4px">
              <div v-for="dl in dropShipLines" :key="dl.id">
                • {{ dl.product_name || dl.sku_code || `退货明细 #${dl.id}` }}：{{ formatQtyNumber(dl.return_qty) }} {{ dl.unit || "" }}
              </div>
            </div>
          </el-alert>

          <el-form label-width="84px" class="remark-form">
            <el-form-item label="质检备注">
              <el-input
                v-model="remark"
                type="textarea"
                :rows="2"
                maxlength="500"
                placeholder="选填，如：外箱破损 2 件、内容物完好；次品原因等"
              />
            </el-form-item>
          </el-form>
        </template>

        <template v-else-if="isRefundOnly">
          <el-alert
            type="info"
            :closable="false"
            show-icon
            title="该退货单为「仅退款不退货」，无实物签收/质检入库环节，请财务退款后在列表点「确认已退款」。"
          />
        </template>

        <template v-else-if="dropShipLines.length">
          <el-alert
            type="warning"
            :closable="false"
            show-icon
            title="该退货单全部为供应商代发退货（未关联自仓出库批次），无需回补自仓库存，可直接确认质检通过推进为已入库。"
          />
          <el-table :data="dropShipLines" border size="small" style="margin-top: 10px">
            <el-table-column label="代发退货商品" min-width="220">
              <template #default="{ row }">
                {{ row.product_name || row.sku_code || `退货明细 #${row.id}` }}
              </template>
            </el-table-column>
            <el-table-column label="退货数量" width="120" align="right">
              <template #default="{ row }">{{ formatQtyNumber(row.return_qty) }} {{ row.unit || "" }}</template>
            </el-table-column>
          </el-table>
          <el-form label-width="84px" class="remark-form">
            <el-form-item label="质检备注">
              <el-input
                v-model="remark"
                type="textarea"
                :rows="2"
                maxlength="500"
                placeholder="选填，记录代发退货核验结果"
              />
            </el-form-item>
          </el-form>
        </template>
      </template>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button
        v-if="!loadError && physicalLines.length"
        type="success"
        :loading="submitting"
        @click="submitSplit"
      >
        提交质检结果并入库
      </el-button>
      <el-button
        v-else-if="!loadError && returnNote && !isRefundOnly && dropShipLines.length"
        type="success"
        :loading="submitting"
        @click="submitSimpleStored"
      >
        确认质检通过
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { useLatestAsync } from "@/composables/useLatestAsync";
import type { SalesReturnItem, SalesReturnNote } from "@/types/api";
import { formatQtyNumber } from "@/utils/unit";

interface InspectRow {
  return_item_id: number;
  order_item_id: number;
  expected: number;
  unit?: string;
  product_name?: string;
  sku_code?: string;
  batch_no?: string;
  batch_id?: number | null;
  good: number;
  defect: number;
  scrap: number;
}

const props = defineProps<{
  modelValue: boolean;
  returnId: number | null;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "success", returnId: number): void;
}>();

const detailLoader = useLatestAsync();

const loading = ref(false);
const loadError = ref("");
const submitting = ref(false);
const returnNote = ref<SalesReturnNote | null>(null);
const remark = ref("");
const rows = ref<InspectRow[]>([]);
const dropShipLines = ref<SalesReturnItem[]>([]);

const physicalLines = computed(() => rows.value);
const isRefundOnly = computed(() => {
  const items = returnNote.value?.items || [];
  return (
    Boolean(returnNote.value?.is_refund_only) ||
    (items.length > 0 && items.every((it) => Number(it.return_type) === 2))
  );
});

watch(
  () => [props.modelValue, props.returnId] as const,
  async ([open, id]) => {
    if (open && id != null) {
      await load(id);
    }
  },
);

function toNum(v: unknown): number {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? n : 0;
}

function toScaledInt(v: unknown): number {
  return Math.round(toNum(v) * 10000);
}

function total(row: InspectRow): number {
  return (toScaledInt(row.good) + toScaledInt(row.defect) + toScaledInt(row.scrap)) / 10000;
}

function isBalanced(row: InspectRow): boolean {
  return (
    toScaledInt(row.good) + toScaledInt(row.defect) + toScaledInt(row.scrap) ===
    toScaledInt(row.expected)
  );
}

async function load(id: number) {
  loading.value = true;
  loadError.value = "";
  returnNote.value = null;
  remark.value = "";
  rows.value = [];
  dropShipLines.value = [];

  const { seq, signal } = detailLoader.next();
  try {
    const note = await fulfillmentApi.getReturn(id, { signal });
    if (!detailLoader.isLatest(seq)) return;
    returnNote.value = note;
    const allItems = note.items || [];
    const selfWarehouseItems = allItems.filter(
      (it) => Number(it.return_type) === 1 && it.batch_id != null,
    );
    dropShipLines.value = allItems.filter(
      (it) => Number(it.return_type) === 1 && it.batch_id == null,
    );
    rows.value = selfWarehouseItems.map((it) => {
      const expected = toNum(it.return_qty);
      return {
        return_item_id: it.id,
        order_item_id: it.order_item_id,
        expected,
        unit: it.unit,
        product_name: it.product_name,
        sku_code: it.sku_code,
        batch_no: it.batch_no,
        batch_id: it.batch_id,
        good: expected,
        defect: 0,
        scrap: 0,
      };
    });
  } catch (err) {
    if (!detailLoader.isLatest(seq)) return;
    loadError.value =
      (err as { message?: string })?.message || "退货单详情加载失败，请关闭弹窗后重试";
  } finally {
    if (detailLoader.isLatest(seq)) {
      loading.value = false;
    }
  }
}

function buildDispositions() {
  const dispositions: Array<{
    return_item_id: number;
    quantity: number;
    quality_status: 1 | 2 | 3;
  }> = [];
  for (const row of rows.value) {
    const segments: Array<{ qty: number; status: 1 | 2 | 3 }> = [
      { qty: row.good, status: 1 },
      { qty: row.defect, status: 2 },
      { qty: row.scrap, status: 3 },
    ];
    for (const seg of segments) {
      const qty = Number(Number(seg.qty).toFixed(4));
      if (qty > 0) {
        dispositions.push({
          return_item_id: row.return_item_id,
          quantity: qty,
          quality_status: seg.status,
        });
      }
    }
  }
  return dispositions;
}

async function submitSplit() {
  if (!props.returnId) return;
  for (const row of rows.value) {
    if (!isBalanced(row)) {
      ElMessage.error(
        `退货明细 #${row.return_item_id} 拆分合计 ${formatQtyNumber(total(row))} 与退货量 ${formatQtyNumber(
          row.expected,
        )} 不一致`,
      );
      return;
    }
  }
  const dispositions = buildDispositions();
  if (!dispositions.length) {
    ElMessage.warning("请至少填写一段大于 0 的处置数量");
    return;
  }

  submitting.value = true;
  try {
    const res = await fulfillmentApi.submitReturnInspection(props.returnId, {
      status: "STORED",
      remark: remark.value.trim() || undefined,
      dispositions,
    });
    const hasExpired = (res.dispositions || []).some((d) => Number(d.quality_status) === 4);
    const parts = ["质检结果已提交"];
    if (hasExpired) parts.push("部分批次已过期并自动转入过期隔离库");
    if (res.credit_memo) {
      parts.push(`已自动生成月结应收冲减 ${res.credit_memo.refund_no}（¥${res.credit_memo.refund_amount}）`);
    }
    ElMessage.success(parts.join("，"));
    emit("success", props.returnId);
    emit("update:modelValue", false);
  } catch {
    // Handled by interceptor
  } finally {
    submitting.value = false;
  }
}

async function submitSimpleStored() {
  if (!props.returnId) return;
  submitting.value = true;
  try {
    const res = await fulfillmentApi.submitReturnInspection(props.returnId, {
      status: "STORED",
      remark: remark.value.trim() || undefined,
    });
    if (res.credit_memo) {
      ElMessage.success(
        `质检通过并完成入库，已自动生成月结应收冲减 ${res.credit_memo.refund_no}（¥${res.credit_memo.refund_amount}）`,
      );
    } else {
      ElMessage.success("质检通过并完成入库");
    }
    emit("success", props.returnId);
    emit("update:modelValue", false);
  } catch {
    // Handled by interceptor
  } finally {
    submitting.value = false;
  }
}

function onClosed() {
  detailLoader.cancel();
  loadError.value = "";
  returnNote.value = null;
  rows.value = [];
  dropShipLines.value = [];
  remark.value = "";
}
</script>

<style scoped>
.inspect-tip {
  margin-bottom: 12px;
}
.meta-line {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  margin-bottom: 12px;
  color: var(--el-text-color-regular);
  font-size: 13px;
}
.sub-text {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.unit {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.remark-form {
  margin-top: 14px;
  margin-bottom: 0;
}
</style>
