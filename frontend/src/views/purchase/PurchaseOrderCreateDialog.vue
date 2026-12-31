<template>
  <el-dialog
    :model-value="modelValue"
    title="新建采购订单（自动按起订量匹配供应商有效报价）"
    width="920px"
    @update:model-value="emit('update:modelValue', $event)"
    @open="onOpen"
    @closed="onClosed"
  >
    <el-alert
      v-if="linkedContract"
      type="info"
      show-icon
      :closable="false"
      style="margin-bottom: 12px"
    >
      <template #title>
        <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap">
          <span>
            关联采购合同：<strong class="mono">{{ linkedContract.contract_no }}</strong>（{{ linkedContract.title }} · 总额 {{ formatMoney(linkedContract.total_amount) }}）
          </span>
          <el-button link type="info" size="small" @click="linkedContract = null">解除关联</el-button>
        </div>
      </template>
    </el-alert>

    <el-form ref="formRef" :model="poForm" :rules="rules" label-width="95px">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item label="采购人">
            <el-input :model-value="currentPurchaserName" disabled />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="供应商" prop="supplier_id">
            <el-select
              v-model="poForm.supplier_id"
              placeholder="请选择启用中的供应商"
              filterable
              style="width: 100%"
              @change="onSupplierChange"
            >
              <el-option
                v-for="s in appStore.activeSuppliers"
                :key="s.id"
                :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                :value="s.id"
              />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>

      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item label="入库仓库" prop="warehouse_id">
            <el-select v-model="poForm.warehouse_id" placeholder="请选择启用中的目标仓库" style="width: 100%">
              <el-option v-for="w in appStore.activeWarehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="预计到货日">
            <el-date-picker v-model="poForm.expect_arrive_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
      </el-row>

      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item label="采购运费 (¥)">
            <el-input-number v-model="poForm.shipping_fee" :min="0" :precision="2" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="采购备注">
            <el-input v-model="poForm.remark" maxlength="500" placeholder="选填，如付款条件、包装要求等" />
          </el-form-item>
        </el-col>
      </el-row>

      <el-table :data="poForm.items" size="small" border style="margin-bottom: 10px">
        <el-table-column label="原料 SKU *" min-width="240">
          <template #default="{ row, $index }">
            <button type="button" class="sku-select-trigger" @click="openPoSkuPicker('single', $index)">
              <div v-if="skuById(row.sku_id)" class="sku-trigger-filled">
                <div class="sku-trigger-main">
                  <span class="mono">{{ skuById(row.sku_id)?.sku_code }}</span>
                  <span>· {{ skuById(row.sku_id)?.product_name }}</span>
                </div>
                <div class="sku-trigger-sub">
                  <span>{{ skuById(row.sku_id)?.package_size }}</span>
                  <span v-if="skuById(row.sku_id)?.cas_no" class="mono">· {{ skuById(row.sku_id)?.cas_no }}</span>
                </div>
              </div>
              <span v-else class="sku-trigger-placeholder">点击搜索选择原料 SKU...</span>
              <span class="sku-trigger-action">选择</span>
            </button>
          </template>
        </el-table-column>
        <el-table-column label="匹配报价" width="145">
          <template #default="{ row }">
            <template v-if="row.quote_no">
              <el-tag type="success" size="small" class="mono">{{ row.quote_no }}</el-tag>
              <div v-if="row.price_overridden" style="margin-top: 2px">
                <el-button link type="primary" size="small" @click="restoreQuotePrice(row)">恢复报价价</el-button>
              </div>
            </template>
            <span v-else style="font-size: 11px; color: var(--xc-text-muted)">无符合起订量报价</span>
          </template>
        </el-table-column>
        <el-table-column label="采购数量 *" width="215">
          <template #default="{ row }">
            <div class="po-qty-row">
              <el-input-number
                v-model="row.quantity"
                :min="0.0001"
                :precision="4"
                size="small"
                controls-position="right"
                style="width: 112px"
                @change="onPoQtyOrUnitChange(row)"
              />
              <el-select v-model="row.unit" size="small" style="width: 78px" placeholder="单位" @change="onPoQtyOrUnitChange(row)">
                <el-option v-for="u in poUnitOptionsForRow(row)" :key="u" :label="u" :value="u" />
              </el-select>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="采购总价 (¥) *" width="145">
          <template #default="{ row }">
            <el-input-number
              v-model="row.total_price"
              :min="0"
              :precision="2"
              size="small"
              controls-position="right"
              placeholder="输入总价"
              style="width: 120px"
              @change="row.price_overridden = true"
            />
            <div
              v-if="row.quote_id && !row.price_overridden"
              style="font-size: 11px; color: var(--xc-positive); line-height: 1.3; margin-top: 2px"
            >
              按报价由后端自动核算
            </div>
            <div
              v-else-if="row.quote_id && row.price_overridden"
              style="font-size: 11px; color: var(--xc-warning); line-height: 1.3; margin-top: 2px"
            >
              已手工改价
            </div>
          </template>
        </el-table-column>
        <el-table-column label="采购单价（自动）" width="150" align="right" class-name="tabular">
          <template #default="{ row }">
            <div>
              <span>¥{{ computedPoDisplayUnitPrice(row).toFixed(4) }}</span>
              <span v-if="row.unit" class="po-unit-tag">/{{ row.unit }}</span>
            </div>
            <div v-if="poBaseConversionHint(row)" style="font-size: 11px; color: var(--xc-text-muted); line-height: 1.3">
              {{ poBaseConversionHint(row) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column width="52" align="center">
          <template #default="{ $index }">
            <el-button v-if="poForm.items.length > 1" link type="danger" @click="poForm.items.splice($index, 1)">删</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px">
        <div style="display: flex; gap: 8px">
          <el-button size="small" type="primary" plain @click="openPoSkuPicker('multiple')">+ 批量挑选原料 SKU</el-button>
          <el-button size="small" @click="poForm.items.push(makePoLine())">+ 添加空行</el-button>
        </div>
        <div style="font-size: 13px" class="tabular">
          货款合计：<strong>{{ formatMoney(poItemsTotal) }}</strong>
          <span style="margin-left: 14px">采购运费：<strong>{{ formatMoney(poForm.shipping_fee || 0) }}</strong></span>
          <span style="margin-left: 14px">
            含运费总额：<strong style="color: var(--el-color-primary)">{{ formatMoney(poItemsTotal + Number(poForm.shipping_fee || 0)) }}</strong>
          </span>
        </div>
      </div>
    </el-form>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="creatingPo" @click="submitCreate">创建采购单</el-button>
    </template>

    <SkuPickerDialog
      v-model="skuPickerOpen"
      :catalog="skuCatalog"
      :mode="skuPickerMode"
      :current-sku-id="skuPickerTargetIdx !== null ? poForm.items[skuPickerTargetIdx]?.sku_id : undefined"
      :existing-sku-ids="poExistingSkuIds"
      @confirm="onPoSkuPicked"
    />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { contractApi } from "@/api/contract";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import { purchaseApi, type PurchaseCreateItemPayload } from "@/api/purchase";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { ContractDetail, SkuCostItem, SupplierQuote } from "@/types/api";
import { formatMoney } from "@/utils/format";
import { getCompatibleUnits, isSameUnit, normalizeUnitLabel, trySkuUnitConvert } from "@/utils/unit";

interface PoLineDraft {
  sku_id: number | undefined;
  quote_id: number | null;
  quote_no: string;
  quantity: number;
  unit: string;
  total_price: number;
  price_overridden: boolean;
}

const props = defineProps<{
  modelValue: boolean;
  initialContractId?: number | null;
}>();
const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "success"): void;
}>();

const appStore = useAppStore();
const authStore = useAuthStore();
const quoteLoader = useLatestAsync();

const formRef = ref<FormInstance>();
const creatingPo = ref(false);
const skuCatalog = ref<SkuCostItem[]>([]);
const extraSkuMap = ref<Map<number, SkuCostItem>>(new Map());
const supplierQuotes = ref<SupplierQuote[]>([]);
const linkedContract = ref<ContractDetail | null>(null);

const skuPickerOpen = ref(false);
const skuPickerMode = ref<"single" | "multiple">("single");
const skuPickerTargetIdx = ref<number | null>(null);

const rules: FormRules = {
  supplier_id: [{ required: true, message: "请选择供应商", trigger: "change" }],
  warehouse_id: [{ required: true, message: "请选择入库仓库", trigger: "change" }],
};

const currentPurchaserName = computed(() => {
  const empId = authStore.user?.employee_id;
  if (empId) {
    const emp = appStore.employeeMap.get(empId);
    if (emp?.name) return emp.name;
  }
  return authStore.user?.username || "-";
});

const skuMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  appStore.skus.forEach((s) => m.set(s.sku_id, s));
  skuCatalog.value.forEach((s) => m.set(s.sku_id, s));
  extraSkuMap.value.forEach((s, id) => m.set(id, s));
  return m;
});

function skuById(skuId?: number): SkuCostItem | undefined {
  return skuId ? skuMap.value.get(skuId) : undefined;
}

function makePoLine(skuId?: number): PoLineDraft {
  const baseUnit = normalizeUnitLabel(skuById(skuId)?.base_unit) || "kg";
  return {
    sku_id: skuId,
    quote_id: null,
    quote_no: "",
    quantity: 1,
    unit: baseUnit,
    total_price: 0,
    price_overridden: false,
  };
}

const poForm = reactive({
  supplier_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  expect_arrive_date: undefined as string | undefined,
  shipping_fee: 0,
  remark: "",
  items: [makePoLine()] as PoLineDraft[],
});

const poExistingSkuIds = computed(() =>
  poForm.items.map((it) => it.sku_id).filter((id): id is number => typeof id === "number"),
);

const poItemsTotal = computed(() =>
  poForm.items.reduce((acc, it) => acc + Number(it.total_price || 0), 0),
);

function poUnitOptionsForRow(row: PoLineDraft): string[] {
  const sku = skuById(row.sku_id);
  const compatible = getCompatibleUnits(sku);
  const current = normalizeUnitLabel(row.unit);
  if (current && !compatible.includes(current)) {
    return [current, ...compatible];
  }
  return compatible;
}

function convertedPoBaseQty(row: PoLineDraft): number | null {
  const qty = Number(row.quantity || 0);
  if (qty <= 0) return 0;
  const sku = skuById(row.sku_id);
  const baseUnit = sku?.base_unit;
  if (!baseUnit) return qty;
  return trySkuUnitConvert(qty, row.unit || baseUnit, baseUnit, {
    base_unit: baseUnit,
    aux_unit: sku?.aux_unit,
    unit_conversion: sku?.unit_conversion,
  });
}

function computedPoDisplayUnitPrice(row: PoLineDraft): number {
  const qty = Number(row.quantity || 0);
  const totalPrice = Number(row.total_price || 0);
  if (qty <= 0 || totalPrice <= 0) return 0;
  return Number((totalPrice / qty).toFixed(4));
}

function computedPoBaseUnitPrice(row: PoLineDraft): number {
  const baseQty = convertedPoBaseQty(row);
  const totalPrice = Number(row.total_price || 0);
  if (!baseQty || baseQty <= 0 || totalPrice <= 0) return 0;
  return Number((totalPrice / baseQty).toFixed(4));
}

function poBaseConversionHint(row: PoLineDraft): string {
  const baseUnit = skuById(row.sku_id)?.base_unit || "";
  if (!baseUnit || isSameUnit(row.unit, baseUnit)) return "";
  const baseQty = convertedPoBaseQty(row);
  if (baseQty === null) return `与基准单位 ${baseUnit} 不兼容`;
  return `折合 ${baseQty}${baseUnit} · ¥${computedPoBaseUnitPrice(row).toFixed(4)}/${baseUnit}`;
}

/**
 * Matches the best active supplier quote satisfying MOQ (`min_order_qty <= baseQty`).
 * Prefers the highest qualifying tier MOQ (or lowest price on ties), mirroring backend pricing.
 */
function findBestQuoteForLine(skuId: number, baseQty: number): SupplierQuote | undefined {
  const candidates = supplierQuotes.value.filter(
    (q) => q.sku_id === skuId && Number(q.min_order_qty || 0) <= baseQty + 1e-6,
  );
  if (!candidates.length) return undefined;
  return [...candidates].sort((a, b) => {
    const moqDiff = Number(b.min_order_qty || 0) - Number(a.min_order_qty || 0);
    if (Math.abs(moqDiff) > 1e-6) return moqDiff;
    return Number(a.quote_price || 0) - Number(b.quote_price || 0);
  })[0];
}

function applyQuoteToPoLine(row: PoLineDraft, keepManualPrice = false) {
  if (!row.sku_id) {
    row.quote_id = null;
    row.quote_no = "";
    return;
  }
  const baseQty = convertedPoBaseQty(row) ?? Number(row.quantity || 0);
  const matched = findBestQuoteForLine(row.sku_id, baseQty);
  if (matched) {
    row.quote_id = matched.id;
    row.quote_no = matched.quote_no;
    if (!keepManualPrice || !row.price_overridden) {
      row.price_overridden = false;
      row.total_price = Number((baseQty * Number(matched.quote_price)).toFixed(2));
    }
  } else {
    row.quote_id = null;
    row.quote_no = "";
    if (!keepManualPrice) {
      row.price_overridden = true;
      const skuMeta = skuById(row.sku_id);
      if (!row.total_price && skuMeta && Number(skuMeta.cost_price) > 0) {
        row.total_price = Number((baseQty * Number(skuMeta.cost_price)).toFixed(2));
      }
    }
  }
}

function restoreQuotePrice(row: PoLineDraft) {
  row.price_overridden = false;
  applyQuoteToPoLine(row, false);
}

function onPoQtyOrUnitChange(row: PoLineDraft) {
  if (!row.sku_id) return;
  applyQuoteToPoLine(row, true);
}

async function loadSupplierActiveQuotes(supplierId?: number) {
  quoteLoader.cancel();
  if (!supplierId) {
    supplierQuotes.value = [];
    return;
  }
  const { seq, signal } = quoteLoader.next();
  try {
    const res = await partnerApi.listQuotes(
      { supplier_id: supplierId, active_only: true, page_size: 200 },
      { silent: true, signal },
    );
    if (!quoteLoader.isLatest(seq)) return;
    supplierQuotes.value = res.items;
  } catch {
    if (quoteLoader.isLatest(seq)) supplierQuotes.value = [];
  }
}

async function onSupplierChange() {
  await loadSupplierActiveQuotes(poForm.supplier_id);
  poForm.items.forEach((row) => applyQuoteToPoLine(row, false));
}

function openPoSkuPicker(mode: "single" | "multiple", targetIdx?: number) {
  skuPickerMode.value = mode;
  skuPickerTargetIdx.value = targetIdx ?? null;
  skuPickerOpen.value = true;
}

function onPoSkuPicked(picked: SkuCostItem[]) {
  if (!picked.length) return;
  picked.forEach((sk) => extraSkuMap.value.set(sk.sku_id, sk));
  if (skuPickerMode.value === "single" && skuPickerTargetIdx.value !== null) {
    const row = poForm.items[skuPickerTargetIdx.value];
    if (row) {
      row.sku_id = picked[0].sku_id;
      row.unit = normalizeUnitLabel(picked[0].base_unit) || "kg";
      row.total_price = 0;
      row.price_overridden = false;
      applyQuoteToPoLine(row, false);
    }
    return;
  }
  const existing = new Set(poExistingSkuIds.value);
  for (const sk of picked) {
    if (existing.has(sk.sku_id)) continue;
    const emptyRow = poForm.items.find((r) => !r.sku_id);
    if (emptyRow) {
      emptyRow.sku_id = sk.sku_id;
      emptyRow.unit = normalizeUnitLabel(sk.base_unit) || "kg";
      emptyRow.total_price = 0;
      emptyRow.price_overridden = false;
      applyQuoteToPoLine(emptyRow, false);
    } else {
      const line = makePoLine(sk.sku_id);
      applyQuoteToPoLine(line, false);
      poForm.items.push(line);
    }
    existing.add(sk.sku_id);
  }
}

async function onOpen() {
  linkedContract.value = null;
  try {
    skuCatalog.value = await productApi.listSkuCostCatalog({ limit: 500 });
  } catch {
    skuCatalog.value = appStore.skus;
  }
  poForm.supplier_id = appStore.activeSuppliers[0]?.id;
  poForm.warehouse_id = appStore.activeWarehouses[0]?.id;
  poForm.expect_arrive_date = undefined;
  poForm.shipping_fee = 0;
  poForm.remark = "";

  if (props.initialContractId) {
    try {
      const ct = await contractApi.get(props.initialContractId, { silent: true });
      if (ct.direction === "PURCHASE") {
        linkedContract.value = ct;
        if (ct.supplier_id) {
          poForm.supplier_id = ct.supplier_id;
        }
        if (ct.delivery_days && ct.delivery_days > 0) {
          const dt = new Date();
          dt.setDate(dt.getDate() + ct.delivery_days);
          poForm.expect_arrive_date = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
        }
        poForm.remark = ct.remark || `关联采购合同 ${ct.contract_no}`;
        await loadSupplierActiveQuotes(poForm.supplier_id);
        const lines: PoLineDraft[] = [];
        for (const item of ct.items || []) {
          if (!item.sku_id) continue;
          const line = makePoLine(item.sku_id);
          line.quantity = Number(item.quantity || 1);
          line.unit = normalizeUnitLabel(item.unit) || line.unit;
          line.total_price = Number(item.line_amount || 0);
          line.price_overridden = true;
          lines.push(line);
        }
        poForm.items = lines.length ? lines : [makePoLine(skuCatalog.value[0]?.sku_id)];
        return;
      }
    } catch {
      linkedContract.value = null;
    }
  }

  await loadSupplierActiveQuotes(poForm.supplier_id);
  const firstLine = makePoLine(skuCatalog.value[0]?.sku_id);
  applyQuoteToPoLine(firstLine, false);
  poForm.items = [firstLine];
}

function onClosed() {
  quoteLoader.cancel();
  formRef.value?.clearValidate();
}

async function submitCreate() {
  const valid = await formRef.value?.validate().catch(() => false);
  if (!valid || !poForm.supplier_id || !poForm.warehouse_id) return;

  const validItems: PurchaseCreateItemPayload[] = [];
  for (const it of poForm.items) {
    if (!it.sku_id) continue;
    if (!it.quantity || it.quantity <= 0) {
      ElMessage.warning("采购数量必须大于 0");
      return;
    }
    if (convertedPoBaseQty(it) === null) {
      const sku = skuById(it.sku_id);
      ElMessage.warning(
        `商品「${sku?.product_name || sku?.sku_code || `SKU#${it.sku_id}`}」采购单位「${it.unit}」与基准单位「${sku?.base_unit}」不兼容`,
      );
      return;
    }
    const useServerQuotePricing = Boolean(it.quote_id) && !it.price_overridden;
    validItems.push({
      sku_id: it.sku_id,
      ...(it.quote_id ? { quote_id: it.quote_id } : {}),
      quantity: it.quantity,
      unit: (it.unit || "").trim(),
      ...(!useServerQuotePricing ? { total_price: it.total_price } : {}),
    });
  }
  if (!validItems.length) {
    ElMessage.warning("请至少选择一个原料 SKU");
    return;
  }

  creatingPo.value = true;
  try {
    await purchaseApi.create({
      supplier_id: poForm.supplier_id,
      warehouse_id: poForm.warehouse_id,
      contract_id: linkedContract.value?.id ?? undefined,
      expect_arrive_date: poForm.expect_arrive_date || undefined,
      shipping_fee: poForm.shipping_fee || 0,
      remark: poForm.remark.trim(),
      items: validItems,
    });
    ElMessage.success("采购单创建成功");
    emit("success");
    emit("update:modelValue", false);
  } catch {
    // Handled by interceptor
  } finally {
    creatingPo.value = false;
  }
}
</script>

<style scoped>
.po-qty-row {
  display: flex;
  align-items: center;
  gap: 6px;
}
.po-unit-tag {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.sku-select-trigger {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 5px 8px;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  background: var(--el-fill-color-blank);
  color: var(--xc-text);
  text-align: left;
  cursor: pointer;
}
.sku-select-trigger:hover {
  border-color: var(--el-color-primary);
}
.sku-trigger-filled {
  min-width: 0;
  flex: 1;
}
.sku-trigger-main {
  font-size: 12.5px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sku-trigger-sub {
  font-size: 11px;
  color: var(--xc-text-muted);
}
.sku-trigger-placeholder {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}
.sku-trigger-action {
  font-size: 12px;
  color: var(--el-color-primary);
  flex-shrink: 0;
}
</style>
