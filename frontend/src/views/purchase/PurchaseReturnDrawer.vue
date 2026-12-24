<template>
  <component
    :is="standalone ? 'div' : 'el-drawer'"
    v-bind="
      standalone
        ? { class: 'page-card' }
        : { modelValue, title: '采购退货出库', size: '92%' }
    "
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <div class="pr-wrap">
      <div class="page-toolbar">
        <div class="page-toolbar-left">
          <el-select v-model="query.supplier_id" placeholder="供应商" clearable filterable style="width: 195px" @change="search">
            <el-option
              v-for="s in appStore.suppliers"
              :key="s.id"
              :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
              :value="s.id"
            />
          </el-select>
          <el-select v-model="query.warehouse_id" placeholder="仓库" clearable style="width: 145px" @change="search">
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
          <el-select v-model="query.status" placeholder="状态" clearable style="width: 140px" @change="search">
            <el-option v-for="(cfg, key) in PURCHASE_RETURN_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
          </el-select>
          <el-input
            v-model="query.keyword"
            placeholder="退货单号 / 采购单号"
            clearable
            style="width: 195px"
            @keyup.enter="search"
          />
          <el-button type="primary" @click="search">查询</el-button>
        </div>
        <div class="page-toolbar-actions">
          <el-button v-perm="'purchase:return'" type="primary" icon="Plus" @click="openCreate">
            新建退供单
          </el-button>
        </div>
      </div>

      <ConfigurableTable
        table-key="purchase.return"
        :data="rows"
        v-loading="loading"
        stripe
        size="small"
        :action-default-width="240"
        empty-text="暂无采购退货单"
      >
        <el-table-column prop="return_no" label="退货单号" min-width="160" class-name="mono" />
        <el-table-column label="供应商" min-width="170" show-overflow-tooltip>
          <template #default="{ row }">{{ appStore.supplierName(row.supplier_id, row.supplier_name) }}</template>
        </el-table-column>
        <el-table-column label="仓库" width="115" show-overflow-tooltip>
          <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="110" align="center">
          <template #default="{ row }">
            <el-tag :type="PURCHASE_RETURN_STATUS_MAP[row.status]?.type || 'info'" size="small">
              {{ PURCHASE_RETURN_STATUS_MAP[row.status]?.label || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="数量 / 成本" width="135" align="right">
          <template #default="{ row }">
            <div>{{ row.total_qty != null ? formatQtyNumber(row.total_qty) : "-" }}</div>
            <div class="sub">{{ formatMoney(row.total_cost_amount) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="物流" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.tracking_no">{{ row.logistics_company }} {{ row.tracking_no }}</span>
            <span v-else class="sub">-</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="160">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="240" fixed="right" align="center">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row.id)">详情</el-button>
            <template v-if="row.status === 'PENDING_APPROVAL'">
              <el-button
                v-if="authStore.hasPerm('purchase:return_approve')"
                link
                type="success"
                size="small"
                :loading="rowLock.isBusy(row.id)"
                @click="doApprove(row.id)"
              >
                审批
              </el-button>
              <el-button
                v-if="authStore.hasPerm('purchase:return_approve')"
                link
                type="danger"
                size="small"
                :loading="rowLock.isBusy(row.id)"
                @click="doReject(row.id)"
              >
                驳回
              </el-button>
              <el-button
                v-if="authStore.hasPerm('purchase:return')"
                link
                type="info"
                size="small"
                :loading="rowLock.isBusy(row.id)"
                @click="doCancel(row.id)"
              >
                取消
              </el-button>
            </template>
            <template v-if="row.status === 'APPROVED'">
              <el-button
                v-if="authStore.hasPerm('purchase:return')"
                link
                type="primary"
                size="small"
                @click="openShip(row)"
              >
                出库发货
              </el-button>
              <el-button
                v-if="authStore.hasPerm('purchase:return')"
                link
                type="info"
                size="small"
                :loading="rowLock.isBusy(row.id)"
                @click="doCancel(row.id)"
              >
                取消
              </el-button>
            </template>
            <el-button
              v-if="row.status === 'SHIPPED' && authStore.hasPerm('purchase:return')"
              link
              type="success"
              size="small"
              :loading="rowLock.isBusy(row.id)"
              @click="doReceive(row.id)"
            >
              供应商签收
            </el-button>
            <el-button
              v-if="row.status === 'RECEIVED' && authStore.hasPerm('purchase:return_approve')"
              link
              type="primary"
              size="small"
              :loading="rowLock.isBusy(row.id)"
              @click="doClose(row.id)"
            >
              结案
            </el-button>
          </template>
        </el-table-column>
      </ConfigurableTable>

      <div class="pager">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.page_size"
          :page-sizes="[20, 50, 100]"
          :total="total"
          layout="total, sizes, prev, pager, next"
          @current-change="load"
          @size-change="search"
        />
      </div>
    </div>

    <!-- 新建退供单 -->
    <el-dialog v-model="createVisible" title="新建采购退货单" width="860px" append-to-body>
      <el-form :model="form" label-width="96px">
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="供应商" required>
              <el-select v-model="form.supplier_id" filterable style="width: 100%" @change="onSupplierOrWarehouseChange">
                <el-option
                  v-for="s in appStore.activeSuppliers"
                  :key="s.id"
                  :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                  :value="s.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="出库仓库" required>
              <el-select v-model="form.warehouse_id" style="width: 100%" @change="onSupplierOrWarehouseChange">
                <el-option v-for="w in appStore.activeWarehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="关联采购单">
              <el-select
                v-model="form.purchase_order_id"
                clearable
                filterable
                style="width: 100%"
                placeholder="选填（选批次后自动带出）"
                @change="onPurchaseOrderChange"
              >
                <el-option v-for="p in purchaseOptions" :key="p.id" :label="p.purchase_no" :value="p.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="退货原因">
          <el-input v-model="form.return_reason" maxlength="500" placeholder="如：质量不合格 / 规格不符 / 临期退回" />
        </el-form-item>

        <div class="lines-head">
          <span>退货批次明细（按批次库存基准单位出库，锁定量优先消耗）</span>
          <el-button size="small" type="primary" plain @click="addLine">添加批次</el-button>
        </div>
        <el-table :data="form.items" border size="small">
          <el-table-column label="库存批次" min-width="290">
            <template #default="{ row }">
              <el-select
                v-model="row.batch_id"
                filterable
                placeholder="先选供应商与仓库，再选批次"
                style="width: 100%"
                @change="(bid: number) => onBatchChange(row, bid)"
              >
                <el-option
                  v-for="b in filteredBatchOptions"
                  :key="b.id"
                  :label="`${b.batch_no} · ${b.goods_name || appStore.skuLabel(b.sku_id)} · 可退${availableOf(b)}${unitOfSku(b.sku_id)} · 成本${formatMoney(b.purchase_price)}`"
                  :value="b.id"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="退货数量" width="165">
            <template #default="{ row }">
              <div style="display: flex; align-items: center; gap: 4px">
                <el-input-number v-model="row.quantity" :min="0.0001" :precision="4" :controls="false" size="small" style="width: 112px" />
                <span class="sub">{{ unitOfSku(row.sku_id) }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="批次成本" width="110" align="right">
            <template #default="{ row }">{{ row.unit_cost != null ? formatMoney(row.unit_cost) : "-" }}</template>
          </el-table-column>
          <el-table-column label="原因" min-width="145">
            <template #default="{ row }">
              <el-input v-model="row.reason" maxlength="255" size="small" placeholder="选填" />
            </template>
          </el-table-column>
          <el-table-column label="操作" width="64" align="center">
            <template #default="{ $index }">
              <el-button link type="danger" size="small" @click="form.items.splice($index, 1)">移除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <el-form-item label="备注" class="remark-item">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCreate">提交审批</el-button>
      </template>
    </el-dialog>

    <!-- 发货物流 -->
    <el-dialog v-model="shipVisible" title="退供出库发货" width="480px" append-to-body>
      <el-form label-width="92px">
        <el-form-item label="物流公司">
          <el-select v-model="shipForm.logistics_company" clearable filterable allow-create placeholder="选填" style="width: 100%">
            <el-option v-for="c in LOGISTICS_COMPANY_OPTIONS" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="物流单号">
          <el-input v-model="shipForm.tracking_no" maxlength="64" placeholder="选填" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="shipForm.remark" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="shipVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitShip">确认出库</el-button>
      </template>
    </el-dialog>

    <!-- 详情 -->
    <el-dialog v-model="detailVisible" :title="`退供单详情 - ${detail?.return_no || ''}`" width="840px" append-to-body>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="供应商">{{ appStore.supplierName(detail.supplier_id, detail.supplier_name) }}</el-descriptions-item>
            <el-descriptions-item label="仓库">{{ appStore.warehouseName(detail.warehouse_id, detail.warehouse_name) }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="PURCHASE_RETURN_STATUS_MAP[detail.status]?.type || 'info'" size="small">
                {{ PURCHASE_RETURN_STATUS_MAP[detail.status]?.label || detail.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="关联采购单">{{ detail.purchase_no || "-" }}</el-descriptions-item>
            <el-descriptions-item label="物流">{{ detail.logistics_company }} {{ detail.tracking_no || "-" }}</el-descriptions-item>
            <el-descriptions-item label="成本合计">{{ formatMoney(detail.total_cost_amount) }}</el-descriptions-item>
            <el-descriptions-item label="退货原因" :span="3">{{ detail.return_reason || "-" }}</el-descriptions-item>
            <el-descriptions-item v-if="detail.status_remark" label="审批/状态备注" :span="3">{{ detail.status_remark }}</el-descriptions-item>
            <el-descriptions-item v-if="detail.receive_remark" label="签收备注" :span="3">{{ detail.receive_remark }}</el-descriptions-item>
          </el-descriptions>
          <el-table :data="detail.items || []" border size="small" class="detail-table">
            <el-table-column label="商品" min-width="200">
              <template #default="{ row }">
                {{ row.product_name || appStore.skuLabel(row.sku_id) }}
                <span v-if="row.batch_no" class="sub"> · {{ row.batch_no }}</span>
              </template>
            </el-table-column>
            <el-table-column label="数量" width="115" align="right">
              <template #default="{ row }">
                {{ formatQtyNumber(row.quantity) }} {{ row.unit || unitOfSku(row.sku_id) }}
              </template>
            </el-table-column>
            <el-table-column label="成本" width="120" align="right">
              <template #default="{ row }">{{ formatMoney(row.cost_amount) }}</template>
            </el-table-column>
            <el-table-column prop="reason" label="原因" min-width="140" show-overflow-tooltip />
          </el-table>
          <template v-if="detail.claims?.length">
            <h4 style="margin: 14px 0 6px; font-size: 13.5px">关联供应商索赔（{{ detail.claims.length }} 笔）</h4>
            <el-table :data="detail.claims" border size="small">
              <el-table-column prop="claim_no" label="索赔单号" min-width="150" class-name="mono" />
              <el-table-column label="索赔金额" width="110" align="right">
                <template #default="{ row }">{{ formatMoney(row.amount) }}</template>
              </el-table-column>
              <el-table-column label="已核销" width="110" align="right">
                <template #default="{ row }">{{ formatMoney(row.settled_amount) }}</template>
              </el-table-column>
              <el-table-column label="状态" width="100" align="center">
                <template #default="{ row }">
                  <el-tag :type="SUPPLIER_CLAIM_STATUS_MAP[row.status]?.type || 'info'" size="small">
                    {{ SUPPLIER_CLAIM_STATUS_MAP[row.status]?.label || row.status }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="reason" label="原因" min-width="150" show-overflow-tooltip />
            </el-table>
          </template>
        </template>
      </div>
    </el-dialog>
  </component>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { inventoryApi } from "@/api/inventory";
import { purchaseApi, purchaseReturnApi } from "@/api/purchase";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { PURCHASE_ORDER_VIEW_PERMS } from "@/constants/permissions";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { InventoryBatch, PurchaseOrder, PurchaseReturnOrder } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  formatDateTime,
  formatMoney,
  LOGISTICS_COMPANY_OPTIONS,
  PURCHASE_RETURN_STATUS_MAP,
  SUPPLIER_CLAIM_STATUS_MAP,
} from "@/utils/format";
import { formatQtyNumber } from "@/utils/unit";

interface ReturnLine {
  sku_id: number | undefined;
  batch_id: number | undefined;
  purchase_item_id: number | null;
  quantity: number;
  unit_cost: number | null;
  reason: string;
}

const props = withDefaults(
  defineProps<{
    modelValue?: boolean;
    standalone?: boolean;
  }>(),
  {
    modelValue: true,
    standalone: false,
  },
);
const emit = defineEmits<{ (e: "update:modelValue", v: boolean): void }>();

const appStore = useAppStore();
const authStore = useAuthStore();
const listLoader = useLatestAsync();
const optionsLoader = useLatestAsync();
const detailLoader = useLatestAsync();
const rowLock = useActionLock();

const loading = ref(false);
const submitting = ref(false);
const rows = ref<PurchaseReturnOrder[]>([]);
const total = ref(0);
const query = reactive({
  page: 1,
  page_size: 20,
  supplier_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  status: "",
  keyword: "",
});

const createVisible = ref(false);
const shipVisible = ref(false);
const detailVisible = ref(false);
const detailLoading = ref(false);
const purchaseOptions = ref<PurchaseOrder[]>([]);
const batchOptions = ref<InventoryBatch[]>([]);
const detail = ref<PurchaseReturnOrder | null>(null);
const shippingId = ref<number | null>(null);

const form = reactive({
  supplier_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  purchase_order_id: undefined as number | undefined,
  return_reason: "",
  remark: "",
  items: [] as ReturnLine[],
});

const shipForm = reactive({ logistics_company: "", tracking_no: "", remark: "" });

function unitOfSku(skuId?: number): string {
  if (!skuId) return "";
  return appStore.skuMap.get(skuId)?.base_unit || "";
}

function availableOf(b: InventoryBatch): string {
  const avail = Number(b.available_qty || 0) + Number(b.locked_qty || 0);
  return formatQtyNumber(avail);
}

async function initList() {
  if (!appStore.suppliers.length || !appStore.warehouses.length) {
    await appStore.loadBaseOptions();
  }
  search();
}

watch(
  () => props.modelValue,
  (open) => {
    if (!props.standalone && open) initList();
  },
);

onMounted(() => {
  if (props.standalone) initList();
});

async function load() {
  loading.value = true;
  const { seq, signal } = listLoader.next();
  try {
    const res = await purchaseReturnApi.list(
      {
        page: query.page,
        page_size: query.page_size,
        supplier_id: query.supplier_id,
        warehouse_id: query.warehouse_id,
        status: query.status || undefined,
        keyword: query.keyword.trim() || undefined,
      },
      { signal },
    );
    if (!listLoader.isLatest(seq)) return;
    rows.value = res.items;
    total.value = res.pagination.total;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (listLoader.isLatest(seq)) loading.value = false;
  }
}

function search() {
  query.page = 1;
  load();
}

function openCreate() {
  form.supplier_id = undefined;
  form.warehouse_id = undefined;
  form.purchase_order_id = undefined;
  form.return_reason = "";
  form.remark = "";
  form.items = [];
  purchaseOptions.value = [];
  batchOptions.value = [];
  createVisible.value = true;
}

const filteredBatchOptions = computed(() => {
  const positive = batchOptions.value.filter(
    (b) => Number(b.available_qty || 0) + Number(b.locked_qty || 0) > 0,
  );
  if (form.purchase_order_id) {
    return positive.filter(
      (b) => b.purchase_order_id == null || b.purchase_order_id === form.purchase_order_id,
    );
  }
  return positive;
});

function onPurchaseOrderChange() {
  if (!form.purchase_order_id) return;
  const allowedIds = new Set(filteredBatchOptions.value.map((b) => b.id));
  form.items = form.items.filter((it) => !it.batch_id || allowedIds.has(it.batch_id));
}

async function onSupplierOrWarehouseChange() {
  optionsLoader.cancel();
  form.items = [];
  form.purchase_order_id = undefined;
  purchaseOptions.value = [];
  batchOptions.value = [];

  const { seq, signal } = optionsLoader.next();
  const canListPos = authStore.hasAnyPerm(PURCHASE_ORDER_VIEW_PERMS);
  const [poRes, batches] = await Promise.all([
    form.supplier_id && canListPos
      ? purchaseApi.list({ supplier_id: form.supplier_id, page: 1, page_size: 100 }, { silent: true, signal }).catch(() => null)
      : Promise.resolve(null),
    form.warehouse_id
      ? inventoryApi
          .listBatches(
            { warehouse_id: form.warehouse_id, supplier_id: form.supplier_id, in_stock_only: 1 },
            { silent: true, signal },
          )
          .catch(() => [] as InventoryBatch[])
      : Promise.resolve([] as InventoryBatch[]),
  ]);
  if (!optionsLoader.isLatest(seq)) return;
  if (poRes) purchaseOptions.value = poRes.items.filter((p) => p.status !== 4);
  batchOptions.value = batches.filter(
    (b) => Number(b.available_qty || 0) + Number(b.locked_qty || 0) > 0,
  );
}

function addLine() {
  form.items.push({
    sku_id: undefined,
    batch_id: undefined,
    purchase_item_id: null,
    quantity: 1,
    unit_cost: null,
    reason: "",
  });
}

function onBatchChange(row: ReturnLine, batchId: number) {
  const b = batchOptions.value.find((x) => x.id === batchId);
  if (!b) return;
  row.sku_id = b.sku_id;
  row.purchase_item_id = b.purchase_item_id ?? null;
  row.unit_cost = Number(b.purchase_price || 0);
  // Auto-sync PO when first PO-bound batch is chosen
  if (!form.purchase_order_id && b.purchase_order_id) {
    form.purchase_order_id = b.purchase_order_id;
  }
}

async function submitCreate() {
  if (!form.supplier_id || !form.warehouse_id) {
    ElMessage.warning("请选择供应商和出库仓库");
    return;
  }
  const items = form.items.filter((i) => i.batch_id && i.sku_id && Number(i.quantity) > 0);
  if (!items.length) {
    ElMessage.warning("请至少添加一个批次且数量大于 0");
    return;
  }
  // Aggregate duplicate batch_id quantities against stock before submitting
  const totalByBatch = new Map<number, number>();
  for (const it of items) {
    const bid = it.batch_id as number;
    totalByBatch.set(bid, Number(((totalByBatch.get(bid) || 0) + Number(it.quantity)).toFixed(4)));
  }
  for (const [bid, totalQty] of totalByBatch.entries()) {
    const b = batchOptions.value.find((x) => x.id === bid);
    const maxAvail = b ? Number(b.available_qty || 0) + Number(b.locked_qty || 0) : 0;
    if (b && totalQty > maxAvail + 1e-6) {
      ElMessage.error(
        `批次 ${b.batch_no} 合计退货量 ${formatQtyNumber(totalQty)} 超过可用+锁定库存 ${formatQtyNumber(maxAvail)}`,
      );
      return;
    }
  }
  submitting.value = true;
  try {
    await purchaseReturnApi.create({
      supplier_id: form.supplier_id,
      warehouse_id: form.warehouse_id,
      purchase_order_id: form.purchase_order_id ?? null,
      return_reason: form.return_reason.trim(),
      remark: form.remark.trim(),
      items: items.map((i) => ({
        sku_id: i.sku_id,
        batch_id: i.batch_id as number,
        quantity: i.quantity,
        unit: "",
        purchase_item_id: i.purchase_item_id,
        reason: i.reason.trim(),
      })),
    });
    ElMessage.success("退供单已提交审批");
    createVisible.value = false;
    search();
  } catch {
    // Handled by interceptor
  } finally {
    submitting.value = false;
  }
}

async function openDetail(id: number) {
  detailVisible.value = true;
  detailLoading.value = true;
  detail.value = null;
  const { seq, signal } = detailLoader.next();
  try {
    const res = await purchaseReturnApi.get(id, { signal });
    if (!detailLoader.isLatest(seq)) return;
    detail.value = res;
  } catch {
    if (detailLoader.isLatest(seq)) detailVisible.value = false;
  } finally {
    if (detailLoader.isLatest(seq)) detailLoading.value = false;
  }
}

async function runMutation(id: number, fn: () => Promise<unknown>, okMsg: string) {
  await rowLock.runLocked(id, async () => {
    try {
      await fn();
      ElMessage.success(okMsg);
      await load();
      if (detailVisible.value && detail.value?.id === id) {
        detail.value = await purchaseReturnApi.get(id);
      }
    } catch {
      // Handled by interceptor
    }
  });
}

async function doApprove(id: number) {
  if (!(await confirmAction("确认审批通过该退供单？通过后仓库可出库发货。", "退供审批"))) return;
  await runMutation(id, () => purchaseReturnApi.approve(id), "已审批通过");
}

function doReject(id: number) {
  ElMessageBox.prompt("请填写驳回原因", "驳回退供单", {
    confirmButtonText: "确认驳回",
    cancelButtonText: "取消",
    inputValidator: (v) => (v && v.trim() ? true : "驳回原因必填"),
  })
    .then(({ value }) => runMutation(id, () => purchaseReturnApi.reject(id, value.trim()), "已驳回"))
    .catch(() => {});
}

async function doCancel(id: number) {
  if (!(await confirmAction("确认取消该退供单？", "取消退供单"))) return;
  await runMutation(id, () => purchaseReturnApi.cancel(id), "已取消");
}

function openShip(row: PurchaseReturnOrder) {
  shippingId.value = row.id;
  shipForm.logistics_company = row.logistics_company || "";
  shipForm.tracking_no = row.tracking_no || "";
  shipForm.remark = "";
  shipVisible.value = true;
}

async function submitShip() {
  if (shippingId.value == null) return;
  submitting.value = true;
  try {
    await purchaseReturnApi.ship(shippingId.value, {
      logistics_company: shipForm.logistics_company.trim(),
      tracking_no: shipForm.tracking_no.trim(),
      remark: shipForm.remark.trim(),
    });
    ElMessage.success("已出库，库存已扣减");
    shipVisible.value = false;
    load();
  } catch {
    // Handled by interceptor
  } finally {
    submitting.value = false;
  }
}

function doReceive(id: number) {
  ElMessageBox.prompt("供应商签收备注（选填）", "供应商签收", {
    confirmButtonText: "确认签收",
    cancelButtonText: "取消",
    inputValue: "",
  })
    .then(({ value }) => runMutation(id, () => purchaseReturnApi.receive(id, value || ""), "已记录供应商签收"))
    .catch(() => {});
}

async function doClose(id: number) {
  if (!(await confirmAction("确认结案？结案后可发起供应商索赔。", "退供结案"))) return;
  await runMutation(id, () => purchaseReturnApi.close(id), "已结案");
}
</script>

<style scoped>
.pr-wrap {
  padding: 0 4px;
}
.sub {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.pager {
  margin-top: 12px;
  display: flex;
  justify-content: flex-end;
}
.lines-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin: 6px 0 8px;
  font-weight: 600;
}
.remark-item {
  margin-top: 14px;
  margin-bottom: 0;
}
.detail-table {
  margin-top: 14px;
}
</style>
