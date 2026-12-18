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
          <el-option label="待处理" value="INIT" />
          <el-option label="制作中" value="PROCESSING" />
          <el-option label="已寄出" value="SHIPPED" />
          <el-option label="已完成" value="FINISHED" />
          <el-option label="已取消" value="CANCELLED" />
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

    <el-table :data="samples" v-loading="sampleLoading" stripe size="small" empty-text="暂无打样申请">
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
      <el-table-column label="状态" width="95">
        <template #default="{ row }">
          <el-tag :type="SAMPLE_STATUS_MAP[row.status]?.type || 'info'" size="small">
            {{ SAMPLE_STATUS_MAP[row.status]?.label || row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="185" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="row.status === 'INIT'"
            v-perm="'fulfillment:sample'"
            link
            type="primary"
            size="small"
            @click="setSampleStatus(row.id, 'SHIPPED')"
          >
            寄出
          </el-button>
          <el-button
            v-if="row.status === 'SHIPPED'"
            v-perm="'fulfillment:sample'"
            link
            type="primary"
            size="small"
            @click="setSampleStatus(row.id, 'FINISHED')"
          >
            完成
          </el-button>
          <el-button link type="info" size="small" @click="openSampleDetail(row.id)">详情</el-button>
          <template v-if="['INIT', 'PROCESSING', 'SHIPPED'].includes(row.status)">
            <span class="action-sep" aria-hidden="true" />
            <el-button
              v-perm="'fulfillment:sample'"
              link
              type="danger"
              size="small"
              @click="cancelSample(row)"
            >
              取消
            </el-button>
          </template>
        </template>
      </el-table-column>
    </el-table>

    <div class="page-pagination">
      <el-pagination
        v-model:current-page="samplePage"
        :page-size="20"
        :total="sampleTotal"
        layout="total, prev, pager, next"
        @current-change="loadSamples"
      />
    </div>

    <!-- Sample Dialog (Multi-Item with SkuPickerDialog + Per-SKU Sample Fee) -->
    <el-dialog v-model="sampleDialog" title="新建客户打样申请（支持多品打样）" width="880px">
      <el-form :model="sampleForm" label-width="90px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="来源店铺" required>
              <el-select v-model="sampleForm.shop_id" placeholder="请选择店铺" style="width: 100%">
                <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户" required>
              <CustomerPicker
                v-model="sampleForm.customer_id"
                placeholder="点击分页搜索选择客户"
                @change="onSampleCustomerChange"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="收货人">
              <el-input v-model="sampleForm.consignee" placeholder="选填，选择客户后可自动带出" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="收货电话">
              <el-input v-model="sampleForm.consignee_phone" placeholder="选填" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="收货地址">
          <AddressInput v-model="sampleForm.consignee_address" layout="inline" />
        </el-form-item>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="样品费合计">
              <div style="display: flex; align-items: baseline; gap: 8px; line-height: 32px">
                <strong style="font-size: 16px; color: var(--xc-primary)">
                  {{ formatMoney(sampleTotalFee) }}
                </strong>
                <span style="font-size: 12px; color: var(--xc-text-muted)">
                  按各 SKU 样品费自动汇总，最小 0 元
                </span>
              </div>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="出库仓库">
              <el-select v-model="sampleForm.warehouse_id" placeholder="寄出需选择仓库以扣减库存" clearable style="width: 100%">
                <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="快递单号">
              <el-input v-model="sampleForm.tracking_no" placeholder="选填，填写后自动记为已寄出并扣减库存" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="备注">
              <el-input v-model="sampleForm.remark" placeholder="选填，如包装要求、寄样说明" />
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
              <span>暂未选择打样原料，支持按品名分组搜索及批量勾选</span>
              <el-button type="primary" size="small" icon="Plus" @click="openSampleSkuPickerMultiple">
                选择原料 SKU
              </el-button>
            </div>
          </template>
          <el-table-column label="已选原料 / SKU" min-width="260">
            <template #default="{ row, $index }">
              <div v-if="row.sku_id" class="selected-sku-cell">
                <div class="selected-sku-top">
                  <strong class="selected-sku-name">
                    {{ sampleSkuById(row.sku_id)?.product_name || appStore.skuLabel(row.sku_id) }}
                  </strong>
                  <el-tag size="small" effect="plain">
                    {{ sampleSkuById(row.sku_id)?.package_size || "-" }}
                  </el-tag>
                </div>
                <div class="selected-sku-sub">
                  <span class="mono">{{ sampleSkuById(row.sku_id)?.sku_code || `SKU#${row.sku_id}` }}</span>
                  <span v-if="sampleSkuById(row.sku_id)?.purity">· {{ sampleSkuById(row.sku_id)?.purity }}</span>
                  <el-button link type="primary" size="small" @click="openSampleSkuPickerSingle($index)">
                    更换
                  </el-button>
                </div>
              </div>
              <el-button v-else link type="primary" size="small" @click="openSampleSkuPickerSingle($index)">
                + 点击选择原料 SKU
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="样品数量 / 单位（支持自由填写）" width="235">
            <template #default="{ row }">
              <SpecQtyInput
                v-model:quantity="row.quantity"
                v-model:unit="row.unit"
                :step="10"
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
              <el-button link type="danger" size="small" @click="sampleForm.items.splice($index, 1)">
                删
              </el-button>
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

    <!-- Sample Detail Drawer -->
    <el-drawer v-model="sampleDetailDrawer" :title="`打样单详情 - ${activeSample?.sample_no || ''}`" size="680px">
      <div v-if="activeSample">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="打样单号">{{ activeSample.sample_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            {{ SAMPLE_STATUS_MAP[activeSample.status]?.label || activeSample.status }}
          </el-descriptions-item>
          <el-descriptions-item label="客户">
            {{ appStore.customerName(activeSample.customer_id, activeSample.customer_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="来源店铺">
            {{ appStore.shopName(activeSample.shop_id, activeSample.shop_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="样品费合计">{{ formatMoney(activeSample.sample_fee) }}</el-descriptions-item>
          <el-descriptions-item label="收货人 / 电话">
            {{ activeSample.consignee || "-" }} {{ activeSample.consignee_phone || "" }}
          </el-descriptions-item>
          <el-descriptions-item label="快递单号">{{ activeSample.tracking_no || "-" }}</el-descriptions-item>
          <el-descriptions-item label="收货地址" :span="2">{{ activeSample.consignee_address || "-" }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(activeSample.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="备注">{{ activeSample.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>打样品明细（共 {{ activeSample.items?.length || 0 }} 品）</h4>
        <el-table :data="activeSample.items || []" size="small" stripe>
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
            <template #default="{ row }">{{ formatQty(row.quantity) }} {{ row.unit || row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column label="样品费" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.sample_fee) }}</template>
          </el-table-column>
        </el-table>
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
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { productApi } from "@/api/product";
import { useAppStore } from "@/stores/app";
import { confirmAction } from "@/utils/confirm";
import AddressInput from "@/components/AddressInput.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import SpecQtyInput from "@/components/SpecQtyInput.vue";
import type { Customer, SampleItem, SampleOrder, SkuCostItem } from "@/types/api";
import { formatDateTime, formatMoney, SAMPLE_STATUS_MAP } from "@/utils/format";

interface SampleItemDraft {
  sku_id: number | undefined;
  quantity: number;
  unit: string;
  sample_fee: number;
}

const appStore = useAppStore();

const sampleLoading = ref(false);
const sampleKeyword = ref("");
const sampleStatusFilter = ref("");
const samplePage = ref(1);
const sampleTotal = ref(0);
const samples = ref<SampleOrder[]>([]);
const skuCatalog = ref<SkuCostItem[]>([]);

const sampleDialog = ref(false);
const submittingSample = ref(false);
const sampleDetailDrawer = ref(false);
const activeSample = ref<SampleOrder | null>(null);

const skuPickerVisible = ref(false);
const skuPickerMode = ref<"multiple" | "single">("multiple");
const skuPickerRowIndex = ref<number | null>(null);

function makeSampleLine(defaultSkuId?: number): SampleItemDraft {
  return { sku_id: defaultSkuId, quantity: 50, unit: "g", sample_fee: 0 };
}

const sampleForm = reactive({
  shop_id: undefined as number | undefined,
  customer_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  consignee: "",
  consignee_phone: "",
  consignee_address: "",
  tracking_no: "",
  remark: "",
  items: [] as SampleItemDraft[],
});

function onSampleCustomerChange(cust: Customer | null) {
  if (!cust) return;
  if (!sampleForm.consignee && cust.contact_person) {
    sampleForm.consignee = cust.contact_person;
  }
  if (!sampleForm.consignee_phone && cust.phone) {
    sampleForm.consignee_phone = cust.phone;
  }
}

const sampleSkuMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  skuCatalog.value.forEach((c) => m.set(c.sku_id, c));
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

function formatQty(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0";
  return Number(num.toFixed(4)).toString();
}

function formatSampleItemsSummary(items?: SampleItem[]): string {
  if (!items || !items.length) return "-";
  return items
    .map((it) => {
      const label = it.product_name || it.sku_code || `SKU#${it.sku_id}`;
      const fee = Number(it.sample_fee ?? 0);
      const feeText = fee > 0 ? ` (${formatMoney(fee)})` : "";
      return `${label} × ${formatQty(it.quantity)}${it.unit || it.base_unit || ""}${feeText}`;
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
  if (skuPickerMode.value === "single" && skuPickerRowIndex.value !== null) {
    const row = sampleForm.items[skuPickerRowIndex.value];
    if (row) row.sku_id = picked[0].sku_id;
    return;
  }
  sampleForm.items = sampleForm.items.filter((it) => Boolean(it.sku_id));
  const taken = new Set(sampleForm.items.map((it) => it.sku_id).filter(Boolean));
  let added = 0;
  for (const item of picked) {
    if (taken.has(item.sku_id)) continue;
    sampleForm.items.push(makeSampleLine(item.sku_id));
    taken.add(item.sku_id);
    added += 1;
  }
  if (added) {
    ElMessage.success(`已加入 ${added} 个打样 SKU`);
  }
}

async function openSampleDialog() {
  try {
    skuCatalog.value = await productApi.listSkuCostCatalog();
  } catch {
    return;
  }
  sampleForm.shop_id = appStore.shops[0]?.id;
  sampleForm.customer_id = undefined;
  sampleForm.warehouse_id = appStore.warehouses[0]?.id;
  sampleForm.consignee = "";
  sampleForm.consignee_phone = "";
  sampleForm.consignee_address = "";
  sampleForm.tracking_no = "";
  sampleForm.remark = "";
  sampleForm.items = [];
  sampleDialog.value = true;
}

async function openSampleDetail(id: number) {
  try {
    activeSample.value = await fulfillmentApi.getSample(id);
    sampleDetailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function loadSamples() {
  sampleLoading.value = true;
  try {
    const s = await fulfillmentApi.listSamples({
      page: samplePage.value,
      page_size: 20,
      keyword: sampleKeyword.value.trim() || undefined,
      status: sampleStatusFilter.value || undefined,
    });
    samples.value = s.items;
    sampleTotal.value = s.pagination.total;
  } finally {
    sampleLoading.value = false;
  }
}

function searchSamples() {
  samplePage.value = 1;
  loadSamples();
}

async function submitSample() {
  if (!sampleForm.shop_id) {
    ElMessage.warning("请选择来源店铺");
    return;
  }
  if (!sampleForm.customer_id) {
    ElMessage.warning("请选择客户");
    return;
  }
  const validDrafts = sampleForm.items.filter((it) => it.sku_id && Number(it.quantity) > 0);
  if (!validDrafts.length) {
    ElMessage.warning("请至少添加一个有效的打样品项");
    return;
  }
  if (validDrafts.some((it) => Number(it.sample_fee ?? 0) < 0)) {
    ElMessage.warning("每个 SKU 样品费最小只能为 0 元，不能为负数");
    return;
  }
  if (sampleForm.tracking_no && !sampleForm.warehouse_id) {
    ElMessage.warning("填写快递单号即视为已寄出，请选择出库仓库以扣减库存");
    return;
  }
  const validItems = validDrafts.map((it) => ({
    sku_id: it.sku_id,
    quantity: it.quantity,
    unit: (it.unit || "").trim(),
    sample_fee: Number(Number(it.sample_fee ?? 0).toFixed(2)),
  }));
  const totalFee = validItems.reduce((sum, it) => sum + it.sample_fee, 0);
  submittingSample.value = true;
  try {
    await fulfillmentApi.createSample({
      shop_id: sampleForm.shop_id,
      customer_id: sampleForm.customer_id,
      warehouse_id: sampleForm.warehouse_id,
      consignee: sampleForm.consignee.trim(),
      consignee_phone: sampleForm.consignee_phone.trim(),
      consignee_address: sampleForm.consignee_address.trim(),
      sample_fee: Number(totalFee.toFixed(2)),
      tracking_no: sampleForm.tracking_no,
      remark: sampleForm.remark,
      items: validItems,
    });
    sampleDialog.value = false;
    ElMessage.success(`打样单已创建（共 ${validItems.length} 个品）`);
    await loadSamples();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    submittingSample.value = false;
  }
}

async function cancelSample(row: SampleOrder) {
  const tip =
    row.status === "SHIPPED"
      ? "该打样单已寄出并扣减库存，取消后会把已扣库存退回原批次。确认取消？"
      : "确认取消该打样单？";
  if (!(await confirmAction(tip, "取消打样单"))) return;
  await setSampleStatus(row.id, "CANCELLED");
}

async function setSampleStatus(id: number, status: string) {
  try {
    await fulfillmentApi.updateSampleStatus(id, { status });
    ElMessage.success("打样状态已更新");
    await loadSamples();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

onMounted(loadSamples);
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
