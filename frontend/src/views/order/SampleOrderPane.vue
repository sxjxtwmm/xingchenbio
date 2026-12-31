<template>
  <div>
    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input
          v-model="sampleKeyword"
          placeholder="搜索打样单号 / 快递单号"
          clearable
          style="width: 220px"
          @keyup.enter="searchSamples"
        />
        <el-select
          v-model="sampleStatusFilter"
          placeholder="全部状态"
          clearable
          style="width: 130px"
          @change="searchSamples"
        >
          <el-option v-for="(cfg, key) in SAMPLE_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
        </el-select>
        <el-button @click="searchSamples">查询</el-button>
        <el-button
          v-if="sampleKeyword.trim() || sampleStatusFilter"
          link
          type="info"
          @click="sampleKeyword = ''; sampleStatusFilter = ''; searchSamples()"
        >
          重置
        </el-button>
      </div>
      <div class="page-toolbar-actions">
        <el-button v-perm="'fulfillment:sample'" type="primary" icon="Plus" @click="openSampleDialog">
          新建打样申请
        </el-button>
      </div>
    </div>

    <ConfigurableTable
      table-key="sample.list"
      :data="samples"
      v-loading="sampleLoading"
      stripe
      size="small"
      :action-default-width="235"
      empty-text="暂无打样申请"
    >
      <el-table-column prop="sample_no" label="打样单号" min-width="155" class-name="mono" />
      <el-table-column label="客户" min-width="130" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
      </el-table-column>
      <el-table-column label="店铺" min-width="120" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.shopName(row.shop_id, row.shop_name) }}</template>
      </el-table-column>
      <el-table-column label="打样品项" min-width="220" show-overflow-tooltip>
        <template #default="{ row }">
          <el-tag size="small" type="info" style="margin-right: 6px">
            {{ row.items?.length || row.item_count || 0 }} 品
          </el-tag>
          <span>{{ formatSampleItemsSummary(row.items) }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="tracking_no" label="快递单号" width="140" class-name="mono" />
      <el-table-column label="样品费合计" width="105" align="right">
        <template #default="{ row }">{{ formatMoney(row.sample_fee) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="95" align="center">
        <template #default="{ row }">
          <el-tag :type="SAMPLE_STATUS_MAP[row.status]?.type || 'info'" size="small">
            {{ SAMPLE_STATUS_MAP[row.status]?.label || row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="235" fixed="right" align="center">
        <template #default="{ row }">
          <el-button
            v-if="row.status === 'INIT' && authStore.hasPerm('fulfillment:sample')"
            link
            type="warning"
            size="small"
            :loading="rowLock.isBusy(row.id)"
            @click="startProcessingSample(row)"
          >
            制作中
          </el-button>
          <el-button
            v-if="['INIT', 'PROCESSING'].includes(row.status) && canShipSample"
            link
            type="primary"
            size="small"
            @click="openShipSampleDialog(row)"
          >
            寄出
          </el-button>
          <el-button
            v-if="row.status === 'SHIPPED' && authStore.hasPerm('fulfillment:sample')"
            link
            type="success"
            size="small"
            :loading="rowLock.isBusy(row.id)"
            @click="finishSample(row)"
          >
            完成
          </el-button>
          <el-button link type="info" size="small" @click="openSampleDetail(row.id)">详情</el-button>
          <template
            v-if="
              (['INIT', 'PROCESSING'].includes(row.status) && authStore.hasPerm('fulfillment:sample')) ||
              (row.status === 'SHIPPED' && canShipSample)
            "
          >
            <span class="action-sep" aria-hidden="true" />
            <el-button
              link
              type="danger"
              size="small"
              :loading="rowLock.isBusy(row.id)"
              @click="cancelSample(row)"
            >
              取消
            </el-button>
          </template>
        </template>
      </el-table-column>
    </ConfigurableTable>

    <div class="page-pagination">
      <el-pagination
        v-model:current-page="samplePage"
        v-model:page-size="samplePageSize"
        :page-sizes="[20, 50, 100]"
        :total="sampleTotal"
        layout="total, sizes, prev, pager, next"
        @current-change="loadSamples"
        @size-change="searchSamples"
      />
    </div>

    <!-- Sample Dialog -->
    <el-dialog
      v-model="sampleDialog"
      title="新建客户打样申请（支持多品打样）"
      width="880px"
      @closed="sampleFormRef?.clearValidate()"
    >
      <el-form ref="sampleFormRef" :model="sampleForm" :rules="sampleRules" label-width="90px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="来源店铺" prop="shop_id">
              <el-select v-model="sampleForm.shop_id" placeholder="请选择启用中的店铺" style="width: 100%">
                <el-option v-for="s in appStore.writableShops" :key="s.id" :label="s.shop_name" :value="s.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户" prop="customer_id">
              <CustomerPicker
                v-model="sampleForm.customer_id"
                default-pool-scope="PRIVATE"
                disable-public
                placeholder="点击分页搜索选择客户"
                @change="onSampleCustomerChange"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="收货人">
              <el-input v-model="sampleForm.consignee" maxlength="50" placeholder="选填，选客户自动带出" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="收货电话">
              <el-input v-model="sampleForm.consignee_phone" maxlength="32" placeholder="选填" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="收货地址">
          <AddressInput v-model="sampleForm.consignee_address" layout="inline" />
        </el-form-item>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="样品费合计">
              <strong style="font-size: 16px; color: var(--xc-primary)">
                {{ formatMoney(sampleTotalFee) }}
              </strong>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="出库仓库">
              <el-select v-model="sampleForm.warehouse_id" placeholder="寄出需选择仓库以扣减库存" clearable style="width: 100%">
                <el-option v-for="w in appStore.activeWarehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="寄样运费">
              <el-input-number v-model="sampleForm.shipping_fee" :min="0" :precision="2" :value-on-clear="0" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="物流公司">
              <el-select
                v-model="sampleForm.logistics_company"
                clearable
                :disabled="!canShipSample"
                placeholder="直发时选填"
                style="width: 100%"
              >
                <el-option v-for="c in LOGISTICS_COMPANY_OPTIONS" :key="c" :label="c" :value="c" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="快递单号">
              <el-input
                v-model="sampleForm.tracking_no"
                maxlength="64"
                :disabled="!canShipSample"
                :placeholder="canShipSample ? '填写后直接寄出并扣库' : '由仓管寄出时填写'"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="备注">
              <el-input v-model="sampleForm.remark" maxlength="500" placeholder="选填，如包装要求" />
            </el-form-item>
          </el-col>
        </el-row>

        <div class="sample-items-header">
          <span class="sample-items-title">
            打样原料明细
            <el-tag size="small" type="info" effect="plain" style="margin-left: 6px">
              已选 {{ sampleForm.items.filter((i) => i.sku_id).length }} 个 SKU
            </el-tag>
          </span>
          <el-button type="primary" plain size="small" icon="Plus" @click="openSampleSkuPickerMultiple">
            从原料库选择 / 批量添加
          </el-button>
        </div>

        <el-table :data="sampleForm.items" size="small" border style="margin-bottom: 10px">
          <template #empty>
            <div class="sample-items-empty">
              <span>暂未选择打样原料，支持全库检索及批量勾选</span>
              <el-button type="primary" size="small" icon="Plus" @click="openSampleSkuPickerMultiple">
                选择原料 SKU
              </el-button>
            </div>
          </template>
          <el-table-column label="已选原料 / SKU" min-width="255">
            <template #default="{ row, $index }">
              <div v-if="row.sku_id" class="selected-sku-cell">
                <div class="selected-sku-top">
                  <strong class="selected-sku-name">
                    {{ sampleSkuById(row.sku_id)?.product_name || row.product_name || appStore.skuLabel(row.sku_id) }}
                  </strong>
                  <el-tag size="small" effect="plain">
                    {{ sampleSkuById(row.sku_id)?.package_size || row.package_size || "-" }}
                  </el-tag>
                </div>
                <div class="selected-sku-sub">
                  <span class="mono">{{ sampleSkuById(row.sku_id)?.sku_code || row.sku_code || `SKU#${row.sku_id}` }}</span>
                  <el-button link type="primary" size="small" @click="openSampleSkuPickerSingle($index)">更换</el-button>
                </div>
              </div>
              <el-button v-else link type="primary" size="small" @click="openSampleSkuPickerSingle($index)">
                + 点击选择原料 SKU
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="样品数量 / 单位" width="235">
            <template #default="{ row }">
              <SpecQtyInput
                v-model:quantity="row.quantity"
                v-model:unit="row.unit"
                :step="10"
                :sku-meta="{ base_unit: row.base_unit, aux_unit: row.aux_unit, unit_conversion: row.unit_conversion }"
              />
            </template>
          </el-table-column>
          <el-table-column label="样品费 (¥)" width="145">
            <template #default="{ row }">
              <el-input-number
                v-model="row.sample_fee"
                :min="0"
                :step="10"
                :precision="2"
                :value-on-clear="0"
                size="small"
                controls-position="right"
                placeholder="≥ 0"
                style="width: 120px"
              />
            </template>
          </el-table-column>
          <el-table-column width="55" align="center">
            <template #default="{ $index }">
              <el-button link type="danger" size="small" @click="sampleForm.items.splice($index, 1)">删</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button size="small" @click="openSampleSkuPickerMultiple">+ 继续添加打样品</el-button>
          <span style="font-size: 12px; color: var(--xc-text-muted)">
            当前共 {{ sampleForm.items.length }} 个打样品项 · 样品费合计 {{ formatMoney(sampleTotalFee) }}
          </span>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="sampleDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingSample" @click="submitSample">创建打样单</el-button>
      </template>
    </el-dialog>

    <!-- Ship Sample Dialog -->
    <el-dialog
      v-model="shipSampleDialog"
      :title="`寄出样品 - ${shipSampleForm.sample_no}`"
      width="460px"
      @closed="shipSampleFormRef?.clearValidate()"
    >
      <el-form ref="shipSampleFormRef" :model="shipSampleForm" :rules="shipSampleRules" label-width="88px">
        <el-form-item label="出库仓库" prop="warehouse_id">
          <el-select v-model="shipSampleForm.warehouse_id" placeholder="请选择启用中的出库仓库" style="width: 100%">
            <el-option v-for="w in appStore.activeWarehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="物流公司">
          <el-select v-model="shipSampleForm.logistics_company" clearable placeholder="选填" style="width: 100%">
            <el-option v-for="c in LOGISTICS_COMPANY_OPTIONS" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="快递单号">
          <el-input v-model="shipSampleForm.tracking_no" maxlength="64" placeholder="选填，填写物流运单号" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="shipSampleForm.remark" maxlength="500" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="shipSampleDialog = false">取消</el-button>
        <el-button type="primary" :loading="shippingSample" @click="submitShipSample">确认寄出并扣库</el-button>
      </template>
    </el-dialog>

    <!-- Sample Detail Drawer -->
    <el-drawer v-model="sampleDetailDrawer" :title="`打样单详情 - ${activeSample?.sample_no || ''}`" size="680px">
      <div v-loading="detailLoading">
        <template v-if="activeSample">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
            <el-descriptions-item label="打样单号">{{ activeSample.sample_no }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="SAMPLE_STATUS_MAP[activeSample.status]?.type || 'info'" size="small">
                {{ SAMPLE_STATUS_MAP[activeSample.status]?.label || activeSample.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="客户">
              {{ appStore.customerName(activeSample.customer_id, activeSample.customer_name) }}
            </el-descriptions-item>
            <el-descriptions-item label="来源店铺">
              {{ appStore.shopName(activeSample.shop_id, activeSample.shop_name) }}
            </el-descriptions-item>
            <el-descriptions-item label="出库仓库">
              {{ appStore.warehouseName(activeSample.warehouse_id, activeSample.warehouse_name) }}
            </el-descriptions-item>
            <el-descriptions-item label="负责销售">
              {{ appStore.employeeName(activeSample.employee_id, activeSample.employee_name) }}
            </el-descriptions-item>
            <el-descriptions-item label="样品费合计">{{ formatMoney(activeSample.sample_fee) }}</el-descriptions-item>
            <el-descriptions-item label="运费">{{ formatMoney(activeSample.shipping_fee) }}</el-descriptions-item>
            <el-descriptions-item label="物流公司">{{ activeSample.logistics_company || "-" }}</el-descriptions-item>
            <el-descriptions-item label="快递单号">{{ activeSample.tracking_no || "-" }}</el-descriptions-item>
            <el-descriptions-item label="收货人 / 电话" :span="2">
              {{ activeSample.consignee || "-" }} {{ activeSample.consignee_phone || "" }}
            </el-descriptions-item>
            <el-descriptions-item label="收货地址" :span="2">{{ activeSample.consignee_address || "-" }}</el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ formatDateTime(activeSample.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="备注">{{ activeSample.remark || "-" }}</el-descriptions-item>
          </el-descriptions>

          <h4>打样品明细（共 {{ activeSample.items?.length || 0 }} 品）</h4>
          <el-table :data="activeSample.items || []" size="small" border stripe>
            <el-table-column prop="sku_code" label="SKU 编码" min-width="115" class-name="mono">
              <template #default="{ row }">{{ row.sku_code || `SKU #${row.sku_id}` }}</template>
            </el-table-column>
            <el-table-column prop="product_name" label="原料名称" min-width="140" show-overflow-tooltip>
              <template #default="{ row }">{{ row.product_name || "-" }}</template>
            </el-table-column>
            <el-table-column prop="package_size" label="规格" width="95">
              <template #default="{ row }">{{ row.package_size || "-" }}</template>
            </el-table-column>
            <el-table-column label="打样数量" width="115" align="right">
              <template #default="{ row }">{{ formatQtyNumber(row.quantity) }} {{ row.unit || row.base_unit || "" }}</template>
            </el-table-column>
            <el-table-column label="样品费" width="95" align="right">
              <template #default="{ row }">{{ formatMoney(row.sample_fee) }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>

    <SkuPickerDialog
      v-model="skuPickerVisible"
      :catalog="skuCatalog"
      :mode="skuPickerMode"
      :existing-sku-ids="sampleExistingSkuIds"
      :current-sku-id="skuPickerCurrentId"
      @confirm="onSampleSkuPickerConfirm"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import AddressInput from "@/components/AddressInput.vue";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import SpecQtyInput from "@/components/SpecQtyInput.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { Customer, SampleItem, SampleOrder, SkuCostItem } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  formatDateTime,
  formatMoney,
  LOGISTICS_COMPANY_OPTIONS,
  SAMPLE_STATUS_MAP,
} from "@/utils/format";
import { formatQtyNumber, skuUnitScaleFactor } from "@/utils/unit";

interface SampleItemDraft {
  sku_id: number | undefined;
  product_name?: string;
  sku_code?: string;
  package_size?: string;
  base_unit?: string;
  aux_unit?: string;
  unit_conversion?: string;
  quantity: number;
  unit: string;
  sample_fee: number;
}

const route = useRoute();
const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();
const listLoader = useLatestAsync();
const detailLoader = useLatestAsync();
const rowLock = useActionLock();

const canShipSample = computed(
  () =>
    authStore.hasPerm("fulfillment:sample") &&
    authStore.hasAnyPerm(["fulfillment:ship", "inventory:write"]),
);

const sampleLoading = ref(false);
const sampleKeyword = ref("");
const sampleStatusFilter = ref("");
const samplePage = ref(1);
const samplePageSize = ref(20);
const sampleTotal = ref(0);
const samples = ref<SampleOrder[]>([]);
const skuCatalog = ref<SkuCostItem[]>([]);
const extraSkuMap = ref<Map<number, SkuCostItem>>(new Map());

const sampleDialog = ref(false);
const sampleFormRef = ref<FormInstance>();
const submittingSample = ref(false);
const sampleDetailDrawer = ref(false);
const detailLoading = ref(false);
const activeSample = ref<SampleOrder | null>(null);
const lastAutoConsignee = ref("");
const lastAutoPhone = ref("");

const skuPickerVisible = ref(false);
const skuPickerMode = ref<"multiple" | "single">("multiple");
const skuPickerRowIndex = ref<number | null>(null);

const sampleRules: FormRules = {
  shop_id: [{ required: true, message: "请选择来源店铺", trigger: "change" }],
  customer_id: [{ required: true, message: "请选择客户", trigger: "change" }],
};

const shipSampleRules: FormRules = {
  warehouse_id: [{ required: true, message: "请选择出库仓库", trigger: "change" }],
};

function makeSampleLine(item?: SkuCostItem): SampleItemDraft {
  return {
    sku_id: item?.sku_id,
    product_name: item?.product_name,
    sku_code: item?.sku_code,
    package_size: item?.package_size,
    base_unit: item?.base_unit || "g",
    aux_unit: item?.aux_unit,
    unit_conversion: item?.unit_conversion,
    quantity: 50,
    unit: item?.base_unit || "g",
    sample_fee: 0,
  };
}

const sampleForm = reactive({
  shop_id: undefined as number | undefined,
  customer_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  consignee: "",
  consignee_phone: "",
  consignee_address: "",
  shipping_fee: 0,
  logistics_company: "",
  tracking_no: "",
  remark: "",
  items: [] as SampleItemDraft[],
});

function onSampleCustomerChange(cust: Customer | null) {
  if (!cust) return;
  if (!sampleForm.consignee || sampleForm.consignee === lastAutoConsignee.value) {
    sampleForm.consignee = cust.contact_person || "";
    lastAutoConsignee.value = sampleForm.consignee;
  }
  if (!sampleForm.consignee_phone || sampleForm.consignee_phone === lastAutoPhone.value) {
    sampleForm.consignee_phone = cust.phone || "";
    lastAutoPhone.value = sampleForm.consignee_phone;
  }
}

const sampleSkuMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  skuCatalog.value.forEach((c) => m.set(c.sku_id, c));
  extraSkuMap.value.forEach((c, id) => m.set(id, c));
  return m;
});

function sampleSkuById(skuId?: number): SkuCostItem | undefined {
  return skuId ? sampleSkuMap.value.get(skuId) : undefined;
}

const sampleExistingSkuIds = computed(() =>
  sampleForm.items.map((it) => it.sku_id).filter((id): id is number => Boolean(id)),
);

const skuPickerCurrentId = computed(() => {
  if (skuPickerMode.value !== "single" || skuPickerRowIndex.value === null) return undefined;
  return sampleForm.items[skuPickerRowIndex.value]?.sku_id;
});

const sampleTotalFee = computed(() =>
  sampleForm.items.reduce((acc, it) => {
    const fee = Number(it.sample_fee ?? 0);
    return acc + (Number.isFinite(fee) && fee > 0 ? fee : 0);
  }, 0),
);

function formatSampleItemsSummary(items?: SampleItem[]): string {
  if (!items || !items.length) return "-";
  return items
    .map((it) => {
      const label = it.product_name || it.sku_code || `SKU#${it.sku_id}`;
      const fee = Number(it.sample_fee ?? 0);
      const feeText = fee > 0 ? ` (${formatMoney(fee)})` : "";
      return `${label} × ${formatQtyNumber(it.quantity)}${it.unit || it.base_unit || ""}${feeText}`;
    })
    .join("、");
}

function openSampleSkuPickerMultiple() {
  skuPickerMode.value = "multiple";
  skuPickerRowIndex.value = null;
  skuPickerVisible.value = true;
}

function openSampleSkuPickerSingle(rowIndex: number) {
  skuPickerMode.value = "single";
  skuPickerRowIndex.value = rowIndex;
  skuPickerVisible.value = true;
}

function onSampleSkuPickerConfirm(picked: SkuCostItem[]) {
  if (!picked.length) return;
  picked.forEach((it) => extraSkuMap.value.set(it.sku_id, it));
  if (skuPickerMode.value === "single" && skuPickerRowIndex.value !== null) {
    const row = sampleForm.items[skuPickerRowIndex.value];
    if (row) {
      const first = picked[0];
      Object.assign(row, {
        sku_id: first.sku_id,
        product_name: first.product_name,
        sku_code: first.sku_code,
        package_size: first.package_size,
        base_unit: first.base_unit,
        aux_unit: first.aux_unit,
        unit_conversion: first.unit_conversion,
        unit: first.base_unit || row.unit || "g",
      });
    }
    return;
  }
  sampleForm.items = sampleForm.items.filter((it) => Boolean(it.sku_id));
  const taken = new Set(sampleForm.items.map((it) => it.sku_id).filter(Boolean));
  let added = 0;
  for (const item of picked) {
    if (taken.has(item.sku_id)) continue;
    sampleForm.items.push(makeSampleLine(item));
    taken.add(item.sku_id);
    added += 1;
  }
  if (added) {
    ElMessage.success(`已加入 ${added} 个打样 SKU`);
  }
}

async function openSampleDialog(initialCustomerId?: number | null) {
  try {
    skuCatalog.value = await productApi.listSkuCostCatalog({ limit: 500 });
  } catch {
    skuCatalog.value = appStore.skus;
  }
  sampleForm.shop_id = appStore.writableShops[0]?.id;
  sampleForm.customer_id = initialCustomerId || undefined;
  sampleForm.warehouse_id = appStore.activeWarehouses[0]?.id;
  sampleForm.consignee = "";
  sampleForm.consignee_phone = "";
  sampleForm.consignee_address = "";
  sampleForm.shipping_fee = 0;
  sampleForm.logistics_company = "";
  sampleForm.tracking_no = "";
  sampleForm.remark = "";
  sampleForm.items = [];
  lastAutoConsignee.value = "";
  lastAutoPhone.value = "";
  sampleDialog.value = true;

  if (initialCustomerId) {
    try {
      const cust = await partnerApi.getCustomer(initialCustomerId, { silent: true });
      if (cust.owner_shop_id && appStore.writableShops.some((s) => s.id === cust.owner_shop_id)) {
        sampleForm.shop_id = cust.owner_shop_id;
      }
      onSampleCustomerChange(cust);
    } catch {
      // Fall back to manual selection
    }
  }
}

async function openSampleDetail(id: number) {
  sampleDetailDrawer.value = true;
  detailLoading.value = true;
  activeSample.value = null;
  const { seq, signal } = detailLoader.next();
  try {
    const res = await fulfillmentApi.getSample(id, { signal });
    if (!detailLoader.isLatest(seq)) return;
    activeSample.value = res;
  } catch {
    if (detailLoader.isLatest(seq)) sampleDetailDrawer.value = false;
  } finally {
    if (detailLoader.isLatest(seq)) detailLoading.value = false;
  }
}

async function loadSamples() {
  sampleLoading.value = true;
  const { seq, signal } = listLoader.next();
  try {
    const s = await fulfillmentApi.listSamples(
      {
        page: samplePage.value,
        page_size: samplePageSize.value,
        keyword: sampleKeyword.value.trim() || undefined,
        status: sampleStatusFilter.value || undefined,
      },
      { signal },
    );
    if (!listLoader.isLatest(seq)) return;
    samples.value = s.items;
    sampleTotal.value = s.pagination.total;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (listLoader.isLatest(seq)) {
      sampleLoading.value = false;
    }
  }
}

function searchSamples() {
  samplePage.value = 1;
  loadSamples();
}

async function submitSample() {
  const valid = await sampleFormRef.value?.validate().catch(() => false);
  if (!valid || !sampleForm.shop_id || !sampleForm.customer_id) return;

  const validDrafts = sampleForm.items.filter((it) => it.sku_id && Number(it.quantity) > 0);
  if (!validDrafts.length) {
    ElMessage.warning("请至少添加一个有效的打样品项");
    return;
  }
  for (const it of validDrafts) {
    if (Number(it.sample_fee ?? 0) < 0) {
      ElMessage.warning("每个 SKU 样品费最小只能为 0 元，不能为负数");
      return;
    }
    const unit = (it.unit || it.base_unit || "").trim();
    if (it.base_unit && unit && skuUnitScaleFactor(unit, it.base_unit, it) === null) {
      ElMessage.warning(`「${it.product_name || it.sku_code}」单位「${unit}」与基准单位「${it.base_unit}」无法换算`);
      return;
    }
  }
  const trimmedTracking = canShipSample.value ? sampleForm.tracking_no.trim() : "";
  if (trimmedTracking && !sampleForm.warehouse_id) {
    ElMessage.warning("填写快递单号即视为已寄出，请选择出库仓库以扣减库存");
    return;
  }
  const validItems = validDrafts.map((it) => ({
    sku_id: it.sku_id as number,
    quantity: it.quantity,
    unit: (it.unit || it.base_unit || "").trim().slice(0, 20),
    sample_fee: Number(Number(it.sample_fee ?? 0).toFixed(2)),
  }));
  const totalFee = validItems.reduce((sum, it) => sum + it.sample_fee, 0);
  submittingSample.value = true;
  try {
    await fulfillmentApi.createSample({
      shop_id: sampleForm.shop_id,
      customer_id: sampleForm.customer_id,
      warehouse_id: sampleForm.warehouse_id || 0,
      consignee: sampleForm.consignee.trim(),
      consignee_phone: sampleForm.consignee_phone.trim(),
      consignee_address: sampleForm.consignee_address.trim(),
      sample_fee: Number(totalFee.toFixed(2)),
      shipping_fee: Number(Number(sampleForm.shipping_fee || 0).toFixed(2)),
      logistics_company: canShipSample.value ? sampleForm.logistics_company.trim() : "",
      tracking_no: trimmedTracking,
      remark: sampleForm.remark.trim(),
      items: validItems,
    });
    sampleDialog.value = false;
    ElMessage.success(`打样单已创建（共 ${validItems.length} 个品）`);
    await loadSamples();
  } catch {
    // Handled by interceptor
  } finally {
    submittingSample.value = false;
  }
}

const shipSampleDialog = ref(false);
const shipSampleFormRef = ref<FormInstance>();
const shippingSample = ref(false);
const shipSampleForm = reactive({
  id: 0,
  sample_no: "",
  warehouse_id: undefined as number | undefined,
  logistics_company: "",
  tracking_no: "",
  remark: "",
});

function openShipSampleDialog(row: SampleOrder) {
  shipSampleForm.id = row.id;
  shipSampleForm.sample_no = row.sample_no;
  shipSampleForm.warehouse_id = row.warehouse_id > 0 ? row.warehouse_id : appStore.activeWarehouses[0]?.id;
  shipSampleForm.logistics_company = row.logistics_company || "";
  shipSampleForm.tracking_no = row.tracking_no || "";
  shipSampleForm.remark = row.remark || "";
  shipSampleDialog.value = true;
}

async function submitShipSample() {
  const valid = await shipSampleFormRef.value?.validate().catch(() => false);
  if (!valid || !shipSampleForm.warehouse_id) return;
  shippingSample.value = true;
  try {
    await fulfillmentApi.updateSampleStatus(shipSampleForm.id, {
      status: "SHIPPED",
      warehouse_id: shipSampleForm.warehouse_id,
      logistics_company: shipSampleForm.logistics_company.trim() || undefined,
      tracking_no: shipSampleForm.tracking_no.trim() || undefined,
      remark: shipSampleForm.remark.trim() || undefined,
    });
    shipSampleDialog.value = false;
    ElMessage.success("打样单已寄出并完成库存扣减");
    await loadSamples();
  } catch {
    // Handled by interceptor
  } finally {
    shippingSample.value = false;
  }
}

async function startProcessingSample(row: SampleOrder) {
  await rowLock.runLocked(row.id, async () => {
    if (!(await confirmAction(`确认将打样单 ${row.sample_no} 标记为「制作中」？`, "确认开始制作"))) {
      return;
    }
    await setSampleStatus(row.id, "PROCESSING");
  });
}

async function finishSample(row: SampleOrder) {
  await rowLock.runLocked(row.id, async () => {
    if (!(await confirmAction(`确认将打样单 ${row.sample_no} 标记为「已完成」？`, "确认完成打样"))) {
      return;
    }
    await setSampleStatus(row.id, "FINISHED");
  });
}

async function cancelSample(row: SampleOrder) {
  await rowLock.runLocked(row.id, async () => {
    const tip =
      row.status === "SHIPPED"
        ? "该打样单已寄出并扣减库存，取消后会把已扣库存退回原批次。确认取消？"
        : "确认取消该打样单？";
    if (!(await confirmAction(tip, "取消打样单"))) return;
    await setSampleStatus(row.id, "CANCELLED");
  });
}

async function setSampleStatus(id: number, status: SampleOrder["status"]) {
  try {
    await fulfillmentApi.updateSampleStatus(id, { status });
    ElMessage.success("打样状态已更新");
    await loadSamples();
  } catch {
    // Handled by interceptor
  }
}

function handleSampleRouteQuery() {
  const action = typeof route.query.action === "string" ? route.query.action : "";
  const rawCustomerId = typeof route.query.customer_id === "string" ? Number(route.query.customer_id) : NaN;
  const rawSampleId = typeof route.query.sample_id === "string" ? Number(route.query.sample_id) : NaN;

  if (action === "create" && authStore.hasPerm("fulfillment:sample")) {
    openSampleDialog(Number.isFinite(rawCustomerId) && rawCustomerId > 0 ? rawCustomerId : null);
    router.replace({ path: route.path });
  } else if (Number.isFinite(rawSampleId) && rawSampleId > 0) {
    openSampleDetail(rawSampleId);
    router.replace({ path: route.path });
  }
}

watch(
  () => [route.query.action, route.query.customer_id, route.query.sample_id],
  () => handleSampleRouteQuery(),
);

onMounted(() => {
  loadSamples();
  handleSampleRouteQuery();
});
</script>

<style scoped>
.sample-items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
}
.sample-items-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}
.sample-items-empty {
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
