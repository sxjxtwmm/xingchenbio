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
          </div>
          <div>
            <el-button v-perm="'inventory:write'" type="primary" @click="openInboundDialog">手动批次入库</el-button>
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
          <el-table-column prop="stock_qty" label="总库存" width="95" align="right" />
          <el-table-column prop="available_qty" label="可用库存" width="95" align="right" />
          <el-table-column prop="locked_qty" label="锁定库存" width="95" align="right" />
          <el-table-column prop="purchase_price" label="采购单价" width="95" align="right" />
          <el-table-column prop="production_date" label="生产日期" width="115">
            <template #default="{ row }">{{ row.production_date || "-" }}</template>
          </el-table-column>
          <el-table-column prop="expire_date" label="保质期到期日" width="120">
            <template #default="{ row }">{{ row.expire_date || "-" }}</template>
          </el-table-column>
          <el-table-column label="操作" width="185">
            <template #default="{ row }">
              <el-button v-perm="'inventory:write'" link type="warning" size="small" @click="openLock(row, 'lock')">锁库</el-button>
              <el-button v-perm="'inventory:write'" link type="success" size="small" @click="openLock(row, 'unlock')">解锁</el-button>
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

    <!-- Inbound Dialog -->
    <el-dialog v-model="inboundDialog" title="手动批次入库" width="520px">
      <el-form :model="inboundForm" label-width="105px">
        <el-form-item label="入库类型" required>
          <el-select v-model="inboundForm.inbound_type" style="width: 100%" @change="refreshInboundPreview">
            <el-option label="CG - 采购入库" value="CG" />
            <el-option label="XT - 调拨入库" value="XT" />
            <el-option label="TH - 退货入库" value="TH" />
            <el-option label="SC - 生产投料回库" value="SC" />
          </el-select>
        </el-form-item>
        <el-form-item label="仓库" required>
          <el-select v-model="inboundForm.warehouse_id" placeholder="请选择仓库" style="width: 100%" @change="refreshInboundPreview">
            <el-option
              v-for="w in appStore.warehouses"
              :key="w.id"
              :label="`${w.warehouse_code} · ${w.warehouse_name}`"
              :value="w.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="预计入库单号">
          <el-tag type="primary" class="mono" style="font-size: 13px">
            {{ inboundNoPreview || "选择仓库后自动预览" }}
          </el-tag>
          <div style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
            格式：入库类型码 + 日期(8位) - 仓库编码 - 当日4位流水（次日重置从 0001 开始）
          </div>
        </el-form-item>
        <el-form-item label="原料 SKU" required>
          <el-select v-model="inboundForm.sku_id" filterable placeholder="搜索选择原料 SKU" style="width: 100%">
            <el-option
              v-for="s in skuOptions"
              :key="s.sku_id"
              :label="`${s.sku_code} · ${s.product_name}${s.package_size ? ` (${s.package_size})` : ''}`"
              :value="s.sku_id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="供应商" required>
          <el-select v-model="inboundForm.supplier_id" placeholder="请选择供应商" filterable style="width: 100%">
            <el-option
              v-for="s in appStore.suppliers"
              :key="s.id"
              :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
              :value="s.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="原料批次号">
          <el-input v-model="inboundForm.batch_no" placeholder="选填，可填厂家批号；留空自动生成 LOT20261202-0001" />
        </el-form-item>
        <el-form-item label="入库数量" required><el-input-number v-model="inboundForm.qty" :min="0.0001" style="width: 100%" /></el-form-item>
        <el-form-item label="入库单价"><el-input-number v-model="inboundForm.purchase_price" :min="0" :precision="4" style="width: 100%" /></el-form-item>
        <el-form-item label="生产日期">
          <el-date-picker v-model="inboundForm.production_date" type="date" value-format="YYYY-MM-DD" placeholder="选填，批次生产日期" style="width: 100%" />
        </el-form-item>
        <el-form-item label="有效期至">
          <el-date-picker v-model="inboundForm.expire_date" type="date" value-format="YYYY-MM-DD" placeholder="选填，保质期到期日" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="inboundDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingInbound" @click="submitInbound">确认入库</el-button>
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
        <el-form-item label="操作数量" required><el-input-number v-model="lockQty" :min="0.0001" style="width: 100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="lockDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingLock" @click="submitLock">确认</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { inventoryApi } from "@/api/inventory";
import { productApi } from "@/api/product";
import { useAppStore } from "@/stores/app";
import type { InboundType, InventoryBatch, InventoryLog, SkuCostItem, StockSummaryRow } from "@/types/api";
import { formatDateTime, INBOUND_TYPE_MAP } from "@/utils/format";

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
  sku_id: undefined as number | undefined,
  supplier_id: undefined as number | undefined,
  batch_no: "",
  qty: 10,
  purchase_price: 0,
  production_date: undefined as string | undefined,
  expire_date: undefined as string | undefined,
});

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
  inboundForm.sku_id = skuOptions.value[0]?.sku_id;
  inboundForm.supplier_id = appStore.suppliers[0]?.id;
  inboundForm.batch_no = "";
  inboundForm.qty = 10;
  inboundForm.purchase_price = 0;
  inboundForm.production_date = undefined;
  inboundForm.expire_date = undefined;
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
const scrapForm = reactive({ qty: 1, reason: "" });

function openScrap(row: InventoryBatch) {
  scrapTarget.value = row;
  scrapForm.qty = Math.max(Number(row.stock_qty || 0), 0.0001);
  scrapForm.reason = "";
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
    ElMessage.warning("请选择仓库");
    return;
  }
  if (!inboundForm.sku_id) {
    ElMessage.warning("请选择原料 SKU");
    return;
  }
  if (!inboundForm.supplier_id) {
    ElMessage.warning("请选择供应商");
    return;
  }
  submittingInbound.value = true;
  try {
    const created = await inventoryApi.inbound({
      ...inboundForm,
      batch_no: inboundForm.batch_no.trim(),
    });
    inboundDialog.value = false;
    ElMessage.success(created?.inbound_no ? `入库成功，入库单号：${created.inbound_no}` : "入库成功");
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
