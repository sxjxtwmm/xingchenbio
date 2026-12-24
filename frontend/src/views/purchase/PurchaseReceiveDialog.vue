<template>
  <el-dialog
    :model-value="modelValue"
    :title="mode === 'all' ? '采购全部入库' : '采购分批入库'"
    :width="mode === 'all' ? '1180px' : '580px'"
    @update:model-value="emit('update:modelValue', $event)"
    @closed="onClosed"
  >
    <div v-loading="loadingPo">
      <el-alert
        v-if="idem.conflictNotice.value"
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
        :title="idem.conflictNotice.value"
      />

      <el-form :model="recForm" label-width="100px">
        <el-form-item label="预计入库单号">
          <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
            <el-tag type="primary" class="mono" style="font-size: 13px">
              {{ previewInboundNo || "提交时自动生成" }}
            </el-tag>
            <span style="font-size: 12px; color: var(--xc-text-muted)">
              按「CG+日期-仓库编码-当日流水」自动递增，次日重置从 0001 开始
            </span>
          </div>
        </el-form-item>
        <el-form-item label="物流单号" required>
          <el-input v-model="recForm.tracking_no" maxlength="64" placeholder="必填，请输入入库物流单号" />
        </el-form-item>

        <!-- Single-item partial inbound -->
        <template v-if="mode === 'partial' && recForm.items[0]">
          <el-form-item label="采购明细" required>
            <el-select v-model="recForm.items[0].purchase_item_id" style="width: 100%" @change="onPartialItemChange">
              <el-option
                v-for="it in pendingItems"
                :key="it.id"
                :label="`明细#${it.id} · ${it.product_name || `SKU:${it.sku_id}`} (${it.package_size || '-'}) 待入:${pendingQty(it)}`"
                :value="it.id"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="货物名称" required>
            <el-input v-model="recForm.items[0].goods_name" maxlength="100" placeholder="必填，是什么货物" />
          </el-form-item>
          <el-form-item label="货物规格" required>
            <el-input v-model="recForm.items[0].spec" maxlength="100" placeholder="必填，如 25kg/桶" />
          </el-form-item>
          <el-form-item label="货物重量" required>
            <WeightInput
              v-model="recForm.items[0].weight"
              v-model:unit="recForm.items[0].weight_unit"
              placeholder="必填，支持 g / kg"
            />
          </el-form-item>
          <el-form-item label="本次入库量" required>
            <div style="display: flex; align-items: center; gap: 8px; width: 100%">
              <el-input-number
                v-model="recForm.items[0].inbound_qty"
                :min="0.0001"
                :max="recForm.items[0].max_qty"
                :precision="4"
                style="flex: 1"
              />
              <span v-if="recForm.items[0].base_unit" class="po-unit-tag">
                {{ recForm.items[0].base_unit }}（待入 {{ recForm.items[0].max_qty }}）
              </span>
            </div>
          </el-form-item>
          <el-form-item label="原料批次号">
            <el-input v-model="recForm.items[0].batch_no" maxlength="64" placeholder="选填，留空自动生成独立 LOT 批号" />
          </el-form-item>
          <el-form-item label="生产日期">
            <el-date-picker
              v-model="recForm.items[0].production_date"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="选填，批次生产日期"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="保质期至">
            <el-date-picker
              v-model="recForm.items[0].expire_date"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="选填，保质期到期日"
              style="width: 100%"
            />
          </el-form-item>
        </template>

        <!-- Multi-item full inbound -->
        <template v-else>
          <el-table :data="recForm.items" size="small" border style="margin-bottom: 12px">
            <el-table-column label="采购明细" width="95">
              <template #default="{ row }">明细 #{{ row.purchase_item_id }}</template>
            </el-table-column>
            <el-table-column label="货物名称 *" min-width="150">
              <template #default="{ row }">
                <el-input v-model="row.goods_name" maxlength="100" size="small" placeholder="是什么货物" />
              </template>
            </el-table-column>
            <el-table-column label="规格 *" width="120">
              <template #default="{ row }">
                <el-input v-model="row.spec" maxlength="100" size="small" placeholder="如 25kg/桶" />
              </template>
            </el-table-column>
            <el-table-column label="货物重量 *" width="235">
              <template #default="{ row }">
                <WeightInput v-model="row.weight" v-model:unit="row.weight_unit" compact placeholder="重量" />
              </template>
            </el-table-column>
            <el-table-column label="入库量" width="110" align="right" class-name="tabular">
              <template #default="{ row }">
                <strong>{{ row.inbound_qty }}</strong>
                <span v-if="row.base_unit" class="po-unit-tag" style="margin-left: 3px">{{ row.base_unit }}</span>
              </template>
            </el-table-column>
            <el-table-column label="原料批次号" width="160">
              <template #default="{ row }">
                <el-input v-model="row.batch_no" maxlength="64" size="small" placeholder="留空自动生成LOT" />
              </template>
            </el-table-column>
            <el-table-column label="生产日期" width="145">
              <template #default="{ row }">
                <el-date-picker v-model="row.production_date" type="date" value-format="YYYY-MM-DD" size="small" style="width: 125px" />
              </template>
            </el-table-column>
            <el-table-column label="保质期至" width="145">
              <template #default="{ row }">
                <el-date-picker v-model="row.expire_date" type="date" value-format="YYYY-MM-DD" size="small" style="width: 125px" />
              </template>
            </el-table-column>
          </el-table>
        </template>

        <el-form-item label="入库备注">
          <el-input v-model="recForm.remark" maxlength="500" placeholder="选填" />
        </el-form-item>
      </el-form>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="receiving" :disabled="loadingPo" @click="submitReceive">
        {{ mode === "all" ? "确认全部入库" : "确认入库" }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { inventoryApi } from "@/api/inventory";
import { purchaseApi, type PurchaseReceiveItemPayload } from "@/api/purchase";
import WeightInput, { type WeightUnit } from "@/components/WeightInput.vue";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import type { PurchaseOrder, PurchaseOrderItem } from "@/types/api";
import { confirmAction } from "@/utils/confirm";

interface ReceiveLineDraft {
  purchase_item_id: number;
  base_unit: string;
  max_qty: number;
  inbound_qty: number;
  batch_no: string;
  goods_name: string;
  spec: string;
  weight: number | undefined;
  weight_unit: WeightUnit;
  production_date: string | undefined;
  expire_date: string | undefined;
}

const props = defineProps<{
  modelValue: boolean;
  purchaseId: number | null;
  mode: "partial" | "all";
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "success"): void;
}>();

const appStore = useAppStore();
const detailLoader = useLatestAsync();
const idem = useIdempotencyToken("po_recv");

const loadingPo = ref(false);
const receiving = ref(false);
const activePo = ref<PurchaseOrder | null>(null);
const previewInboundNo = ref("");

const recForm = reactive({
  tracking_no: "",
  remark: "",
  items: [] as ReceiveLineDraft[],
});

function pendingQty(it: PurchaseOrderItem): number {
  return Math.max(0, Number((Number(it.quantity) - Number(it.inbound_qty || 0)).toFixed(4)));
}

const pendingItems = computed(() =>
  (activePo.value?.items || []).filter((it) => pendingQty(it) > 0),
);

function makeReceiveDraft(it: PurchaseOrderItem): ReceiveLineDraft {
  const rem = pendingQty(it);
  return {
    purchase_item_id: it.id,
    base_unit: it.base_unit || "",
    max_qty: rem,
    inbound_qty: rem,
    batch_no: "",
    goods_name: it.product_name || "",
    spec: it.package_size || "",
    weight: undefined,
    weight_unit: "kg",
    production_date: undefined,
    expire_date: undefined,
  };
}

function onPartialItemChange(itemId: number) {
  const matched = pendingItems.value.find((it) => it.id === itemId);
  if (!matched || !recForm.items[0]) return;
  const rem = pendingQty(matched);
  recForm.items[0].base_unit = matched.base_unit || "";
  recForm.items[0].max_qty = rem;
  recForm.items[0].inbound_qty = rem;
  recForm.items[0].goods_name = matched.product_name || "";
  recForm.items[0].spec = matched.package_size || "";
}

watch(
  () => [props.modelValue, props.purchaseId, props.mode] as const,
  async ([open, id, mode]) => {
    if (open && id) {
      await init(id, mode);
    }
  },
);

async function init(id: number, mode: "partial" | "all") {
  loadingPo.value = true;
  activePo.value = null;
  previewInboundNo.value = "";
  recForm.tracking_no = "";
  recForm.remark = "";
  recForm.items = [];

  const bizKey = `po_recv_${id}`;
  idem.reset(bizKey);
  idem.prefetch(bizKey);

  const { seq, signal } = detailLoader.next();
  try {
    const po = await purchaseApi.get(id, { signal });
    if (!detailLoader.isLatest(seq)) return;
    const remain = (po.items || []).filter((it) => pendingQty(it) > 0);
    if (!remain.length) {
      ElMessage.info("该采购单已无待入库明细");
      emit("update:modelValue", false);
      return;
    }
    activePo.value = po;
    recForm.items =
      mode === "all" ? remain.map((it) => makeReceiveDraft(it)) : [makeReceiveDraft(remain[0])];
    inventoryApi
      .previewInboundNo({ inbound_type: "CG", warehouse_id: po.warehouse_id })
      .then((res) => {
        if (detailLoader.isLatest(seq)) previewInboundNo.value = res.inbound_no;
      })
      .catch(() => {});
  } catch {
    if (detailLoader.isLatest(seq)) emit("update:modelValue", false);
  } finally {
    if (detailLoader.isLatest(seq)) loadingPo.value = false;
  }
}

function onClosed() {
  detailLoader.cancel();
  idem.reset("po_recv");
}

function todayStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

async function submitReceive() {
  if (!activePo.value) return;
  const trackingNo = recForm.tracking_no.trim();
  if (!trackingNo) {
    ElMessage.warning("请填写物流单号");
    return;
  }
  const today = todayStr();
  const payloadItems: PurchaseReceiveItemPayload[] = [];
  for (let i = 0; i < recForm.items.length; i += 1) {
    const line = recForm.items[i];
    const prefix = recForm.items.length > 1 ? `第 ${i + 1} 行` : "";
    if (!line.goods_name.trim()) {
      ElMessage.warning(`${prefix}请填写货物名称`);
      return;
    }
    if (!line.spec.trim()) {
      ElMessage.warning(`${prefix}请填写货物规格`);
      return;
    }
    if (!line.weight || line.weight <= 0) {
      ElMessage.warning(`${prefix}请填写大于 0 的货物重量`);
      return;
    }
    if (!line.inbound_qty || line.inbound_qty <= 0) {
      ElMessage.warning(`${prefix}本次入库量必须大于 0`);
      return;
    }
    if (line.inbound_qty > line.max_qty + 1e-6) {
      ElMessage.warning(`${prefix}本次入库量不能超过待入库数量 ${line.max_qty}`);
      return;
    }
    if (line.production_date && line.expire_date && line.production_date > line.expire_date) {
      ElMessage.warning(`${prefix}生产日期不能晚于保质期到期日`);
      return;
    }
    if (line.expire_date && line.expire_date < today) {
      ElMessage.warning(`${prefix}保质期到期日已过期，不可作为可售批次入库`);
      return;
    }
    payloadItems.push({
      purchase_item_id: line.purchase_item_id,
      inbound_qty: line.inbound_qty,
      batch_no: line.batch_no.trim(),
      goods_name: line.goods_name.trim(),
      spec: line.spec.trim(),
      weight: line.weight,
      weight_unit: line.weight_unit,
      ...(line.production_date ? { production_date: line.production_date } : {}),
      ...(line.expire_date ? { expire_date: line.expire_date } : {}),
    });
  }

  if (props.mode === "all") {
    const totalQty = recForm.items.reduce((sum, it) => sum + Number(it.inbound_qty || 0), 0);
    const whName = appStore.warehouseName(activePo.value.warehouse_id, activePo.value.warehouse_name);
    const confirmed = await confirmAction(
      `确认对采购单【${activePo.value.purchase_no}】执行全部入库？入库仓库：${whName}，物流单号：${trackingNo}，共 ${payloadItems.length} 个品项（合计入库量 ${totalQty}）。`,
      "二次确认：全部入库",
    );
    if (!confirmed) return;
  }

  receiving.value = true;
  try {
    const bizKey = `po_recv_${activePo.value.id}`;
    const key = await idem.ensure(bizKey).catch(() => "");
    const res = await purchaseApi.receive(activePo.value.id, {
      tracking_no: trackingNo,
      remark: recForm.remark.trim(),
      idempotency_key: key || undefined,
      items: payloadItems,
    });
    idem.reset("po_recv");
    const noHint = res?.inbound_no ? `，入库单号：${res.inbound_no}` : "";
    ElMessage.success(`${props.mode === "all" ? "采购全部入库成功" : "采购入库成功"}${noHint}`);
    emit("success");
    emit("update:modelValue", false);
  } catch (err) {
    idem.handleSubmitError(err);
  } finally {
    receiving.value = false;
  }
}
</script>

<style scoped>
.po-unit-tag {
  font-size: 12px;
  color: var(--xc-text-muted);
}
</style>
