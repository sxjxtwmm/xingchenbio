<template>
  <div class="page-card">
    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input v-model="keyword" placeholder="搜索采购单号 / 采购人" clearable style="width: 220px" @keyup.enter="handleSearch" />
        <el-select v-model="statusFilter" placeholder="入库状态" clearable style="width: 130px" @change="handleSearch">
          <el-option label="待入库" :value="1" />
          <el-option label="部分入库" :value="2" />
          <el-option label="全部入库" :value="3" />
          <el-option label="已取消" :value="4" />
        </el-select>
        <el-button type="primary" @click="handleSearch">查询</el-button>
      </div>
      <el-button v-perm="'purchase:write'" type="primary" @click="openCreateDialog">新建采购单</el-button>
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
            v-perm="'purchase:receive'"
            link
            type="success"
            size="small"
            @click="openReceive(row.id, 'partial')"
          >
            分批入库
          </el-button>
          <el-button
            v-if="row.status === 1 || row.status === 2"
            v-perm="'purchase:receive'"
            link
            type="primary"
            size="small"
            @click="openReceive(row.id, 'all')"
          >
            全部入库
          </el-button>
          <el-button v-if="row.status === 1" v-perm="'purchase:write'" link type="danger" size="small" @click="cancelPo(row.id)">取消</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="page-pagination">
      <el-pagination v-model:current-page="page" :page-size="20" :total="total" layout="total, prev, pager, next" @current-change="loadList" />
    </div>

    <!-- Create PO -->
    <el-dialog v-model="createDialog" title="新建采购订单（自动带出供应商有效报价）" width="840px">
      <el-form :model="poForm" label-width="95px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="采购人">
              <el-input :model-value="currentPurchaserName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="供应商" required>
              <el-select
                v-model="poForm.supplier_id"
                placeholder="请选择供应商"
                filterable
                style="width: 100%"
                @change="onSupplierChange"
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
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="入库仓库" required>
              <el-select v-model="poForm.warehouse_id" placeholder="请选择目标仓库" style="width: 100%">
                <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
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
              <el-input-number
                v-model="poForm.shipping_fee"
                :min="0"
                :precision="2"
                controls-position="right"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="采购备注">
              <el-input v-model="poForm.remark" placeholder="选填，如付款条件、包装要求等" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-table :data="poForm.items" size="small" border style="margin-bottom: 10px">
          <el-table-column label="原料 SKU *" min-width="240">
            <template #default="{ row }">
              <el-select
                v-model="row.sku_id"
                filterable
                placeholder="选择原料 SKU"
                style="width: 100%"
                @change="onPoSkuChange(row)"
              >
                <el-option
                  v-for="c in skuCatalog"
                  :key="c.sku_id"
                  :label="`${c.sku_code} · ${c.product_name}${c.package_size ? ` (${c.package_size})` : ''}`"
                  :value="c.sku_id"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="匹配报价" width="150">
            <template #default="{ row }">
              <el-tag v-if="row.quote_no" type="success" size="small" class="mono">{{ row.quote_no }}</el-tag>
              <span v-else style="font-size: 11px; color: var(--xc-text-muted)">无有效报价</span>
            </template>
          </el-table-column>
          <el-table-column label="数量 *" width="115">
            <template #default="{ row }">
              <el-input-number v-model="row.quantity" :min="0.01" size="small" controls-position="right" style="width: 95px" />
            </template>
          </el-table-column>
          <el-table-column label="采购单价 (¥) *" width="130">
            <template #default="{ row }">
              <el-input-number v-model="row.unit_price" :min="0" :precision="4" size="small" controls-position="right" style="width: 110px" />
            </template>
          </el-table-column>
          <el-table-column label="行小计" width="105" align="right">
            <template #default="{ row }">{{ formatMoney(Number(row.quantity || 0) * Number(row.unit_price || 0)) }}</template>
          </el-table-column>
          <el-table-column width="52" align="center">
            <template #default="{ $index }">
              <el-button v-if="poForm.items.length > 1" link type="danger" @click="poForm.items.splice($index, 1)">删</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px">
          <el-button size="small" @click="addPoLine">+ 添加原料行</el-button>
          <div style="font-size: 13px">
            货款合计：<strong>{{ formatMoney(poItemsTotal) }}</strong>
            <span style="margin-left: 14px">采购运费：<strong>{{ formatMoney(poForm.shipping_fee || 0) }}</strong></span>
            <span style="margin-left: 14px">
              含运费总额：<strong style="color: var(--el-color-primary)">{{ formatMoney(poItemsTotal + Number(poForm.shipping_fee || 0)) }}</strong>
            </span>
          </div>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="creatingPo" @click="submitCreate">创建采购单</el-button>
      </template>
    </el-dialog>

    <!-- Detail Drawer -->
    <el-drawer v-model="detailDrawer" :title="`采购单详情 - ${activePo?.purchase_no || ''}`" size="820px">
      <div v-if="activePo">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="采购单号">{{ activePo.purchase_no }}</el-descriptions-item>
          <el-descriptions-item label="货款总金额">{{ formatMoney(activePo.total_amount) }}</el-descriptions-item>
          <el-descriptions-item label="采购运费">{{ formatMoney(activePo.shipping_fee) }}</el-descriptions-item>
          <el-descriptions-item label="预计到货日">{{ activePo.expect_arrive_date || "-" }}</el-descriptions-item>
          <el-descriptions-item label="采购人">{{ purchaserLabel(activePo) }}</el-descriptions-item>
          <el-descriptions-item label="供应商">{{ appStore.supplierName(activePo.supplier_id, activePo.supplier_name) }}</el-descriptions-item>
          <el-descriptions-item label="目标仓库">{{ appStore.warehouseName(activePo.warehouse_id, activePo.warehouse_name) }}</el-descriptions-item>
          <el-descriptions-item label="采购备注">{{ activePo.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>采购明细</h4>
        <el-table :data="activePo.items || []" size="small" stripe style="margin-bottom: 16px">
          <el-table-column prop="id" label="明细ID" width="75" />
          <el-table-column label="货物名称" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.product_name || `SKU #${row.sku_id}` }}</template>
          </el-table-column>
          <el-table-column label="规格" width="100">
            <template #default="{ row }">{{ row.package_size || "-" }}</template>
          </el-table-column>
          <el-table-column label="关联报价" width="145" class-name="mono">
            <template #default="{ row }">
              <el-tag v-if="row.quote_no || row.quote_id" type="success" size="small">
                {{ row.quote_no || `#${row.quote_id}` }}
              </el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column prop="quantity" label="采购量" width="85" align="right" />
          <el-table-column prop="inbound_qty" label="已入库" width="85" align="right" />
          <el-table-column prop="unit_price" label="单价" width="95" align="right" />
        </el-table>

        <h4>入库批次记录 ({{ activePo.batches?.length || 0 }})</h4>
        <el-table :data="activePo.batches || []" size="small" stripe empty-text="暂无入库记录">
          <el-table-column prop="inbound_no" label="入库单号" min-width="165" class-name="mono">
            <template #default="{ row }">{{ row.inbound_no || "-" }}</template>
          </el-table-column>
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
          <el-table-column label="重量" width="85" align="right">
            <template #default="{ row }">{{ row.weight ?? "-" }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="入库量" width="80" align="right" />
          <el-table-column prop="production_date" label="生产日期" width="105">
            <template #default="{ row }">{{ row.production_date || "-" }}</template>
          </el-table-column>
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
      :width="receiveMode === 'all' ? '1060px' : '560px'"
    >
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
          <el-form-item label="原料批次号">
            <el-input v-model="recForm.items[0].batch_no" placeholder="选填，可填厂家批号；留空自动生成独立 LOT 批号" />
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
            <el-table-column label="原料批次号" width="160">
              <template #default="{ row }">
                <el-input v-model="row.batch_no" size="small" placeholder="可填厂家批号/留空自动生成LOT" />
              </template>
            </el-table-column>
            <el-table-column label="生产日期" width="145">
              <template #default="{ row }">
                <el-date-picker
                  v-model="row.production_date"
                  type="date"
                  value-format="YYYY-MM-DD"
                  size="small"
                  style="width: 125px"
                />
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
import { inventoryApi } from "@/api/inventory";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import { purchaseApi } from "@/api/purchase";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type {
  PurchaseOrder,
  PurchaseOrderItem,
  SkuCostItem,
  SupplierQuote,
} from "@/types/api";
import { formatMoney, PURCHASE_STATUS_MAP } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

interface PoLineDraft {
  sku_id: number | undefined;
  quote_id: number | null;
  quote_no: string;
  quantity: number;
  unit_price: number;
}

interface ReceiveLineDraft {
  purchase_item_id: number;
  inbound_qty: number;
  batch_no: string;
  goods_name: string;
  spec: string;
  weight: number | undefined;
  production_date: string | undefined;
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
const creatingPo = ref(false);
const skuCatalog = ref<SkuCostItem[]>([]);
const supplierQuotes = ref<SupplierQuote[]>([]);

function makePoLine(skuId?: number): PoLineDraft {
  return {
    sku_id: skuId,
    quote_id: null,
    quote_no: "",
    quantity: 10,
    unit_price: 0,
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

const poItemsTotal = computed(() =>
  poForm.items.reduce((acc, it) => acc + Number(it.quantity || 0) * Number(it.unit_price || 0), 0),
);

function applyQuoteToPoLine(row: PoLineDraft) {
  if (!row.sku_id) {
    row.quote_id = null;
    row.quote_no = "";
    return;
  }
  const matched = supplierQuotes.value.find((q) => q.sku_id === row.sku_id);
  if (matched) {
    row.quote_id = matched.id;
    row.quote_no = matched.quote_no;
    row.unit_price = Number(matched.quote_price);
  } else {
    row.quote_id = null;
    row.quote_no = "";
    const skuMeta = skuCatalog.value.find((c) => c.sku_id === row.sku_id);
    if (!row.unit_price && skuMeta && Number(skuMeta.cost_price) > 0) {
      row.unit_price = Number(skuMeta.cost_price);
    }
  }
}

async function loadSupplierActiveQuotes(supplierId?: number) {
  if (!supplierId) {
    supplierQuotes.value = [];
    return;
  }
  try {
    const res = await partnerApi.listQuotes({
      supplier_id: supplierId,
      active_only: true,
      page_size: 100,
    });
    supplierQuotes.value = res.items;
  } catch {
    supplierQuotes.value = [];
  }
}

async function onSupplierChange() {
  await loadSupplierActiveQuotes(poForm.supplier_id);
  poForm.items.forEach((row) => applyQuoteToPoLine(row));
}

function onPoSkuChange(row: PoLineDraft) {
  applyQuoteToPoLine(row);
}

function addPoLine() {
  const line = makePoLine(skuCatalog.value[0]?.sku_id);
  applyQuoteToPoLine(line);
  poForm.items.push(line);
}

async function openCreateDialog() {
  try {
    skuCatalog.value = await productApi.listSkuCostCatalog();
  } catch {
    skuCatalog.value = [];
  }
  poForm.supplier_id = appStore.suppliers[0]?.id;
  poForm.warehouse_id = appStore.warehouses[0]?.id;
  poForm.expect_arrive_date = undefined;
  poForm.shipping_fee = 0;
  poForm.remark = "";
  await loadSupplierActiveQuotes(poForm.supplier_id);
  const firstLine = makePoLine(skuCatalog.value[0]?.sku_id);
  applyQuoteToPoLine(firstLine);
  poForm.items = [firstLine];
  createDialog.value = true;
}

const detailDrawer = ref(false);
const receiveDialog = ref(false);
const receiving = ref(false);
const receiveMode = ref<"partial" | "all">("partial");
const previewInboundNo = ref("");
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
    production_date: undefined,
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

function handleSearch() {
  page.value = 1;
  loadList();
}

async function submitCreate() {
  if (!poForm.supplier_id) {
    ElMessage.warning("请选择供应商");
    return;
  }
  if (!poForm.warehouse_id) {
    ElMessage.warning("请选择入库仓库");
    return;
  }
  const validItems = poForm.items
    .filter((it) => it.sku_id)
    .map((it) => ({
      sku_id: it.sku_id,
      ...(it.quote_id ? { quote_id: it.quote_id } : {}),
      quantity: it.quantity,
      unit_price: it.unit_price,
    }));
  if (!validItems.length) {
    ElMessage.warning("请至少选择一个原料 SKU");
    return;
  }
  creatingPo.value = true;
  try {
    await purchaseApi.create({
      supplier_id: poForm.supplier_id,
      warehouse_id: poForm.warehouse_id,
      expect_arrive_date: poForm.expect_arrive_date || undefined,
      shipping_fee: poForm.shipping_fee || 0,
      remark: poForm.remark.trim(),
      items: validItems,
    });
    createDialog.value = false;
    ElMessage.success("采购单创建成功");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    creatingPo.value = false;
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
  previewInboundNo.value = "";
  inventoryApi
    .previewInboundNo({ inbound_type: "CG", warehouse_id: activePo.value.warehouse_id })
    .then((res) => {
      previewInboundNo.value = res.inbound_no;
    })
    .catch(() => {});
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
    payloadItems.push({
      purchase_item_id: line.purchase_item_id,
      inbound_qty: line.inbound_qty,
      batch_no: line.batch_no.trim(),
      goods_name: line.goods_name.trim(),
      spec: line.spec.trim(),
      weight: line.weight,
      ...(line.production_date ? { production_date: line.production_date } : {}),
      ...(line.expire_date ? { expire_date: line.expire_date } : {}),
    });
  }

  if (receiveMode.value === "all") {
    const totalQty = recForm.items.reduce((sum, it) => sum + Number(it.inbound_qty || 0), 0);
    const whName = appStore.warehouseName(activePo.value.warehouse_id, activePo.value.warehouse_name);
    const confirmed = await confirmAction(
      `确认对采购单【${activePo.value.purchase_no}】执行全部入库？入库仓库：${whName}，物流单号：${trackingNo}，共 ${payloadItems.length} 个品项（合计入库量 ${totalQty}）。确认后将写入库存并置为「全部入库」。`,
      "二次确认：全部入库",
    );
    if (!confirmed) return;
  }

  receiving.value = true;
  try {
    const res = await purchaseApi.receive(activePo.value.id, {
      tracking_no: trackingNo,
      remark: recForm.remark.trim(),
      items: payloadItems,
    });
    receiveDialog.value = false;
    const noHint = res?.inbound_no ? `，入库单号：${res.inbound_no}` : "";
    ElMessage.success(
      `${receiveMode.value === "all" ? "采购全部入库成功" : "采购入库成功"}${noHint}`,
    );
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
