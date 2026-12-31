<template>
  <el-dialog
    :model-value="modelValue"
    title="新建销售订单"
    width="900px"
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
            关联销售合同：<strong class="mono">{{ linkedContract.contract_no }}</strong>（{{ linkedContract.title }} · 总额 {{ formatMoney(linkedContract.total_amount) }}）
          </span>
          <el-button link type="info" size="small" @click="linkedContract = null">解除关联</el-button>
        </div>
      </template>
    </el-alert>

    <el-alert
      v-if="idem.conflictNotice.value"
      type="warning"
      show-icon
      :closable="false"
      style="margin-bottom: 12px"
      :title="idem.conflictNotice.value"
    />

    <el-form ref="orderFormRef" :model="orderForm" :rules="orderRules" label-width="95px">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item label="订单渠道" required>
            <el-radio-group v-model="orderForm.order_channel" @change="onOrderChannelChange">
              <el-radio value="ONLINE">线上订单</el-radio>
              <el-radio value="OFFLINE">线下订单</el-radio>
            </el-radio-group>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="订单类型">
            <el-radio-group v-model="orderForm.order_type">
              <el-radio value="NORMAL">正常订单</el-radio>
              <el-radio value="BRUSH">刷单</el-radio>
            </el-radio-group>
          </el-form-item>
        </el-col>
      </el-row>

      <el-row :gutter="12">
        <el-col :span="8">
          <el-form-item label="来源店铺" prop="shop_id">
            <el-select
              v-model="orderForm.shop_id"
              placeholder="请选择启用中的店铺"
              style="width: 100%"
              @change="onOrderShopChange"
            >
              <el-option
                v-for="s in appStore.writableShops"
                :key="s.id"
                :label="`${s.shop_name} (${s.platform})`"
                :value="s.id"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="客户" prop="customer_id">
            <CustomerPicker
              v-model="orderForm.customer_id"
              default-pool-scope="PRIVATE"
              disable-public
              placeholder="点击分页搜索选择客户（必填）"
              :clearable="false"
              @change="onOrderCustomerChange"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item
            v-if="orderForm.order_channel === 'ONLINE'"
            label="线上订单号"
            prop="platform_order_no"
          >
            <el-input
              v-model="orderForm.platform_order_no"
              maxlength="64"
              placeholder="必填，直接作为系统订单号"
            />
          </el-form-item>
          <el-form-item v-else label="订单号">
            <el-input model-value="提交后系统自动生成" disabled />
          </el-form-item>
        </el-col>
      </el-row>

      <el-row :gutter="12">
        <el-col :span="8">
          <el-form-item label="收货人">
            <el-input v-model="orderForm.consignee" maxlength="50" placeholder="选填，选客户自动带出" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="收货电话">
            <el-input v-model="orderForm.consignee_phone" maxlength="20" placeholder="选填" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item label="订单备注">
            <el-input v-model="orderForm.remark" maxlength="500" placeholder="如：发顺丰、附质检单等" />
          </el-form-item>
        </el-col>
      </el-row>

      <el-form-item label="收货地址">
        <AddressInput v-model="orderForm.consignee_address" layout="inline" />
      </el-form-item>

      <el-form-item label="收款方式">
        <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap">
          <el-radio-group v-model="orderForm.paid">
            <el-radio-button :value="true">现结已收款</el-radio-button>
            <el-radio-button :value="false">
              {{ effectiveCustomerSettlement === "MONTHLY" ? "月结挂账" : "临时挂账" }}
            </el-radio-button>
          </el-radio-group>
          <el-tag
            v-if="selectedCustomerCredit?.settlement_type === 'MONTHLY'"
            :type="selectedCustomerCredit.has_overdue || isProjectedOverLimit ? 'danger' : 'warning'"
            size="small"
          >
            月结（次月{{ selectedCustomerCredit.monthly_due_day === 31 ? "底" : `${selectedCustomerCredit.monthly_due_day}日` }}结清）
            · 当前欠款 {{ formatMoney(selectedCustomerCredit.unpaid_amount) }}
            <template v-if="Number(selectedCustomerCredit.credit_limit) > 0">
              / 额度 {{ formatMoney(selectedCustomerCredit.credit_limit) }}
            </template>
            <template v-if="selectedCustomerCredit.has_overdue">
              · 已逾期 {{ formatMoney(selectedCustomerCredit.overdue_amount) }}
            </template>
          </el-tag>
        </div>
      </el-form-item>

      <el-alert
        v-if="
          !orderForm.paid &&
          selectedCustomerCredit?.settlement_type === 'MONTHLY' &&
          (selectedCustomerCredit.has_overdue || isProjectedOverLimit)
        "
        type="error"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
        :title="
          selectedCustomerCredit.has_overdue
            ? `该客户存在 ${selectedCustomerCredit.overdue_count} 笔逾期未结款项（共 ${formatMoney(selectedCustomerCredit.overdue_amount)}），普通业务员将被拦截下单，仅管理员或财务可放行`
            : `加上本单后客户欠款将超出授信额度 ${formatMoney(selectedCustomerCredit.credit_limit)}，普通业务员将被拦截下单，仅管理员或财务可放行或调额`
        "
      />

      <div class="order-items-header">
        <span class="order-items-title">
          订单商品明细
          <el-tag size="small" type="info" effect="plain" style="margin-left: 6px">
            已选 {{ orderForm.items.filter((i) => i.sku_id).length }} 个 SKU
          </el-tag>
        </span>
        <el-button type="primary" plain size="small" icon="Plus" @click="openSkuPickerMultiple">
          从原料库选择 / 批量添加
        </el-button>
      </div>

      <el-table :data="orderForm.items" size="small" border style="margin-bottom: 10px">
        <template #empty>
          <div class="order-items-empty">
            <span>暂未选择原料，支持全库搜索、按品名分组及批量勾选</span>
            <el-button type="primary" size="small" icon="Plus" @click="openSkuPickerMultiple">
              选择原料 SKU
            </el-button>
          </div>
        </template>
        <el-table-column label="已选原料 / SKU" min-width="255">
          <template #default="{ row, $index }">
            <div v-if="row.sku_id" class="selected-sku-cell">
              <div class="selected-sku-top">
                <strong class="selected-sku-name">{{ skuById(row.sku_id)?.product_name || row.product_name || `SKU #${row.sku_id}` }}</strong>
                <el-tag size="small" effect="plain">{{ skuById(row.sku_id)?.package_size || row.package_size || "-" }}</el-tag>
                <el-tag
                  v-if="Number(skuById(row.sku_id)?.available_qty || 0) > 0"
                  size="small"
                  type="success"
                  effect="light"
                >
                  现货 {{ formatQtyNumber(skuById(row.sku_id)?.available_qty) }}
                </el-tag>
                <el-tag v-else size="small" type="warning" effect="plain">暂无库存</el-tag>
              </div>
              <div class="selected-sku-sub">
                <span class="mono">{{ skuById(row.sku_id)?.sku_code || row.sku_code || "-" }}</span>
                <span v-if="skuById(row.sku_id)?.purity">· {{ skuById(row.sku_id)?.purity }}</span>
                <el-button link type="primary" size="small" @click="openSkuPickerSingle($index)">更换</el-button>
              </div>
            </div>
            <el-button v-else link type="primary" size="small" @click="openSkuPickerSingle($index)">
              + 点击选择原料 SKU
            </el-button>
          </template>
        </el-table-column>
        <el-table-column label="实时底价" width="135" align="right">
          <template #default="{ row }">
            <span style="color: var(--xc-positive); font-weight: 600">
              ¥{{ scaledCostPreview(row).toFixed(4) }}
            </span>
            <span v-if="row.unit || row.base_unit" style="font-size: 11px; color: var(--xc-text-muted)">
              /{{ row.unit || row.base_unit }}
            </span>
            <div style="font-size: 11px; color: var(--xc-text-muted)">
              <template v-if="row.base_unit && row.unit && !isSameUnit(row.unit, row.base_unit)">
                基准 ¥{{ Number(row.cost_preview || 0).toFixed(2) }}/{{ row.base_unit }}
              </template>
              <template v-else>
                {{ COST_SOURCE_LABEL[row.cost_source] || row.cost_source || "暂无底价" }}
              </template>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="数量 / 单位" width="225">
          <template #default="{ row }">
            <SpecQtyInput
              v-model:quantity="row.quantity"
              v-model:unit="row.unit"
              :step="1"
              :sku-meta="{ base_unit: row.base_unit, aux_unit: row.aux_unit, unit_conversion: row.unit_conversion }"
              @update:unit="onLineUnitChange(row)"
            />
          </template>
        </el-table-column>
        <el-table-column label="行性质 / 原因" width="168">
          <template #default="{ row }">
            <el-select v-model="row.line_type" size="small" style="width: 100%" @change="onLineTypeChange(row)">
              <el-option label="普通销售" value="NORMAL" />
              <el-option label="随货赠品" value="GIFT" />
              <el-option label="随单样品" value="SAMPLE" />
              <el-option label="赔偿补发" value="COMP" />
            </el-select>
            <el-input
              v-if="isFreeLine(row)"
              v-model="row.line_reason"
              size="small"
              maxlength="255"
              placeholder="必填：赠送/样品/赔偿原因"
              style="margin-top: 4px"
            />
          </template>
        </el-table-column>
        <el-table-column label="加价 (+¥)" width="115">
          <template #default="{ row }">
            <el-input-number
              v-model="row.markup_amount"
              :step="10"
              :precision="4"
              :disabled="isFreeLine(row)"
              size="small"
              controls-position="right"
              style="width: 95px"
              @change="onMarkupChange(row)"
            />
          </template>
        </el-table-column>
        <el-table-column label="成交单价 (¥)" width="125">
          <template #default="{ row }">
            <el-input-number
              v-model="row.unit_price"
              :min="0"
              :precision="4"
              :disabled="isFreeLine(row)"
              size="small"
              controls-position="right"
              style="width: 105px"
              @change="onUnitPriceChange(row)"
            />
            <div v-if="isFreeLine(row)" style="font-size: 11px; color: var(--xc-text-muted)">
              0 元{{ freeLineLabel(row.line_type) }}行
            </div>
          </template>
        </el-table-column>
        <el-table-column label="行预估毛利" width="115" align="right">
          <template #default="{ row }">
            <template v-if="isFreeLine(row)">
              <span style="color: var(--xc-negative); font-weight: 600">
                成本 {{ formatMoney(-lineProfit(row)) }}
              </span>
              <div style="font-size: 11px; color: var(--xc-text-muted)">
                {{ freeLineLabel(row.line_type) }}不计收入
              </div>
            </template>
            <template v-else>
              <span :style="{ color: lineProfit(row) < 0 ? 'var(--xc-negative)' : 'var(--xc-positive)', fontWeight: 600 }">
                {{ formatMoney(lineProfit(row)) }}
              </span>
              <div v-if="row.unit_price < scaledCostPreview(row) - 1e-6" style="font-size: 11px; color: var(--xc-negative)">
                低于底价
              </div>
            </template>
          </template>
        </el-table-column>
        <el-table-column width="54" align="center">
          <template #default="{ $index }">
            <el-button link type="danger" @click="orderForm.items.splice($index, 1)">删</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div style="display: flex; justify-content: space-between; align-items: center">
        <el-button size="small" @click="openSkuPickerMultiple">+ 继续添加原料</el-button>
        <div style="font-size: 13px">
          成交总额：<strong>{{ formatMoney(orderTotalAmount) }}</strong>
          <span style="margin-left: 16px">
            快照预估毛利：
            <strong :style="{ color: orderTotalProfit < 0 ? 'var(--xc-negative)' : 'var(--xc-positive)' }">
              {{ formatMoney(orderTotalProfit) }}
            </strong>
          </span>
        </div>
      </div>
    </el-form>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="submitOrder">确认下单</el-button>
    </template>

    <SkuPickerDialog
      v-model="skuPickerVisible"
      :catalog="skuCatalog"
      :mode="skuPickerMode"
      :existing-sku-ids="orderExistingSkuIds"
      :current-sku-id="skuPickerCurrentId"
      @confirm="onSkuPickerConfirm"
    />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { contractApi } from "@/api/contract";
import { orderApi, type OrderCreateItemPayload } from "@/api/order";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import AddressInput from "@/components/AddressInput.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import SpecQtyInput from "@/components/SpecQtyInput.vue";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import type { ContractDetail, Customer, CustomerCreditSummary, SkuCostItem } from "@/types/api";
import { COST_SOURCE_LABEL, formatMoney } from "@/utils/format";
import { formatQtyNumber, isSameUnit, skuUnitScaleFactor } from "@/utils/unit";

interface OrderLineDraft {
  sku_id: number | undefined;
  product_name?: string;
  sku_code?: string;
  package_size?: string;
  cost_preview: number;
  cost_source: string;
  base_unit: string;
  aux_unit: string;
  unit_conversion: number;
  quantity: number;
  unit: string;
  prev_unit: string;
  markup_amount: number;
  unit_price: number;
  pricing_mode: "markup" | "unit_price";
  line_type: "NORMAL" | "GIFT" | "SAMPLE" | "COMP";
  line_reason: string;
}

const props = defineProps<{
  modelValue: boolean;
  initialCustomerId?: number | null;
  initialContractId?: number | null;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "success"): void;
}>();

const appStore = useAppStore();
const idem = useIdempotencyToken("sales_order_create");
const creditLoader = useLatestAsync();

const submitting = ref(false);
const orderFormRef = ref<FormInstance>();
const skuCatalog = ref<SkuCostItem[]>([]);
const extraSkuMap = ref<Map<number, SkuCostItem>>(new Map());
const selectedCustomerCredit = ref<CustomerCreditSummary | null>(null);
const selectedCustomerSettlement = ref<"PREPAID" | "MONTHLY">("PREPAID");
const linkedContract = ref<ContractDetail | null>(null);
const lastAutoConsignee = ref("");
const lastAutoPhone = ref("");

const FREE_LINE_TYPES = new Set(["GIFT", "SAMPLE", "COMP"]);
const isFreeLine = (row: { line_type?: string }) =>
  Boolean(row.line_type && FREE_LINE_TYPES.has(row.line_type));

function freeLineLabel(t?: string) {
  if (t === "GIFT") return "赠品";
  if (t === "SAMPLE") return "样品";
  if (t === "COMP") return "赔偿";
  return "";
}

function makeEmptyLine(): OrderLineDraft {
  return {
    sku_id: undefined,
    cost_preview: 0,
    cost_source: "",
    base_unit: "kg",
    aux_unit: "",
    unit_conversion: 1,
    quantity: 1,
    unit: "kg",
    prev_unit: "kg",
    markup_amount: 50,
    unit_price: 50,
    pricing_mode: "markup",
    line_type: "NORMAL",
    line_reason: "",
  };
}

const orderForm = reactive({
  shop_id: undefined as number | undefined,
  order_channel: "ONLINE" as "ONLINE" | "OFFLINE",
  customer_id: undefined as number | undefined,
  order_type: "NORMAL" as "NORMAL" | "BRUSH",
  platform_order_no: "",
  consignee: "",
  consignee_phone: "",
  consignee_address: "",
  remark: "",
  paid: true,
  items: [] as OrderLineDraft[],
});

const orderRules = computed<FormRules>(() => ({
  shop_id: [{ required: true, message: "请选择来源店铺", trigger: "change" }],
  customer_id: [{ required: true, message: "请选择客户", trigger: "change" }],
  platform_order_no:
    orderForm.order_channel === "ONLINE"
      ? [
          {
            required: true,
            validator: (_rule, value: string, callback) => {
              if (!String(value || "").trim()) {
                callback(new Error("线上订单必须填写线上订单号"));
              } else {
                callback();
              }
            },
            trigger: ["blur", "change"],
          },
        ]
      : [],
}));

const effectiveCustomerSettlement = computed(
  () => selectedCustomerCredit.value?.settlement_type || selectedCustomerSettlement.value,
);

const orderTotalAmount = computed(() =>
  Number(
    orderForm.items
      .reduce(
        (acc, it) =>
          acc + Math.round(Number(it.quantity || 0) * Number(it.unit_price || 0) * 100) / 100,
        0,
      )
      .toFixed(2),
  ),
);

const orderTotalProfit = computed(() =>
  orderForm.items.reduce((acc, it) => acc + lineProfit(it), 0),
);

const isProjectedOverLimit = computed(() => {
  const cs = selectedCustomerCredit.value;
  if (!cs || cs.settlement_type !== "MONTHLY") return false;
  const limit = Number(cs.credit_limit || 0);
  if (limit <= 0) return false;
  return Number(cs.unpaid_amount || 0) + orderTotalAmount.value > limit;
});

const skuCatalogMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  skuCatalog.value.forEach((c) => m.set(c.sku_id, c));
  extraSkuMap.value.forEach((c, id) => m.set(id, c));
  return m;
});

function skuById(skuId?: number): SkuCostItem | undefined {
  return skuId ? skuCatalogMap.value.get(skuId) : undefined;
}

function scaledCostPreview(row: OrderLineDraft): number {
  const baseCost = Number(row.cost_preview || 0);
  if (!row.base_unit || !row.unit || isSameUnit(row.unit, row.base_unit)) {
    return baseCost;
  }
  const factor = skuUnitScaleFactor(row.unit, row.base_unit, {
    base_unit: row.base_unit,
    aux_unit: row.aux_unit,
    unit_conversion: row.unit_conversion,
  });
  if (factor === null) return baseCost;
  return Number((baseCost * factor).toFixed(4));
}

function lineProfit(row: OrderLineDraft): number {
  return (Number(row.unit_price || 0) - scaledCostPreview(row)) * Number(row.quantity || 0);
}

const skuPickerVisible = ref(false);
const skuPickerMode = ref<"multiple" | "single">("multiple");
const skuPickerRowIndex = ref<number | null>(null);
const skuPickerCurrentId = computed(() => {
  if (skuPickerMode.value !== "single" || skuPickerRowIndex.value === null) return undefined;
  return orderForm.items[skuPickerRowIndex.value]?.sku_id;
});
const orderExistingSkuIds = computed(() =>
  orderForm.items.map((it) => it.sku_id).filter((id): id is number => Boolean(id)),
);

function openSkuPickerMultiple() {
  skuPickerMode.value = "multiple";
  skuPickerRowIndex.value = null;
  skuPickerVisible.value = true;
}

function openSkuPickerSingle(rowIndex: number) {
  skuPickerMode.value = "single";
  skuPickerRowIndex.value = rowIndex;
  skuPickerVisible.value = true;
}

function applySkuItem(row: OrderLineDraft, item: SkuCostItem) {
  extraSkuMap.value.set(item.sku_id, item);
  row.sku_id = item.sku_id;
  row.product_name = item.product_name;
  row.sku_code = item.sku_code;
  row.package_size = item.package_size;
  row.cost_preview = Number(item.cost_price || 0);
  row.cost_source = item.cost_source || "NONE";
  row.base_unit = item.base_unit || "kg";
  row.aux_unit = item.aux_unit || "";
  row.unit_conversion = Number(item.unit_conversion || 1) || 1;
  row.unit = row.base_unit;
  row.prev_unit = row.base_unit;
  if (isFreeLine(row)) {
    row.markup_amount = 0;
    row.unit_price = 0;
    return;
  }
  row.pricing_mode = row.cost_source !== "NONE" ? "markup" : "unit_price";
  row.unit_price = Number((scaledCostPreview(row) + Number(row.markup_amount || 0)).toFixed(4));
}

function onSkuPickerConfirm(picked: SkuCostItem[]) {
  if (!picked.length) return;
  if (skuPickerMode.value === "single" && skuPickerRowIndex.value !== null) {
    const row = orderForm.items[skuPickerRowIndex.value];
    if (row) applySkuItem(row, picked[0]);
    return;
  }
  orderForm.items = orderForm.items.filter((it) => Boolean(it.sku_id));
  let added = 0;
  let incremented = 0;
  for (const item of picked) {
    const existing = orderForm.items.find((row) => row.sku_id === item.sku_id);
    if (existing) {
      existing.quantity = Number((Number(existing.quantity || 0) + 1).toFixed(4));
      incremented += 1;
    } else {
      const line = makeEmptyLine();
      applySkuItem(line, item);
      orderForm.items.push(line);
      added += 1;
    }
  }
  if (added && incremented) {
    ElMessage.success(`已新增 ${added} 个 SKU，并将 ${incremented} 个已有 SKU 数量各 +1`);
  } else if (added) {
    ElMessage.success(`已加入 ${added} 个原料 SKU`);
  } else if (incremented) {
    ElMessage.success(`已将 ${incremented} 个已有 SKU 数量各 +1`);
  }
}

function onLineTypeChange(row: OrderLineDraft) {
  if (isFreeLine(row)) {
    row.unit_price = 0;
    row.markup_amount = 0;
  } else {
    row.line_reason = "";
    row.pricing_mode = row.cost_source !== "NONE" ? "markup" : "unit_price";
    row.markup_amount = 0;
    row.unit_price = Number(scaledCostPreview(row).toFixed(4));
  }
}

function onLineUnitChange(row: OrderLineDraft) {
  const scaled = scaledCostPreview(row);
  if (isFreeLine(row)) {
    row.prev_unit = row.unit || row.base_unit;
    row.markup_amount = 0;
    row.unit_price = 0;
    return;
  }
  if (row.prev_unit && row.unit && !isSameUnit(row.unit, row.prev_unit)) {
    const deltaFactor = skuUnitScaleFactor(row.unit, row.prev_unit, {
      base_unit: row.base_unit,
      aux_unit: row.aux_unit,
      unit_conversion: row.unit_conversion,
    });
    if (deltaFactor !== null && deltaFactor > 0) {
      row.markup_amount = Number((Number(row.markup_amount || 0) * deltaFactor).toFixed(4));
    }
  }
  row.prev_unit = row.unit || row.base_unit;
  row.unit_price = Number((scaled + Number(row.markup_amount || 0)).toFixed(4));
}

function onMarkupChange(row: OrderLineDraft) {
  row.pricing_mode = row.cost_source !== "NONE" ? "markup" : "unit_price";
  row.unit_price = Number((scaledCostPreview(row) + Number(row.markup_amount || 0)).toFixed(4));
}

function onUnitPriceChange(row: OrderLineDraft) {
  row.pricing_mode = "unit_price";
  row.markup_amount = Number((Number(row.unit_price || 0) - scaledCostPreview(row)).toFixed(4));
}

function onOrderShopChange() {
  const shop = appStore.shopMap.get(orderForm.shop_id || -1);
  if (shop) {
    orderForm.order_channel = shop.platform === "OFFLINE" ? "OFFLINE" : "ONLINE";
  }
  orderFormRef.value?.clearValidate("platform_order_no");
}

function onOrderChannelChange() {
  if (orderForm.order_channel === "OFFLINE") {
    orderForm.platform_order_no = "";
  }
  orderFormRef.value?.clearValidate("platform_order_no");
}

async function onOrderCustomerChange(customer: Customer | null) {
  creditLoader.cancel();
  selectedCustomerCredit.value = null;
  selectedCustomerSettlement.value =
    customer?.settlement_type === "MONTHLY" ? "MONTHLY" : "PREPAID";
  if (!customer) return;

  // Update consignee/phone if empty OR still holding previous auto-filled customer value
  if (!orderForm.consignee || orderForm.consignee === lastAutoConsignee.value) {
    orderForm.consignee = customer.contact_person || "";
    lastAutoConsignee.value = orderForm.consignee;
  }
  if (!orderForm.consignee_phone || orderForm.consignee_phone === lastAutoPhone.value) {
    orderForm.consignee_phone = (customer.phone || "").slice(0, 20);
    lastAutoPhone.value = orderForm.consignee_phone;
  }
  orderForm.paid = customer.settlement_type !== "MONTHLY";

  const { seq, signal } = creditLoader.next();
  try {
    const cs = await partnerApi.getCreditSummary(customer.id, { silent: true, signal });
    if (!creditLoader.isLatest(seq) || orderForm.customer_id !== customer.id) return;
    selectedCustomerCredit.value = cs;
    if (cs.settlement_type === "MONTHLY") {
      selectedCustomerSettlement.value = "MONTHLY";
      orderForm.paid = false;
    }
  } catch {
    // Backend still enforces authoritative credit check on submit
  }
}

async function onOpen() {
  idem.reset("sales_order_create");
  idem.prefetch();
  creditLoader.cancel();

  const defaultShop = appStore.writableShops[0];
  orderForm.shop_id = defaultShop?.id;
  orderForm.order_channel = defaultShop?.platform === "OFFLINE" ? "OFFLINE" : "ONLINE";
  orderForm.customer_id = undefined;
  orderForm.order_type = "NORMAL";
  orderForm.platform_order_no = "";
  orderForm.consignee = "";
  orderForm.consignee_phone = "";
  orderForm.consignee_address = "";
  orderForm.remark = "";
  orderForm.paid = true;
  orderForm.items = [];
  selectedCustomerCredit.value = null;
  selectedCustomerSettlement.value = "PREPAID";
  linkedContract.value = null;
  lastAutoConsignee.value = "";
  lastAutoPhone.value = "";

  try {
    skuCatalog.value = await productApi.listSkuCostCatalog({ limit: 500 });
  } catch {
    skuCatalog.value = appStore.skus;
  }

  if (props.initialContractId) {
    try {
      const ct = await contractApi.get(props.initialContractId, { silent: true });
      if (ct.direction === "SALES") {
        linkedContract.value = ct;
        if (ct.shop_id && appStore.writableShops.some((s) => s.id === ct.shop_id)) {
          orderForm.shop_id = ct.shop_id;
          onOrderShopChange();
        }
        if (ct.customer_id) {
          orderForm.customer_id = ct.customer_id;
          const cust = await partnerApi.getCustomer(ct.customer_id, { silent: true }).catch(() => null);
          if (cust) await onOrderCustomerChange(cust);
        }
        if (ct.delivery_contact) {
          orderForm.consignee = ct.delivery_contact;
          lastAutoConsignee.value = ct.delivery_contact;
        }
        if (ct.delivery_phone) {
          orderForm.consignee_phone = ct.delivery_phone.slice(0, 20);
          lastAutoPhone.value = orderForm.consignee_phone;
        }
        if (ct.delivery_address) {
          orderForm.consignee_address = ct.delivery_address;
        }
        orderForm.paid = ct.settlement_type !== "MONTHLY";
        orderForm.remark = ct.remark || `关联销售合同 ${ct.contract_no}`;
        const lines: OrderLineDraft[] = [];
        for (const item of ct.items || []) {
          if (!item.sku_id) continue;
          const line = makeEmptyLine();
          const sku = skuById(item.sku_id);
          if (sku) {
            applySkuItem(line, sku);
          } else {
            line.sku_id = item.sku_id;
            line.product_name = item.product_name;
            line.sku_code = item.sku_code;
            line.package_size = item.package_size;
            line.base_unit = item.unit || "kg";
          }
          line.quantity = Number(item.quantity || 1);
          line.unit = item.unit || line.base_unit || "kg";
          line.prev_unit = line.unit;
          line.unit_price = Number(item.unit_price || 0);
          line.pricing_mode = "unit_price";
          line.markup_amount = Number((line.unit_price - scaledCostPreview(line)).toFixed(4));
          lines.push(line);
        }
        if (lines.length) {
          orderForm.items = lines;
        }
      }
    } catch {
      linkedContract.value = null;
    }
    return;
  }

  if (props.initialCustomerId) {
    orderForm.customer_id = props.initialCustomerId;
    try {
      const cust = await partnerApi.getCustomer(props.initialCustomerId, { silent: true });
      if (cust.owner_shop_id && appStore.writableShops.some((s) => s.id === cust.owner_shop_id)) {
        orderForm.shop_id = cust.owner_shop_id;
        const matchedShop = appStore.writableShops.find((s) => s.id === cust.owner_shop_id);
        if (matchedShop) {
          orderForm.order_channel = matchedShop.platform === "OFFLINE" ? "OFFLINE" : "ONLINE";
        }
      }
      await onOrderCustomerChange(cust);
    } catch {
      // Fall back to manual selection
    }
  }
}

function onClosed() {
  creditLoader.cancel();
  idem.reset("sales_order_create");
  orderFormRef.value?.clearValidate();
}

async function submitOrder() {
  const valid = await orderFormRef.value?.validate().catch(() => false);
  if (!valid || !orderForm.shop_id || !orderForm.customer_id) return;

  const platformOrderNo = orderForm.platform_order_no.trim();
  if (orderForm.order_channel === "ONLINE" && !platformOrderNo) {
    ElMessage.warning("线上订单必须填写线上订单号");
    return;
  }
  const pickedItems = orderForm.items.filter((i) => i.sku_id);
  if (!pickedItems.length) {
    ElMessage.warning("请至少选择一个 SKU 商品");
    return;
  }
  if (pickedItems.every((i) => i.line_type === "COMP")) {
    ElMessage.warning("整单均为赔偿/补发行(COMP)的 0 元补发单必须关联原销售单，请从原订单点击「补发」创建");
    return;
  }

  for (const i of pickedItems) {
    if (isFreeLine(i) && !(i.line_reason || "").trim()) {
      ElMessage.warning(`${freeLineLabel(i.line_type)}行必须填写原因（如随货赠送、随单样品、破损赔偿）`);
      return;
    }
    const unit = (i.unit || i.base_unit || "").trim();
    if (
      i.base_unit &&
      unit &&
      skuUnitScaleFactor(unit, i.base_unit, {
        base_unit: i.base_unit,
        aux_unit: i.aux_unit,
        unit_conversion: i.unit_conversion,
      }) === null
    ) {
      ElMessage.warning(
        `商品「${i.product_name || i.sku_code || `SKU#${i.sku_id}`}」所选单位「${unit}」与基准单位「${i.base_unit}」无法换算，请更换兼容单位`,
      );
      return;
    }
  }

  const validItems: OrderCreateItemPayload[] = pickedItems.map((i) => {
    const unit = (i.unit || i.base_unit || "").trim().slice(0, 20);
    if (isFreeLine(i)) {
      return {
        sku_id: i.sku_id as number,
        quantity: i.quantity,
        unit,
        line_type: i.line_type,
        line_reason: i.line_reason.trim(),
      };
    }
    const canUseBackendMarkup = i.pricing_mode === "markup" && i.cost_source !== "NONE";
    return canUseBackendMarkup
      ? {
          sku_id: i.sku_id as number,
          quantity: i.quantity,
          unit,
          markup_amount: i.markup_amount,
        }
      : {
          sku_id: i.sku_id as number,
          quantity: i.quantity,
          unit,
          unit_price: i.unit_price,
        };
  });

  submitting.value = true;
  try {
    const key = await idem.ensure("sales_order_create").catch(() => "");
    const created = await orderApi.create({
      shop_id: orderForm.shop_id,
      order_channel: orderForm.order_channel,
      customer_id: orderForm.customer_id,
      order_type: orderForm.order_type,
      platform_order_no: orderForm.order_channel === "ONLINE" ? platformOrderNo : "",
      consignee: orderForm.consignee.trim(),
      consignee_phone: orderForm.consignee_phone.trim(),
      consignee_address: orderForm.consignee_address.trim(),
      remark: orderForm.remark.trim(),
      paid: orderForm.paid,
      ...(orderForm.paid ? { settlement_type: "PREPAID" } : {}),
      contract_id: linkedContract.value?.id ?? undefined,
      idempotency_key: key || undefined,
      items: validItems,
    });
    idem.reset("sales_order_create");
    ElMessage.success(`销售订单已创建，订单号：${created.order_no}`);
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
.order-items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
}
.order-items-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}
.order-items-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 20px 12px;
  font-size: 12.5px;
  color: var(--xc-text-muted);
}
.selected-sku-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
  line-height: 1.35;
}
.selected-sku-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.selected-sku-name {
  font-size: 13px;
  color: var(--xc-text);
}
.selected-sku-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--xc-text-muted);
}
</style>
