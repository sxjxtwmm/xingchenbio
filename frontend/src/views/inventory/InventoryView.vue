<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Batches -->
      <el-tab-pane label="批次库存明细" name="batches">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-select v-model="whFilter" placeholder="全部仓库" clearable style="width: 160px" @change="loadAll">
              <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
            </el-select>
            <el-button @click="loadAll">刷新</el-button>
            <el-button v-if="whFilter !== undefined" link type="info" @click="whFilter = undefined; loadAll()">重置</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'inventory:write'" type="primary" icon="Plus" @click="openInboundDialog">手动批次入库</el-button>
          </div>
        </div>

        <el-table :data="batches" v-loading="loading" stripe size="small" empty-text="暂无批次库存">
          <el-table-column prop="id" label="批次ID" width="70" />
          <el-table-column prop="inbound_no" label="入库单号" min-width="165" class-name="mono">
            <template #default="{ row }">{{ row.inbound_no || "-" }}</template>
          </el-table-column>
          <el-table-column label="入库类型" width="125">
            <template #default="{ row }">
              <el-tag
                v-if="row.inbound_type && INBOUND_TYPE_MAP[row.inbound_type]"
                :type="INBOUND_TYPE_MAP[row.inbound_type].type"
                size="small"
              >
                {{ INBOUND_TYPE_MAP[row.inbound_type].label }}
              </el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column prop="batch_no" label="批次编号" min-width="135" class-name="mono" />
          <el-table-column label="仓库" min-width="115" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
          </el-table-column>
          <el-table-column label="原料 / SKU" min-width="185" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="总库存" width="95" align="right" class-name="tabular" />
          <el-table-column prop="available_qty" label="可用库存" width="95" align="right" class-name="tabular" />
          <el-table-column prop="locked_qty" label="锁定库存" width="95" align="right" class-name="tabular" />
          <el-table-column prop="purchase_price" label="采购单价" width="95" align="right" class-name="tabular" />
          <el-table-column prop="production_date" label="生产日期" width="115">
            <template #default="{ row }">{{ row.production_date || "-" }}</template>
          </el-table-column>
          <el-table-column prop="expire_date" label="保质期到期日" width="120">
            <template #default="{ row }">{{ row.expire_date || "-" }}</template>
          </el-table-column>
          <el-table-column label="操作" width="175" fixed="right">
            <template #default="{ row }">
              <el-button v-perm="'inventory:write'" link type="primary" size="small" @click="openLock(row, 'unlock')">解锁</el-button>
              <el-button v-perm="'inventory:write'" link type="warning" size="small" @click="openLock(row, 'lock')">锁库</el-button>
              <span v-perm="'inventory:write'" class="action-sep" aria-hidden="true" />
              <el-button v-perm="'inventory:write'" link type="danger" size="small" @click="openScrap(row)">报废</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- SKU Summary -->
      <el-tab-pane label="SKU 库存汇总" name="summary">
        <el-table :data="summary" v-loading="loading" stripe size="small" empty-text="暂无库存汇总">
          <el-table-column label="原料 / SKU" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="总库存" align="right" />
          <el-table-column prop="available_qty" label="可用库存" align="right" />
          <el-table-column prop="locked_qty" label="锁定库存" align="right" />
        </el-table>
      </el-tab-pane>

      <!-- Expiry Alerts -->
      <el-tab-pane label="临期预警" name="alerts">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <span>预警天数阈值：</span>
            <el-input-number v-model="warningDays" :min="1" :max="730" size="small" @change="loadAll" />
          </div>
        </div>
        <el-table :data="alerts" v-loading="loading" stripe size="small" empty-text="暂无临期或过期批次">
          <el-table-column prop="batch_no" label="批次号" min-width="140" class-name="mono" />
          <el-table-column label="原料 / SKU" min-width="190" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column prop="available_qty" label="可用数量" width="110" align="right" />
          <el-table-column prop="expire_date" label="到期日" width="120" />
          <el-table-column label="状态" width="130">
            <template #default="{ row }">
              <el-tag :type="row.is_expired ? 'danger' : 'warning'" size="small">
                {{ row.is_expired ? `已过期 ${Math.abs(row.days_remaining)} 天` : `剩余 ${row.days_remaining} 天` }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Logs -->
      <el-tab-pane label="永久库存流水" name="logs">
        <el-table :data="logs" v-loading="loading" stripe size="small" empty-text="暂无库存流水">
          <el-table-column prop="id" label="流水ID" width="80" />
          <el-table-column prop="type" label="类型" width="90">
            <template #default="{ row }"><el-tag size="small">{{ row.type }}</el-tag></template>
          </el-table-column>
          <el-table-column prop="inbound_no" label="入库单号" min-width="165" class-name="mono">
            <template #default="{ row }">{{ row.inbound_no || "-" }}</template>
          </el-table-column>
          <el-table-column label="原料 / SKU" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column prop="batch_id" label="批次ID" width="80" />
          <el-table-column prop="before_qty" label="变动前" width="95" align="right" />
          <el-table-column prop="change_qty" label="变动量" width="95" align="right" />
          <el-table-column prop="after_qty" label="变动后" width="95" align="right" />
          <el-table-column prop="remark" label="备注" min-width="160" show-overflow-tooltip />
          <el-table-column label="时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- Inbound Dialog (Multi-SKU & Multi-Supplier) -->
    <el-dialog v-model="inboundDialog" title="手动批次入库（支持多 SKU / 多供应商）" width="1060px" top="5vh">
      <el-form :model="inboundForm" label-width="95px">
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="入库类型" required>
              <el-select v-model="inboundForm.inbound_type" style="width: 100%" @change="refreshInboundPreview">
                <el-option label="CG - 采购入库" value="CG" />
                <el-option label="XT - 调拨入库" value="XT" />
                <el-option label="TH - 退货入库" value="TH" />
                <el-option label="SC - 生产投料回库" value="SC" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="目标仓库" required>
              <el-select v-model="inboundForm.warehouse_id" placeholder="请选择仓库" style="width: 100%" @change="refreshInboundPreview">
                <el-option
                  v-for="w in appStore.warehouses"
                  :key="w.id"
                  :label="`${w.warehouse_code} · ${w.warehouse_name}`"
                  :value="w.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="预计入库单号">
              <el-tag type="primary" class="mono" style="font-size: 13px">
                {{ inboundNoPreview || "选择仓库后自动预览" }}
              </el-tag>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="默认供应商">
              <el-select
                v-model="inboundForm.default_supplier_id"
                placeholder="选填，新增行自动带入"
                filterable
                clearable
                style="width: 100%"
              >
                <el-option
                  v-for="s in appStore.suppliers"
                  :key="s.id"
                  :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                  :value="s.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="16">
            <el-form-item label="整单备注">
              <el-input v-model="inboundForm.remark" placeholder="选填，同一入库单下每条明细均可独立选择不同供应商与批次号" />
            </el-form-item>
          </el-col>
        </el-row>

        <div class="inbound-items-header">
          <span class="inbound-items-title">
            入库原料明细
            <el-tag size="small" type="info" effect="plain" style="margin-left: 6px">
              共 {{ inboundForm.items.length }} 条
            </el-tag>
            <el-tag v-if="inboundSupplierCount > 0" size="small" type="success" effect="plain" style="margin-left: 6px">
              {{ inboundSupplierCount }} 家供应商
            </el-tag>
          </span>
          <el-button type="primary" plain size="small" icon="Plus" @click="openInboundSkuPickerMultiple">
            从原料库选择 / 批量添加 SKU
          </el-button>
        </div>

        <el-table :data="inboundForm.items" size="small" border style="margin-bottom: 10px" max-height="360">
          <template #empty>
            <div class="inbound-items-empty">
              <span>暂未选择入库原料，支持按品名分组批量勾选多个 SKU，并为每行指定不同供应商</span>
              <el-button type="primary" size="small" icon="Plus" @click="openInboundSkuPickerMultiple">
                选择原料 SKU
              </el-button>
            </div>
          </template>

          <el-table-column label="已选原料 / SKU *" min-width="210">
            <template #default="{ row, $index }">
              <div v-if="row.sku_id" class="selected-sku-cell">
                <div class="selected-sku-top">
                  <strong class="selected-sku-name">
                    {{ inboundSkuById(row.sku_id)?.product_name || appStore.skuLabel(row.sku_id) }}
                  </strong>
                  <el-tag size="small" effect="plain">
                    {{ inboundSkuById(row.sku_id)?.package_size || "-" }}
                  </el-tag>
                </div>
                <div class="selected-sku-sub">
                  <span class="mono">{{ inboundSkuById(row.sku_id)?.sku_code || `SKU#${row.sku_id}` }}</span>
                  <el-button link type="primary" size="small" @click="openInboundSkuPickerSingle($index)">
                    更换
                  </el-button>
                </div>
              </div>
              <el-button v-else link type="primary" size="small" @click="openInboundSkuPickerSingle($index)">
                + 选择原料 SKU
              </el-button>
            </template>
          </el-table-column>

          <el-table-column label="供应商 *" min-width="170">
            <template #default="{ row }">
              <el-select
                v-model="row.supplier_id"
                placeholder="选择供应商"
                filterable
                size="small"
                style="width: 100%"
              >
                <el-option
                  v-for="s in appStore.suppliers"
                  :key="s.id"
                  :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                  :value="s.id"
                />
              </el-select>
            </template>
          </el-table-column>

          <el-table-column label="原料批次号" width="140">
            <template #default="{ row }">
              <el-input v-model="row.batch_no" size="small" placeholder="留空自动生成 LOT" />
            </template>
          </el-table-column>

          <el-table-column label="入库数量 *" width="135">
            <template #default="{ row }">
              <div style="display: flex; align-items: center; gap: 4px">
                <el-input-number
                  v-model="row.qty"
                  :min="0.0001"
                  :precision="4"
                  size="small"
                  controls-position="right"
                  style="width: 90px"
                />
                <span v-if="inboundSkuById(row.sku_id)?.base_unit" style="font-size: 11px; color: var(--xc-text-muted)">
                  {{ inboundSkuById(row.sku_id)?.base_unit }}
                </span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="入库单价 (¥)" width="145">
            <template #default="{ row }">
              <div style="display: flex; align-items: center; gap: 4px">
                <el-input-number
                  v-model="row.purchase_price"
                  :min="0"
                  :precision="4"
                  size="small"
                  controls-position="right"
                  style="width: 98px"
                />
                <span v-if="inboundSkuById(row.sku_id)?.base_unit" style="font-size: 11px; color: var(--xc-text-muted)">
                  /{{ inboundSkuById(row.sku_id)?.base_unit }}
                </span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="生产 / 有效期" width="150">
            <template #default="{ row }">
              <div style="display: flex; flex-direction: column; gap: 4px">
                <el-date-picker
                  v-model="row.production_date"
                  type="date"
                  size="small"
                  value-format="YYYY-MM-DD"
                  placeholder="生产日期"
                  style="width: 128px"
                />
                <el-date-picker
                  v-model="row.expire_date"
                  type="date"
                  size="small"
                  value-format="YYYY-MM-DD"
                  placeholder="有效期至"
                  style="width: 128px"
                />
              </div>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="84" align="center" fixed="right">
            <template #default="{ $index }">
              <el-button
                link
                type="primary"
                size="small"
                title="复制一行（同一 SKU 不同供应商/批次时可一键复制）"
                @click="duplicateInboundLine($index)"
              >
                复制
              </el-button>
              <el-button link type="danger" size="small" @click="inboundForm.items.splice($index, 1)">
                删
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button size="small" @click="openInboundSkuPickerMultiple">+ 继续添加原料</el-button>
          <span style="font-size: 13px; color: var(--xc-text-secondary)">
            共 <strong>{{ inboundForm.items.length }}</strong> 条明细 · 涉及
            <strong>{{ inboundSupplierCount }}</strong> 家供应商 · 合计金额
            <strong style="color: var(--xc-primary)">{{ formatMoney(inboundTotalAmount) }}</strong>
          </span>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="inboundDialog = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submittingInbound"
          :disabled="inboundForm.items.length === 0"
          @click="submitInbound"
        >
          确认入库（{{ inboundForm.items.length }} 条）
        </el-button>
      </template>
    </el-dialog>

    <!-- Lock / Unlock Dialog -->
    <el-dialog v-model="scrapDialog" title="批次报废出库" width="420px">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="报废会同时扣减总库存；优先扣可用库存，不足部分从锁定（隔离）库存扣减，操作不可撤销。"
        style="margin-bottom: 12px"
      />
      <el-form :model="scrapForm" label-width="90px">
        <el-form-item label="批次号">
          <el-input :model-value="scrapTarget?.batch_no || ''" disabled />
        </el-form-item>
        <el-form-item label="可报废量">
          <span class="mono">{{ scrapTarget ? `${scrapTarget.available_qty} 可用 / ${scrapTarget.locked_qty} 锁定` : "-" }}</span>
        </el-form-item>
        <el-form-item label="报废数量" required>
          <el-input-number v-model="scrapForm.qty" :min="0.0001" :precision="4" style="width: 100%" />
        </el-form-item>
        <el-form-item v-if="Number(scrapTarget?.locked_qty || 0) > 0" label="扣减顺序">
          <el-checkbox v-model="scrapForm.from_locked">优先从锁定 / 隔离库存报废</el-checkbox>
        </el-form-item>
        <el-form-item label="报废原因">
          <el-input v-model="scrapForm.reason" placeholder="如：过期报废 / 变质 / 质检不合格" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="scrapDialog = false">取消</el-button>
        <el-button type="danger" :loading="scrapping" @click="submitScrap">确认报废</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="lockDialog" :title="lockMode === 'lock' ? '批次锁定库存' : '批次解锁库存'" width="400px">
      <el-form label-width="85px">
        <el-form-item label="批次号"><el-input :model-value="lockTarget?.batch_no || ''" disabled /></el-form-item>
        <el-form-item label="操作数量" required><el-input-number v-model="lockQty" :min="0.0001" :precision="4" style="width: 100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="lockDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingLock" @click="submitLock">确认</el-button>
      </template>
    </el-dialog>

    <SkuPickerDialog
      v-model="inboundSkuPickerVisible"
      :catalog="skuOptions"
      :mode="inboundSkuPickerMode"
      :existing-sku-ids="inboundExistingSkuIds"
      :current-sku-id="inboundSkuPickerCurrentId"
      @confirm="onInboundSkuPickerConfirm"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { inventoryApi } from "@/api/inventory";
import { productApi } from "@/api/product";
import { useAppStore } from "@/stores/app";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import type { InboundType, InventoryBatch, InventoryLog, SkuCostItem, StockSummaryRow } from "@/types/api";
import { formatDateTime, formatMoney, INBOUND_TYPE_MAP } from "@/utils/format";

interface InboundLineDraft {
  sku_id: number | undefined;
  supplier_id: number | undefined;
  batch_no: string;
  qty: number;
  purchase_price: number;
  production_date: string | undefined;
  expire_date: string | undefined;
}

const appStore = useAppStore();
const loading = ref(false);
const activeTab = ref("batches");
const whFilter = ref<number | undefined>(undefined);
const warningDays = ref(90);

const batches = ref<InventoryBatch[]>([]);
const summary = ref<StockSummaryRow[]>([]);
const alerts = ref<InventoryBatch[]>([]);
const logs = ref<InventoryLog[]>([]);
const skuOptions = ref<SkuCostItem[]>([]);

const inboundDialog = ref(false);
const submittingInbound = ref(false);
const inboundNoPreview = ref("");
const inboundForm = reactive({
  inbound_type: "CG" as InboundType,
  warehouse_id: undefined as number | undefined,
  default_supplier_id: undefined as number | undefined,
  remark: "",
  items: [] as InboundLineDraft[],
});

const inboundSkuMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  skuOptions.value.forEach((s) => m.set(s.sku_id, s));
  return m;
});

function inboundSkuById(skuId?: number): SkuCostItem | undefined {
  return skuId ? inboundSkuMap.value.get(skuId) : undefined;
}

const inboundSkuPickerVisible = ref(false);
const inboundSkuPickerMode = ref<"multiple" | "single">("multiple");
const inboundSkuPickerRowIndex = ref<number | null>(null);
const inboundSkuPickerCurrentId = computed(() => {
  if (inboundSkuPickerMode.value !== "single" || inboundSkuPickerRowIndex.value === null) return undefined;
  return inboundForm.items[inboundSkuPickerRowIndex.value]?.sku_id;
});
const inboundExistingSkuIds = computed(() =>
  inboundForm.items.map((it) => it.sku_id).filter((id): id is number => Boolean(id)),
);

const inboundSupplierCount = computed(
  () => new Set(inboundForm.items.map((it) => it.supplier_id).filter(Boolean)).size,
);

const inboundTotalAmount = computed(() =>
  inboundForm.items.reduce(
    (sum, it) => sum + Number(it.qty || 0) * Number(it.purchase_price || 0),
    0,
  ),
);

function makeInboundLine(sku?: SkuCostItem): InboundLineDraft {
  const refCost = sku ? Number(sku.cost_price || 0) : 0;
  return {
    sku_id: sku?.sku_id,
    supplier_id: inboundForm.default_supplier_id ?? appStore.suppliers[0]?.id,
    batch_no: "",
    qty: 10,
    purchase_price: refCost > 0 ? refCost : 0,
    production_date: undefined,
    expire_date: undefined,
  };
}

function openInboundSkuPickerMultiple() {
  inboundSkuPickerMode.value = "multiple";
  inboundSkuPickerRowIndex.value = null;
  inboundSkuPickerVisible.value = true;
}

function openInboundSkuPickerSingle(rowIndex: number) {
  inboundSkuPickerMode.value = "single";
  inboundSkuPickerRowIndex.value = rowIndex;
  inboundSkuPickerVisible.value = true;
}

function onInboundSkuPickerConfirm(picked: SkuCostItem[]) {
  if (!picked.length) return;
  if (inboundSkuPickerMode.value === "single" && inboundSkuPickerRowIndex.value !== null) {
    const row = inboundForm.items[inboundSkuPickerRowIndex.value];
    if (row) {
      row.sku_id = picked[0].sku_id;
      const refCost = Number(picked[0].cost_price || 0);
      if (refCost > 0 && row.purchase_price === 0) row.purchase_price = refCost;
    }
    return;
  }
  inboundForm.items = inboundForm.items.filter((it) => Boolean(it.sku_id));
  for (const sku of picked) {
    inboundForm.items.push(makeInboundLine(sku));
  }
  ElMessage.success(`已加入 ${picked.length} 条入库原料`);
}

function duplicateInboundLine(index: number) {
  const src = inboundForm.items[index];
  if (!src) return;
  inboundForm.items.splice(index + 1, 0, {
    ...src,
    batch_no: "",
  });
}

async function refreshInboundPreview() {
  if (inboundForm.warehouse_id === undefined) {
    inboundNoPreview.value = "";
    return;
  }
  try {
    const res = await inventoryApi.previewInboundNo({
      inbound_type: inboundForm.inbound_type,
      warehouse_id: inboundForm.warehouse_id,
    });
    inboundNoPreview.value = res.inbound_no;
  } catch {
    inboundNoPreview.value = "";
  }
}

async function openInboundDialog() {
  try {
    skuOptions.value = await productApi.listSkuCostCatalog();
  } catch {
    skuOptions.value = appStore.skus;
  }
  inboundForm.inbound_type = "CG";
  inboundForm.warehouse_id = appStore.warehouses[0]?.id;
  inboundForm.default_supplier_id = appStore.suppliers[0]?.id;
  inboundForm.remark = "";
  inboundForm.items = [];
  inboundDialog.value = true;
  refreshInboundPreview();
}

const lockDialog = ref(false);
const submittingLock = ref(false);
const lockMode = ref<"lock" | "unlock">("lock");
const lockTarget = ref<InventoryBatch | null>(null);
const lockQty = ref(1);

const scrapDialog = ref(false);
const scrapping = ref(false);
const scrapTarget = ref<InventoryBatch | null>(null);
const scrapForm = reactive({ qty: 1, reason: "", from_locked: false });

function openScrap(row: InventoryBatch) {
  scrapTarget.value = row;
  scrapForm.qty = Math.max(Number(row.stock_qty || 0), 0.0001);
  scrapForm.reason = "";
  scrapForm.from_locked =
    Number(row.locked_qty || 0) > 0 &&
    (Number(row.available_qty || 0) <= 0 ||
      row.batch_no.endsWith("-DEFECT") ||
      row.batch_no.endsWith("-EXPIRED"));
  scrapDialog.value = true;
}

async function submitScrap() {
  if (!scrapTarget.value || !(scrapForm.qty > 0)) {
    ElMessage.warning("请填写报废数量");
    return;
  }
  scrapping.value = true;
  try {
    await inventoryApi.scrap({
      batch_id: scrapTarget.value.id,
      qty: scrapForm.qty,
      reason: scrapForm.reason.trim(),
      from_locked: scrapForm.from_locked,
    });
    scrapDialog.value = false;
    ElMessage.success("报废已登记");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    scrapping.value = false;
  }
}

async function loadAll() {
  loading.value = true;
  try {
    const params = whFilter.value !== undefined ? { warehouse_id: whFilter.value } : undefined;
    const [b, s, a, l] = await Promise.all([
      inventoryApi.listBatches(params),
      inventoryApi.stockSummary(whFilter.value),
      inventoryApi.expiryAlerts({ warning_days: warningDays.value, ...(params || {}) }),
      inventoryApi.listLogs(),
    ]);
    batches.value = b;
    summary.value = s;
    alerts.value = a;
    logs.value = l;
  } finally {
    loading.value = false;
  }
}

async function submitInbound() {
  if (inboundForm.warehouse_id === undefined) {
    ElMessage.warning("请选择目标仓库");
    return;
  }
  if (!inboundForm.items.length) {
    ElMessage.warning("请至少添加一条入库原料明细");
    return;
  }
  const itemsPayload: Array<Record<string, unknown>> = [];
  for (let i = 0; i < inboundForm.items.length; i += 1) {
    const line = inboundForm.items[i];
    if (!line.sku_id) {
      ElMessage.warning(`第 ${i + 1} 行请选择原料 SKU`);
      return;
    }
    if (!line.supplier_id) {
      ElMessage.warning(`第 ${i + 1} 行请选择供应商`);
      return;
    }
    if (!line.qty || line.qty <= 0) {
      ElMessage.warning(`第 ${i + 1} 行入库数量必须大于 0`);
      return;
    }
    itemsPayload.push({
      sku_id: line.sku_id,
      supplier_id: line.supplier_id,
      batch_no: line.batch_no.trim(),
      qty: line.qty,
      purchase_price: line.purchase_price || 0,
      ...(line.production_date ? { production_date: line.production_date } : {}),
      ...(line.expire_date ? { expire_date: line.expire_date } : {}),
    });
  }
  submittingInbound.value = true;
  try {
    const res = await inventoryApi.inboundBatch({
      inbound_type: inboundForm.inbound_type,
      warehouse_id: inboundForm.warehouse_id,
      remark: inboundForm.remark.trim(),
      items: itemsPayload,
    });
    inboundDialog.value = false;
    ElMessage.success(`批量入库成功（共 ${res.count} 条，入库单号：${res.inbound_no}）`);
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    submittingInbound.value = false;
  }
}

function openLock(row: InventoryBatch, mode: "lock" | "unlock") {
  lockTarget.value = row;
  lockMode.value = mode;
  lockQty.value = 1;
  lockDialog.value = true;
}

async function submitLock() {
  if (!lockTarget.value) return;
  submittingLock.value = true;
  try {
    if (lockMode.value === "lock") {
      await inventoryApi.lockBatch({ batch_id: lockTarget.value.id, qty: lockQty.value });
    } else {
      await inventoryApi.unlockBatch({ batch_id: lockTarget.value.id, qty: lockQty.value });
    }
    lockDialog.value = false;
    ElMessage.success(lockMode.value === "lock" ? "锁库成功" : "解锁成功");
    await loadAll();
  } finally {
    submittingLock.value = false;
  }
}

onMounted(loadAll);
</script>

<style scoped>
.inbound-items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
}

.inbound-items-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}

.inbound-items-empty {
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
