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
            <el-button type="primary" @click="inboundDialog = true">手动批次入库</el-button>
          </div>
        </div>

        <el-table :data="batches" stripe size="small">
          <el-table-column prop="id" label="批次ID" width="75" />
          <el-table-column prop="batch_no" label="批次编号" min-width="140" class-name="mono" />
          <el-table-column label="仓库" min-width="115" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
          </el-table-column>
          <el-table-column prop="sku_id" label="SKU ID" width="80" />
          <el-table-column prop="stock_qty" label="总库存" width="95" align="right" />
          <el-table-column prop="available_qty" label="可用库存" width="95" align="right" />
          <el-table-column prop="locked_qty" label="锁定库存" width="95" align="right" />
          <el-table-column prop="purchase_price" label="采购单价" width="95" align="right" />
          <el-table-column prop="expire_date" label="保质期到期日" width="120" />
          <el-table-column label="操作" width="130">
            <template #default="{ row }">
              <el-button link type="warning" size="small" @click="openLock(row, 'lock')">锁库</el-button>
              <el-button link type="success" size="small" @click="openLock(row, 'unlock')">解锁</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- SKU Summary -->
      <el-tab-pane label="SKU 库存汇总" name="summary">
        <el-table :data="summary" stripe size="small">
          <el-table-column prop="sku_id" label="SKU ID" width="120" />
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
        <el-table :data="alerts" stripe size="small">
          <el-table-column prop="batch_no" label="批次号" min-width="140" class-name="mono" />
          <el-table-column prop="sku_id" label="SKU ID" width="90" />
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
        <el-table :data="logs" stripe size="small">
          <el-table-column prop="id" label="流水ID" width="80" />
          <el-table-column prop="type" label="类型" width="90">
            <template #default="{ row }"><el-tag size="small">{{ row.type }}</el-tag></template>
          </el-table-column>
          <el-table-column prop="sku_id" label="SKU" width="75" />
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
    <el-dialog v-model="inboundDialog" title="手动批次入库" width="480px">
      <el-form :model="inboundForm" label-width="100px">
        <el-form-item label="仓库" required>
          <el-select v-model="inboundForm.warehouse_id" style="width: 100%">
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="SKU ID" required><el-input-number v-model="inboundForm.sku_id" :min="1" style="width: 100%" /></el-form-item>
        <el-form-item label="供应商" required>
          <el-select v-model="inboundForm.supplier_id" placeholder="请选择供应商" filterable style="width: 100%">
            <el-option v-for="s in appStore.suppliers" :key="s.id" :label="s.supplier_name" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="批次号" required><el-input v-model="inboundForm.batch_no" placeholder="如 LOT-20261201" /></el-form-item>
        <el-form-item label="入库数量" required><el-input-number v-model="inboundForm.qty" :min="0.0001" style="width: 100%" /></el-form-item>
        <el-form-item label="入库单价"><el-input-number v-model="inboundForm.purchase_price" :min="0" :precision="4" style="width: 100%" /></el-form-item>
        <el-form-item label="有效期至">
          <el-date-picker v-model="inboundForm.expire_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="inboundDialog = false">取消</el-button>
        <el-button type="primary" @click="submitInbound">确认入库</el-button>
      </template>
    </el-dialog>

    <!-- Lock / Unlock Dialog -->
    <el-dialog v-model="lockDialog" :title="lockMode === 'lock' ? '批次锁定库存' : '批次解锁库存'" width="400px">
      <el-form label-width="85px">
        <el-form-item label="批次号"><el-input :model-value="lockTarget?.batch_no || ''" disabled /></el-form-item>
        <el-form-item label="操作数量" required><el-input-number v-model="lockQty" :min="0.0001" style="width: 100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="lockDialog = false">取消</el-button>
        <el-button type="primary" @click="submitLock">确认</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { inventoryApi } from "@/api/inventory";
import { useAppStore } from "@/stores/app";
import type { InventoryBatch, InventoryLog, StockSummaryRow } from "@/types/api";
import { formatDateTime } from "@/utils/format";

const appStore = useAppStore();
const activeTab = ref("batches");
const whFilter = ref<number | undefined>(undefined);
const warningDays = ref(90);

const batches = ref<InventoryBatch[]>([]);
const summary = ref<StockSummaryRow[]>([]);
const alerts = ref<InventoryBatch[]>([]);
const logs = ref<InventoryLog[]>([]);

const inboundDialog = ref(false);
const inboundForm = reactive({
  warehouse_id: undefined as number | undefined,
  sku_id: 1,
  supplier_id: undefined as number | undefined,
  batch_no: "",
  qty: 10,
  purchase_price: 0,
  expire_date: undefined as string | undefined,
});

const lockDialog = ref(false);
const lockMode = ref<"lock" | "unlock">("lock");
const lockTarget = ref<InventoryBatch | null>(null);
const lockQty = ref(1);

async function loadAll() {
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
}

async function submitInbound() {
  await inventoryApi.inbound(inboundForm);
  inboundDialog.value = false;
  ElMessage.success("入库成功");
  await loadAll();
}

function openLock(row: InventoryBatch, mode: "lock" | "unlock") {
  lockTarget.value = row;
  lockMode.value = mode;
  lockQty.value = 1;
  lockDialog.value = true;
}

async function submitLock() {
  if (!lockTarget.value) return;
  if (lockMode.value === "lock") {
    await inventoryApi.lockBatch({ batch_id: lockTarget.value.id, qty: lockQty.value });
  } else {
    await inventoryApi.unlockBatch({ batch_id: lockTarget.value.id, qty: lockQty.value });
  }
  lockDialog.value = false;
  ElMessage.success(lockMode.value === "lock" ? "锁库成功" : "解锁成功");
  await loadAll();
}

onMounted(loadAll);
</script>
