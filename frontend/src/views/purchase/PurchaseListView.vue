<template>
  <div class="page-card">
    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input v-model="keyword" placeholder="搜索采购单号 / 采购人" clearable style="width: 220px" @keyup.enter="loadList" />
        <el-select v-model="statusFilter" placeholder="入库状态" clearable style="width: 130px" @change="loadList">
          <el-option label="待入库" :value="1" />
          <el-option label="部分入库" :value="2" />
          <el-option label="全部入库" :value="3" />
          <el-option label="已取消" :value="4" />
        </el-select>
        <el-button type="primary" @click="loadList">查询</el-button>
      </div>
      <el-button type="primary" @click="openCreateDialog">新建采购单</el-button>
    </div>

    <el-table :data="list" v-loading="loading" stripe size="small">
      <el-table-column prop="purchase_no" label="采购单号" min-width="155" class-name="mono" />
      <el-table-column label="供应商" min-width="180" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.supplierName(row.supplier_id, row.supplier_name) }}</template>
      </el-table-column>
      <el-table-column label="目标仓库" min-width="120" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
      </el-table-column>
      <el-table-column label="采购人" width="110" show-overflow-tooltip>
        <template #default="{ row }">{{ purchaserLabel(row) }}</template>
      </el-table-column>
      <el-table-column label="采购总额" width="115" align="right">
        <template #default="{ row }">{{ formatMoney(row.total_amount) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="100">
        <template #default="{ row }">
          <el-tag :type="PURCHASE_STATUS_MAP[row.status]?.type || 'info'" size="small">
            {{ PURCHASE_STATUS_MAP[row.status]?.label || row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="expect_arrive_date" label="预计到货日" width="120" />
      <el-table-column label="操作" width="260" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDetail(row.id)">详情</el-button>
          <el-button
            v-if="row.status === 1 || row.status === 2"
            link
            type="success"
            size="small"
            @click="openReceive(row.id, 'partial')"
          >
            分批入库
          </el-button>
          <el-button
            v-if="row.status === 1 || row.status === 2"
            link
            type="primary"
            size="small"
            @click="openReceive(row.id, 'all')"
          >
            全部入库
          </el-button>
          <el-button v-if="row.status === 1" link type="danger" size="small" @click="cancelPo(row.id)">取消</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="page-pagination">
      <el-pagination v-model:current-page="page" :page-size="20" :total="total" layout="total, prev, pager, next" @current-change="loadList" />
    </div>

    <!-- Create PO -->
    <el-dialog v-model="createDialog" title="新建采购订单" width="600px">
      <el-form :model="poForm" label-width="100px">
        <el-form-item label="采购人">
          <el-input :model-value="currentPurchaserName" disabled />
        </el-form-item>
        <el-form-item label="供应商" required>
          <el-select v-model="poForm.supplier_id" placeholder="请选择供应商" filterable style="width: 100%">
            <el-option v-for="s in appStore.suppliers" :key="s.id" :label="s.supplier_name" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="入库仓库" required>
          <el-select v-model="poForm.warehouse_id" placeholder="请选择目标仓库" style="width: 100%">
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="预计到货日">
          <el-date-picker v-model="poForm.expect_arrive_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="采购明细">
          <div style="width: 100%; display: flex; flex-direction: column; gap: 8px">
            <div v-for="(it, idx) in poForm.items" :key="idx" style="display: flex; gap: 8px; align-items: center">
              <el-input-number v-model="it.sku_id" :min="1" placeholder="SKU ID" style="width: 120px" />
              <el-input-number v-model="it.quantity" :min="0.01" placeholder="数量" style="width: 130px" />
              <el-input-number v-model="it.unit_price" :min="0" :precision="2" placeholder="单价" style="width: 140px" />
              <el-button v-if="poForm.items.length > 1" link type="danger" @click="poForm.items.splice(idx, 1)">删</el-button>
            </div>
            <el-button size="small" @click="poForm.items.push({ sku_id: 1, quantity: 10, unit_price: 100 })">+ 添加原料行</el-button>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" @click="submitCreate">创建采购单</el-button>
      </template>
    </el-dialog>

    <!-- Detail Drawer -->
    <el-drawer v-model="detailDrawer" :title="`采购单详情 - ${activePo?.purchase_no || ''}`" size="760px">
      <div v-if="activePo">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="采购单号">{{ activePo.purchase_no }}</el-descriptions-item>
          <el-descriptions-item label="总金额">{{ formatMoney(activePo.total_amount) }}</el-descriptions-item>
          <el-descriptions-item label="采购人">{{ purchaserLabel(activePo) }}</el-descriptions-item>
          <el-descriptions-item label="供应商">{{ appStore.supplierName(activePo.supplier_id, activePo.supplier_name) }}</el-descriptions-item>
          <el-descriptions-item label="目标仓库">{{ appStore.warehouseName(activePo.warehouse_id, activePo.warehouse_name) }}</el-descriptions-item>
        </el-descriptions>

        <h4>采购明细</h4>
        <el-table :data="activePo.items || []" size="small" stripe style="margin-bottom: 16px">
          <el-table-column prop="id" label="明细ID" width="75" />
          <el-table-column label="货物名称" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.product_name || `SKU #${row.sku_id}` }}</template>
          </el-table-column>
          <el-table-column label="规格" width="110">
            <template #default="{ row }">{{ row.package_size || "-" }}</template>
          </el-table-column>
          <el-table-column prop="quantity" label="采购量" width="90" align="right" />
          <el-table-column prop="inbound_qty" label="已入库" width="90" align="right" />
          <el-table-column prop="unit_price" label="单价" width="95" align="right" />
        </el-table>

        <h4>入库批次记录 ({{ activePo.batches?.length || 0 }})</h4>
        <el-table :data="activePo.batches || []" size="small" stripe empty-text="暂无入库记录">
          <el-table-column prop="batch_no" label="批次号" min-width="120" class-name="mono" />
          <el-table-column prop="tracking_no" label="物流单号" min-width="130" class-name="mono">
            <template #default="{ row }">{{ row.tracking_no || "-" }}</template>
          </el-table-column>
          <el-table-column prop="goods_name" label="货物名称" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.goods_name || "-" }}</template>
          </el-table-column>
          <el-table-column prop="spec" label="规格" width="95">
            <template #default="{ row }">{{ row.spec || "-" }}</template>
          </el-table-column>
          <el-table-column label="重量" width="90" align="right">
            <template #default="{ row }">{{ row.weight ?? "-" }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="入库量" width="85" align="right" />
          <el-table-column prop="expire_date" label="保质期至" width="105">
            <template #default="{ row }">{{ row.expire_date || "-" }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>

    <!-- Receive Dialog (Partial / Full Inbound) -->
    <el-dialog
      v-model="receiveDialog"
      :title="receiveMode === 'all' ? '采购全部入库' : '采购分批入库'"
      :width="receiveMode === 'all' ? '920px' : '560px'"
    >
      <el-form :model="recForm" label-width="100px">
        <el-form-item label="物流单号" required>
          <el-input v-model="recForm.tracking_no" placeholder="必填，请输入入库物流单号" />
        </el-form-item>

        <!-- Single-item partial inbound -->
        <template v-if="receiveMode === 'partial' && recForm.items[0]">
          <el-form-item label="采购明细" required>
            <el-select
              v-model="recForm.items[0].purchase_item_id"
              style="width: 100%"
              @change="onPartialItemChange"
            >
              <el-option
                v-for="it in pendingItems"
                :key="it.id"
                :label="`明细#${it.id} · ${it.product_name || `SKU:${it.sku_id}`} (${it.package_size || '-'}) 待入:${pendingQty(it)}`"
                :value="it.id"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="货物名称" required>
            <el-input v-model="recForm.items[0].goods_name" placeholder="必填，是什么货物" />
          </el-form-item>
          <el-form-item label="货物规格" required>
            <el-input v-model="recForm.items[0].spec" placeholder="必填，如 25kg/桶" />
          </el-form-item>
          <el-form-item label="重量 (kg)" required>
            <el-input-number
              v-model="recForm.items[0].weight"
              :min="0.0001"
              :precision="2"
              placeholder="必填，多少重量"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="本次入库量" required>
            <el-input-number v-model="recForm.items[0].inbound_qty" :min="0.01" style="width: 100%" />
          </el-form-item>
          <el-form-item label="原料批次号" required>
            <el-input v-model="recForm.items[0].batch_no" placeholder="如 LOT-20261202" />
          </el-form-item>
          <el-form-item label="保质期至">
            <el-date-picker
              v-model="recForm.items[0].expire_date"
              type="date"
              value-format="YYYY-MM-DD"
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
                <el-input v-model="row.goods_name" size="small" placeholder="是什么货物" />
              </template>
            </el-table-column>
            <el-table-column label="规格 *" width="120">
              <template #default="{ row }">
                <el-input v-model="row.spec" size="small" placeholder="如 25kg/桶" />
              </template>
            </el-table-column>
            <el-table-column label="重量 (kg) *" width="125">
              <template #default="{ row }">
                <el-input-number
                  v-model="row.weight"
                  :min="0.0001"
                  :precision="2"
                  size="small"
                  controls-position="right"
                  placeholder="重量"
                  style="width: 105px"
                />
              </template>
            </el-table-column>
            <el-table-column label="入库量" width="95" align="right">
              <template #default="{ row }">
                <strong>{{ row.inbound_qty }}</strong>
              </template>
            </el-table-column>
            <el-table-column label="批次号 *" width="145">
              <template #default="{ row }">
                <el-input v-model="row.batch_no" size="small" placeholder="如 LOT-001" />
              </template>
            </el-table-column>
            <el-table-column label="保质期至" width="145">
              <template #default="{ row }">
                <el-date-picker
                  v-model="row.expire_date"
                  type="date"
                  value-format="YYYY-MM-DD"
                  size="small"
                  style="width: 125px"
                />
              </template>
            </el-table-column>
          </el-table>
        </template>

        <el-form-item label="入库备注">
          <el-input v-model="recForm.remark" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="receiveDialog = false">取消</el-button>
        <el-button type="primary" :loading="receiving" @click="submitReceive">
          {{ receiveMode === "all" ? "确认全部入库" : "确认入库" }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { purchaseApi } from "@/api/purchase";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { PurchaseOrder, PurchaseOrderItem } from "@/types/api";
import { formatMoney, PURCHASE_STATUS_MAP } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

interface ReceiveLineDraft {
  purchase_item_id: number;
  inbound_qty: number;
  batch_no: string;
  goods_name: string;
  spec: string;
  weight: number | undefined;
  expire_date: string | undefined;
}

const appStore = useAppStore();
const authStore = useAuthStore();

const currentPurchaserName = computed(() => {
  const empId = authStore.user?.employee_id;
  if (empId) {
    const emp = appStore.employees.find((e) => e.id === empId);
    if (emp?.name) return emp.name;
  }
  return authStore.user?.username || "-";
});

function purchaserLabel(po: PurchaseOrder): string {
  if (po.purchaser_name) return po.purchaser_name;
  if (po.employee_id) {
    const emp = appStore.employees.find((e) => e.id === po.employee_id);
    if (emp?.name) return emp.name;
    return `员工 #${po.employee_id}`;
  }
  return "-";
}

function pendingQty(it: PurchaseOrderItem): number {
  return Math.max(0, Number((Number(it.quantity) - Number(it.inbound_qty || 0)).toFixed(4)));
}

const loading = ref(false);
const keyword = ref("");
const statusFilter = ref<number | undefined>(undefined);
const page = ref(1);
const total = ref(0);
const list = ref<PurchaseOrder[]>([]);

const createDialog = ref(false);
const poForm = reactive({
  supplier_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  expect_arrive_date: undefined as string | undefined,
  items: [{ sku_id: 1, quantity: 10, unit_price: 100 }],
});

function openCreateDialog() {
  poForm.supplier_id = appStore.suppliers[0]?.id;
  poForm.warehouse_id = appStore.warehouses[0]?.id;
  poForm.expect_arrive_date = undefined;
  poForm.items = [{ sku_id: 1, quantity: 10, unit_price: 100 }];
  createDialog.value = true;
}

const detailDrawer = ref(false);
const receiveDialog = ref(false);
const receiving = ref(false);
const receiveMode = ref<"partial" | "all">("partial");
const activePo = ref<PurchaseOrder | null>(null);
const pendingItems = computed(() =>
  (activePo.value?.items || []).filter((it) => pendingQty(it) > 0),
);

const recForm = reactive({
  tracking_no: "",
  remark: "",
  items: [] as ReceiveLineDraft[],
});

function makeReceiveDraft(it: PurchaseOrderItem): ReceiveLineDraft {
  return {
    purchase_item_id: it.id,
    inbound_qty: pendingQty(it),
    batch_no: "",
    goods_name: it.product_name || "",
    spec: it.package_size || "",
    weight: undefined,
    expire_date: undefined,
  };
}

function onPartialItemChange(itemId: number) {
  const matched = pendingItems.value.find((it) => it.id === itemId);
  if (!matched || !recForm.items[0]) return;
  recForm.items[0].inbound_qty = pendingQty(matched);
  recForm.items[0].goods_name = matched.product_name || "";
  recForm.items[0].spec = matched.package_size || "";
}

async function loadList() {
  loading.value = true;
  try {
    const res = await purchaseApi.list({
      page: page.value,
      page_size: 20,
      keyword: keyword.value || undefined,
      status: statusFilter.value,
    });
    list.value = res.items;
    total.value = res.pagination.total;
  } finally {
    loading.value = false;
  }
}

async function submitCreate() {
  try {
    await purchaseApi.create(poForm);
    createDialog.value = false;
    ElMessage.success("采购单创建成功");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function openDetail(id: number) {
  try {
    activePo.value = await purchaseApi.get(id);
    detailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function openReceive(id: number, mode: "partial" | "all") {
  try {
    activePo.value = await purchaseApi.get(id);
  } catch {
    return;
  }
  const remain = (activePo.value.items || []).filter((it) => pendingQty(it) > 0);
  if (!remain.length) {
    ElMessage.info("该采购单已无待入库明细");
    return;
  }
  receiveMode.value = mode;
  recForm.tracking_no = "";
  recForm.remark = "";
  recForm.items =
    mode === "all" ? remain.map((it) => makeReceiveDraft(it)) : [makeReceiveDraft(remain[0])];
  receiveDialog.value = true;
}

async function submitReceive() {
  if (!activePo.value || !recForm.items.length) return;
  const trackingNo = recForm.tracking_no.trim();
  if (!trackingNo) {
    ElMessage.warning("请填写物流单号");
    return;
  }
  const payloadItems: Array<Record<string, unknown>> = [];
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
      ElMessage.warning(`${prefix}请填写有效的货物重量`);
      return;
    }
    if (!line.inbound_qty || line.inbound_qty <= 0) {
      ElMessage.warning(`${prefix}本次入库量必须大于 0`);
      return;
    }
    if (!line.batch_no.trim()) {
      ElMessage.warning(`${prefix}请填写原料批次号`);
      return;
    }
    payloadItems.push({
      purchase_item_id: line.purchase_item_id,
      inbound_qty: line.inbound_qty,
      batch_no: line.batch_no.trim(),
      goods_name: line.goods_name.trim(),
      spec: line.spec.trim(),
      weight: line.weight,
      ...(line.expire_date ? { expire_date: line.expire_date } : {}),
    });
  }

  receiving.value = true;
  try {
    await purchaseApi.receive(activePo.value.id, {
      tracking_no: trackingNo,
      remark: recForm.remark.trim(),
      items: payloadItems,
    });
    receiveDialog.value = false;
    ElMessage.success(receiveMode.value === "all" ? "采购全部入库成功" : "采购入库成功");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    receiving.value = false;
  }
}

async function cancelPo(id: number) {
  if (!(await confirmAction("确认取消该采购单？", "取消采购单"))) return;
  try {
    await purchaseApi.cancel(id);
    ElMessage.success("采购单已取消");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

onMounted(loadList);
</script>
