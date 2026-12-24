<template>
  <el-dialog
    :model-value="modelValue"
    title="售后 0 元补发"
    width="880px"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
    @closed="onClosed"
  >
    <div v-loading="loading">
      <el-alert
        v-if="idem.conflictNotice.value"
        type="warning"
        show-icon
        :closable="false"
        class="reissue-tip"
        :title="idem.conflictNotice.value"
      />
      <el-alert
        type="info"
        :closable="false"
        show-icon
        class="reissue-tip"
        title="补发单为 0 元赔偿单（COMP）：不计应收、不生成收款流水、不增加客户下单数；实际发货时才扣减库存。"
      />

      <el-form ref="formRef" :model="form" :rules="rules" label-width="92px">
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="原订单">
              <el-input :model-value="order?.order_no" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="客户">
              <el-input :model-value="order?.customer_name" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="店铺">
              <el-input :model-value="order?.shop_name" disabled />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="关联退货单">
          <el-select
            v-model="form.source_return_id"
            clearable
            filterable
            placeholder="货未退回的客诉补发可不选；已驳回退货不可关联"
            style="width: 100%"
          >
            <el-option
              v-for="r in returnOptions"
              :key="r.id"
              :label="`${r.return_no}（${RETURN_STATUS_MAP[r.status]?.label || r.status}）`"
              :value="r.id"
            />
          </el-select>
        </el-form-item>

        <el-form-item label="补发原因" prop="reason">
          <el-input
            v-model="form.reason"
            maxlength="255"
            show-word-limit
            placeholder="如：运输破损补发 / 质量问题补偿，将写入每条补发明细"
          />
        </el-form-item>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="收货人" prop="consignee">
              <el-input v-model="form.consignee" maxlength="50" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="电话" prop="consignee_phone">
              <el-input v-model="form.consignee_phone" maxlength="20" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="地址" prop="consignee_address">
              <el-input v-model="form.consignee_address" maxlength="255" />
            </el-form-item>
          </el-col>
        </el-row>

        <div class="lines-head">
          <span class="lines-title">补发商品</span>
          <el-button size="small" type="primary" plain icon="Plus" @click="openSkuPickerMultiple">
            批量添加 SKU
          </el-button>
        </div>

        <el-table :data="lines" border size="small">
          <el-table-column label="商品" min-width="240">
            <template #default="{ row, $index }">
              <div style="display: flex; align-items: center; justify-content: space-between; gap: 6px">
                <div>
                  <div>{{ row.product_name || `SKU#${row.sku_id}` }}</div>
                  <div class="sub-text">
                    {{ row.sku_code }}<span v-if="row.package_size"> · {{ row.package_size }}</span>
                  </div>
                </div>
                <el-button link type="primary" size="small" @click="openSkuPickerReplace($index)">
                  替换
                </el-button>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="数量" width="150" align="center">
            <template #default="{ row }">
              <el-input-number
                v-model="row.quantity"
                :min="0.0001"
                :precision="4"
                :controls="false"
                size="small"
                style="width: 110px"
              />
            </template>
          </el-table-column>
          <el-table-column label="单位" width="120" align="center">
            <template #default="{ row }">
              <el-select v-model="row.unit" filterable size="small" style="width: 92px">
                <el-option v-for="u in unitOptions(row)" :key="u" :label="u" :value="u" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="72" align="center">
            <template #default="{ $index }">
              <el-button link type="danger" size="small" @click="removeLine($index)">移除</el-button>
            </template>
          </el-table-column>
          <template #empty>暂无商品，点「批量添加 SKU」选择补发商品</template>
        </el-table>

        <el-form-item label="备注" class="remark-item">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="500" placeholder="选填" />
        </el-form-item>
      </el-form>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="submitting" :disabled="loading" @click="submit">
        提交补发单
      </el-button>
    </template>

    <SkuPickerDialog
      v-model="skuPickerVisible"
      :catalog="catalog"
      :mode="skuPickerMode"
      :existing-sku-ids="existingSkuIds"
      :current-sku-id="replaceTargetSkuId"
      @confirm="onSkuPicked"
    />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { orderApi } from "@/api/order";
import { productApi } from "@/api/product";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useLatestAsync } from "@/composables/useLatestAsync";
import type { OrderInfo, SalesReturnNote, SkuCostItem } from "@/types/api";
import { RETURN_STATUS_MAP } from "@/utils/format";
import { getCompatibleUnits, skuUnitScaleFactor } from "@/utils/unit";

interface ReissueLine {
  sku_id: number;
  sku_code?: string;
  product_name?: string;
  package_size?: string;
  base_unit: string;
  aux_unit?: string;
  unit_conversion?: string;
  quantity: number;
  unit: string;
}

const props = defineProps<{
  modelValue: boolean;
  order: OrderInfo | null;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "success"): void;
}>();

const idem = useIdempotencyToken("sales_order_create");
const initLoader = useLatestAsync();

const formRef = ref<FormInstance>();
const loading = ref(false);
const submitting = ref(false);
const returns = ref<SalesReturnNote[]>([]);
const catalog = ref<SkuCostItem[]>([]);
const skuPickerVisible = ref(false);
const skuPickerMode = ref<"multiple" | "single">("multiple");
const replaceIndex = ref<number | null>(null);

const form = ref({
  source_return_id: undefined as number | undefined,
  reason: "",
  consignee: "",
  consignee_phone: "",
  consignee_address: "",
  remark: "",
});
const lines = ref<ReissueLine[]>([]);

const rules: FormRules = {
  reason: [{ required: true, whitespace: true, message: "请填写补发原因", trigger: "blur" }],
  consignee: [{ required: true, whitespace: true, message: "请填写收货人", trigger: "blur" }],
  consignee_phone: [{ required: true, whitespace: true, message: "请填写收货电话", trigger: "blur" }],
  consignee_address: [{ required: true, whitespace: true, message: "请填写收货地址", trigger: "blur" }],
};

const returnOptions = computed(() => returns.value.filter((r) => r.status !== "REJECTED"));
const existingSkuIds = computed(() => lines.value.map((l) => l.sku_id));
const replaceTargetSkuId = computed(() =>
  skuPickerMode.value === "single" && replaceIndex.value !== null
    ? lines.value[replaceIndex.value]?.sku_id
    : undefined,
);

watch(
  () => props.modelValue,
  async (open) => {
    if (open && props.order) {
      await init(props.order);
    }
  },
);

function unitOptions(row: ReissueLine): string[] {
  const compatible = getCompatibleUnits({
    base_unit: row.base_unit,
    aux_unit: row.aux_unit,
    unit_conversion: row.unit_conversion,
  });
  const current = (row.unit || "").trim();
  if (current && !compatible.includes(current)) {
    return [current, ...compatible];
  }
  return compatible;
}

async function init(row: OrderInfo) {
  loading.value = true;
  returns.value = [];
  lines.value = [];
  idem.reset("sales_order_create");
  idem.prefetch();
  form.value = {
    source_return_id: undefined,
    reason: "",
    consignee: row.consignee || "",
    consignee_phone: (row.consignee_phone || "").slice(0, 20),
    consignee_address: row.consignee_address || "",
    remark: "",
  };

  const { seq, signal } = initLoader.next();
  try {
    const [detail, returnPage] = await Promise.all([
      orderApi.get(row.id, { signal }),
      fulfillmentApi
        .listReturns({ order_id: row.id, page: 1, page_size: 100 }, { silent: true, signal })
        .catch(() => null),
    ]);
    if (!initLoader.isLatest(seq)) return;

    form.value.consignee ||= detail.consignee || "";
    form.value.consignee_phone ||= (detail.consignee_phone || "").slice(0, 20);
    form.value.consignee_address ||= detail.consignee_address || "";

    lines.value = (detail.items || []).map((it) => {
      const unit = it.unit || it.base_unit || "";
      return {
        sku_id: it.sku_id,
        sku_code: it.sku_code,
        product_name: it.product_name,
        package_size: it.package_size,
        base_unit: it.base_unit || unit,
        aux_unit: it.aux_unit,
        unit_conversion: it.unit_conversion,
        quantity: 1,
        unit,
      };
    });

    if (returnPage) {
      returns.value = returnPage.items || [];
    }
  } catch {
    if (initLoader.isLatest(seq)) {
      emit("update:modelValue", false);
    }
    return;
  } finally {
    if (initLoader.isLatest(seq)) {
      loading.value = false;
    }
  }

  if (!catalog.value.length) {
    productApi
      .listSkuCostCatalog({ limit: 500 }, { silent: true })
      .then((res) => {
        catalog.value = res;
      })
      .catch(() => {});
  }
}

function openSkuPickerMultiple() {
  skuPickerMode.value = "multiple";
  replaceIndex.value = null;
  skuPickerVisible.value = true;
}

function openSkuPickerReplace(idx: number) {
  skuPickerMode.value = "single";
  replaceIndex.value = idx;
  skuPickerVisible.value = true;
}

function onSkuPicked(items: SkuCostItem[]) {
  if (!items.length) return;
  if (skuPickerMode.value === "single" && replaceIndex.value !== null) {
    const picked = items[0];
    if (lines.value.some((l, i) => l.sku_id === picked.sku_id && i !== replaceIndex.value)) {
      ElMessage.info("该商品已在补发列表中，可直接修改数量");
      return;
    }
    lines.value[replaceIndex.value] = {
      sku_id: picked.sku_id,
      sku_code: picked.sku_code,
      product_name: picked.product_name,
      package_size: picked.package_size,
      base_unit: picked.base_unit,
      aux_unit: picked.aux_unit,
      unit_conversion: picked.unit_conversion,
      quantity: lines.value[replaceIndex.value]?.quantity || 1,
      unit: picked.base_unit,
    };
    return;
  }

  let added = 0;
  for (const picked of items) {
    if (lines.value.some((l) => l.sku_id === picked.sku_id)) continue;
    lines.value.push({
      sku_id: picked.sku_id,
      sku_code: picked.sku_code,
      product_name: picked.product_name,
      package_size: picked.package_size,
      base_unit: picked.base_unit,
      aux_unit: picked.aux_unit,
      unit_conversion: picked.unit_conversion,
      quantity: 1,
      unit: picked.base_unit,
    });
    added += 1;
  }
  if (added) ElMessage.success(`已加入 ${added} 个补发 SKU`);
}

function removeLine(index: number) {
  lines.value.splice(index, 1);
}

function onClosed() {
  initLoader.cancel();
  idem.reset("sales_order_create");
  formRef.value?.clearValidate();
  form.value = {
    source_return_id: undefined,
    reason: "",
    consignee: "",
    consignee_phone: "",
    consignee_address: "",
    remark: "",
  };
  lines.value = [];
  returns.value = [];
}

async function submit() {
  const order = props.order;
  if (!order || !order.customer_id) {
    ElMessage.warning("该订单缺少客户信息，无法创建补发单");
    return;
  }
  const valid = await formRef.value?.validate().catch(() => false);
  if (!valid) return;

  const validLines = lines.value.filter((l) => l.sku_id && Number(l.quantity) > 0);
  if (!validLines.length) {
    ElMessage.warning("请至少添加一个补发商品且数量大于 0");
    return;
  }
  for (const l of validLines) {
    const unit = (l.unit || l.base_unit || "").trim();
    if (l.base_unit && unit && skuUnitScaleFactor(unit, l.base_unit, l) === null) {
      ElMessage.warning(`「${l.product_name || l.sku_code}」单位「${unit}」与基准单位「${l.base_unit}」不兼容`);
      return;
    }
  }
  if (form.value.source_return_id) {
    const target = returns.value.find((r) => r.id === form.value.source_return_id);
    if (!target || target.status === "REJECTED") {
      ElMessage.warning("所选退货单不可用于补发，请重新选择");
      return;
    }
  }

  submitting.value = true;
  try {
    const key = await idem.ensure("sales_order_create").catch(() => "");
    const created = await orderApi.create({
      shop_id: order.shop_id,
      customer_id: order.customer_id,
      order_channel: "OFFLINE",
      platform_order_no: "",
      order_type: "NORMAL",
      paid: false,
      settlement_type: "PREPAID",
      consignee: form.value.consignee.trim(),
      consignee_phone: form.value.consignee_phone.trim(),
      consignee_address: form.value.consignee_address.trim(),
      remark: form.value.remark.trim(),
      source_order_id: order.id,
      source_return_id: form.value.source_return_id ?? null,
      idempotency_key: key || undefined,
      items: validLines.map((l) => ({
        sku_id: l.sku_id,
        quantity: l.quantity,
        unit: (l.unit || l.base_unit || "").trim().slice(0, 20),
        unit_price: 0,
        line_type: "COMP",
        line_reason: form.value.reason.trim(),
      })),
    });
    idem.reset("sales_order_create");
    ElMessage.success(`补发单已创建：${created.order_no}，可在订单列表发货`);
    emit("success");
    emit("update:modelValue", false);
  } catch (err) {
    idem.handleSubmitError(err);
  } finally {
    submitting.value = false;
  }
}
</script>

<style scoped>
.reissue-tip {
  margin-bottom: 12px;
}
.lines-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
}
.lines-title {
  font-weight: 600;
}
.sub-text {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.remark-item {
  margin-top: 12px;
  margin-bottom: 0;
}
</style>
