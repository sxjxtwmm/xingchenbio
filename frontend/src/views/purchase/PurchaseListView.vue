<template>
  <div class="purchase-page">
    <!-- Fallback landing for users who only hold Purchase Return / Supplier Claim perms -->
    <div v-if="!canViewPurchases" class="page-card">
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
        title="当前账号未开通采购订单列表权限，可直接前往以下已授权的子业务模块："
      />
      <div style="display: flex; gap: 12px; flex-wrap: wrap">
        <el-button v-if="canViewReturns" type="primary" @click="router.push('/purchase-returns')">
          前往采购退供应商
        </el-button>
        <el-button v-if="canViewClaims" type="primary" plain @click="router.push('/supplier-claims')">
          前往供应商索赔与核销
        </el-button>
      </div>
    </div>

    <template v-else>
      <!-- Global Server-Aggregated KPI Strip -->
      <div class="po-kpi-strip">
        <div class="po-kpi-tile is-clickable" @click="quickStatusFilter(1)">
          <span class="po-kpi-label">待入库采购单（全局）</span>
          <strong class="po-kpi-value is-primary tabular">{{ summary.pending_count }}</strong>
        </div>
        <div class="po-kpi-tile is-clickable" @click="quickStatusFilter(2)">
          <span class="po-kpi-label">部分入库中（全局）</span>
          <strong class="po-kpi-value is-warning tabular">{{ summary.partial_count }}</strong>
        </div>
        <div
          class="po-kpi-tile is-clickable"
          :class="{ 'is-danger-tile': summary.overdue_count > 0 }"
          @click="quickOverdueFilter"
        >
          <span class="po-kpi-label">超期未到货（全局）</span>
          <strong class="po-kpi-value is-danger tabular">{{ summary.overdue_count }}</strong>
        </div>
        <div class="po-kpi-tile">
          <span class="po-kpi-label">筛选范围采购总额（含运费）</span>
          <strong class="po-kpi-value tabular">{{ formatMoney(summary.total_amount) }}</strong>
        </div>
      </div>

      <div class="page-card">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="keyword"
              placeholder="搜采购单号 / 采购人 / 供应商 / 原料名 / SKU / CAS"
              clearable
              prefix-icon="Search"
              style="width: 280px"
              @input="debouncedSearch.trigger()"
              @keyup.enter="handleSearch"
              @clear="handleSearch"
            />
            <el-select v-model="supplierFilter" placeholder="供应商" clearable filterable style="width: 165px" @change="handleSearch">
              <el-option
                v-for="s in appStore.suppliers"
                :key="s.id"
                :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                :value="s.id"
              />
            </el-select>
            <el-select v-model="warehouseFilter" placeholder="目标仓库" clearable style="width: 130px" @change="handleSearch">
              <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
            </el-select>
            <el-select v-model="statusFilter" placeholder="入库状态" clearable style="width: 115px" @change="handleSearch">
              <el-option v-for="(cfg, k) in PURCHASE_STATUS_MAP" :key="k" :label="cfg.label" :value="Number(k)" />
            </el-select>
            <el-date-picker
              v-model="dateRange"
              type="daterange"
              value-format="YYYY-MM-DD"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              style="width: 225px"
              @change="handleSearch"
            />
            <el-checkbox v-model="overdueOnly" @change="handleSearch">仅看超期</el-checkbox>
            <el-button @click="handleSearch">查询</el-button>
            <el-button v-if="activeFilterCount > 0" link type="info" @click="resetFilters">
              重置 ({{ activeFilterCount }})
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'purchase:write'" type="primary" icon="Plus" @click="createDialog = true">
              新建采购单
            </el-button>
            <el-button v-if="canViewReturns" @click="purchaseReturnVisible = true">采购退货</el-button>
            <el-button v-if="canViewClaims" @click="supplierClaimVisible = true">供应商索赔</el-button>
          </div>
        </div>

        <ConfigurableTable
          table-key="purchase.list"
          :data="list"
          v-loading="loading"
          stripe
          size="small"
          :action-default-width="250"
        >
          <template #empty>
            <div class="po-empty">
              <p class="po-empty-title">
                {{ activeFilterCount > 0 ? "未找到符合条件的采购单" : "暂无采购记录" }}
              </p>
              <el-button v-if="activeFilterCount > 0" size="small" @click="resetFilters">清空筛选条件</el-button>
            </div>
          </template>

          <el-table-column prop="purchase_no" label="采购单号" min-width="155" class-name="mono" />
          <el-table-column label="供应商" min-width="175" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.supplierName(row.supplier_id, row.supplier_name) }}</template>
          </el-table-column>
          <el-table-column label="目标仓库" min-width="115" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
          </el-table-column>
          <el-table-column label="采购人" width="95" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.purchaser_name || appStore.employeeName(row.employee_id, undefined, "-") }}
            </template>
          </el-table-column>
          <el-table-column label="货款 / 运费" width="135" align="right" class-name="tabular">
            <template #default="{ row }">
              <div class="money-stack">
                <strong>{{ formatMoney(row.total_amount) }}</strong>
                <span v-if="Number(row.shipping_fee || 0) > 0" class="money-sub">
                  +运费 {{ formatMoney(row.shipping_fee) }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="状态 / 进度" width="135" align="center">
            <template #default="{ row }">
              <div class="status-stack">
                <el-tag :type="PURCHASE_STATUS_MAP[row.status]?.type || 'info'" size="small">
                  {{ PURCHASE_STATUS_MAP[row.status]?.label || row.status }}
                </el-tag>
                <span v-if="(row.item_count || 0) > 0" class="progress-sub tabular">
                  {{ row.received_item_count || 0 }}/{{ row.item_count }} 项
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="采购时间" width="155" class-name="tabular">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="预计到货日" width="145">
            <template #default="{ row }">
              <div v-if="row.expect_arrive_date" class="arrive-cell">
                <span class="mono" :class="{ 'is-overdue-text': row.is_overdue }">
                  {{ row.expect_arrive_date }}
                </span>
                <el-tag v-if="row.is_overdue" type="danger" size="small" effect="dark" style="margin-left: 4px">
                  超期{{ row.overdue_days }}天
                </el-tag>
              </div>
              <span v-else class="text-muted-sm">-</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="250" fixed="right" align="center">
            <template #default="{ row }">
              <div class="row-actions-inline">
                <el-button
                  v-if="(row.status === 1 || row.status === 2) && authStore.hasPerm('purchase:receive')"
                  link
                  type="primary"
                  size="small"
                  @click="openReceive(row.id, 'all')"
                >
                  全部入库
                </el-button>
                <el-button
                  v-if="(row.status === 1 || row.status === 2) && authStore.hasPerm('purchase:receive')"
                  link
                  type="info"
                  size="small"
                  @click="openReceive(row.id, 'partial')"
                >
                  分批入库
                </el-button>
                <el-button link type="info" size="small" @click="openDetail(row.id)">详情</el-button>
                <el-button
                  v-if="row.status === 2 && authStore.hasPerm('purchase:write')"
                  link
                  type="info"
                  size="small"
                  @click="openEditDialog(row)"
                >
                  编辑
                </el-button>
                <el-button
                  v-if="row.status === 4 && authStore.hasPerm('purchase:write')"
                  link
                  type="danger"
                  size="small"
                  :loading="rowLock.isBusy(row.id)"
                  @click="deletePo(row)"
                >
                  删除
                </el-button>
                <el-dropdown
                  v-if="row.status === 1 && authStore.hasPerm('purchase:write')"
                  trigger="click"
                  @command="(cmd: string) => handleRowCommand(cmd, row)"
                >
                  <el-button link type="info" size="small" class="row-more-btn" :loading="rowLock.isBusy(row.id)">
                    更多<el-icon class="el-icon--right"><ArrowDown /></el-icon>
                  </el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="edit">编辑采购单</el-dropdown-item>
                      <el-dropdown-item command="cancel" divided>
                        <span class="dropdown-item-warning">取消采购单</span>
                      </el-dropdown-item>
                      <el-dropdown-item command="delete">
                        <span class="dropdown-item-danger">删除采购单</span>
                      </el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
            </template>
          </el-table-column>
        </ConfigurableTable>

        <div class="page-pagination">
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="pageSize"
            :page-sizes="[20, 50, 100]"
            :total="total"
            layout="total, sizes, prev, pager, next"
            @current-change="loadList"
            @size-change="handleSearch"
          />
        </div>
      </div>

      <!-- Edit PO Dialog -->
      <el-dialog v-model="editDialog" :title="`编辑采购单 - ${editingPo?.purchase_no || ''}`" width="480px">
        <el-alert
          v-if="editingPo?.status === 2"
          type="warning"
          :closable="false"
          show-icon
          style="margin-bottom: 14px"
          title="该采购单已部分入库，收货仓库和采购运费已锁定，仅支持修改预计到货日与备注。"
        />
        <el-form :model="editForm" label-width="95px">
          <el-form-item label="目标仓库" required>
            <el-select v-model="editForm.warehouse_id" :disabled="editingPo?.status === 2" style="width: 100%">
              <el-option v-for="w in appStore.activeWarehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="采购运费 (¥)">
            <el-input-number
              v-model="editForm.shipping_fee"
              :disabled="editingPo?.status === 2"
              :min="0"
              :precision="2"
              controls-position="right"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="预计到货日">
            <el-date-picker v-model="editForm.expect_arrive_date" type="date" value-format="YYYY-MM-DD" clearable style="width: 100%" />
          </el-form-item>
          <el-form-item label="采购备注">
            <el-input v-model="editForm.remark" type="textarea" :rows="2" maxlength="500" placeholder="选填" />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="editDialog = false">取消</el-button>
          <el-button type="primary" :loading="savingEdit" @click="submitEdit">保存修改</el-button>
        </template>
      </el-dialog>

      <PurchaseOrderCreateDialog
        v-model="createDialog"
        :initial-contract-id="prefillContractId"
        @update:model-value="onCreateDialogToggle"
        @success="loadList"
      />
      <PurchaseReceiveDialog
        v-model="receiveDialog"
        :purchase-id="receivePoId"
        :mode="receiveMode"
        @success="loadList"
      />
      <PurchaseDetailDrawer v-model="detailDrawer" :po="activePo" :loading="detailLoading" />
      <PurchaseReturnDrawer v-model="purchaseReturnVisible" />
      <SupplierClaimDrawer v-model="supplierClaimVisible" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { purchaseApi } from "@/api/purchase";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import {
  PURCHASE_ORDER_VIEW_PERMS,
  PURCHASE_RETURN_VIEW_PERMS,
  SUPPLIER_CLAIM_VIEW_PERMS,
} from "@/constants/permissions";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { PurchaseOrder, PurchaseSummary } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import { formatDateTime, formatMoney, PURCHASE_STATUS_MAP } from "@/utils/format";
import PurchaseDetailDrawer from "./PurchaseDetailDrawer.vue";
import PurchaseOrderCreateDialog from "./PurchaseOrderCreateDialog.vue";
import PurchaseReceiveDialog from "./PurchaseReceiveDialog.vue";
import PurchaseReturnDrawer from "./PurchaseReturnDrawer.vue";
import SupplierClaimDrawer from "./SupplierClaimDrawer.vue";

const route = useRoute();
const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();
const listLoader = useLatestAsync();
const detailLoader = useLatestAsync();
const rowLock = useActionLock();

const canViewPurchases = computed(() => authStore.hasAnyPerm(PURCHASE_ORDER_VIEW_PERMS));
const canViewReturns = computed(() => authStore.hasAnyPerm(PURCHASE_RETURN_VIEW_PERMS));
const canViewClaims = computed(() => authStore.hasAnyPerm(SUPPLIER_CLAIM_VIEW_PERMS));

const loading = ref(false);
const keyword = ref("");
const supplierFilter = ref<number | undefined>(undefined);
const warehouseFilter = ref<number | undefined>(undefined);
const statusFilter = ref<number | undefined>(undefined);
const dateRange = ref<[string, string] | null>(null);
const overdueOnly = ref(false);
const page = ref(1);
const pageSize = ref(20);
const total = ref(0);
const list = ref<PurchaseOrder[]>([]);
const summary = reactive<PurchaseSummary>({
  pending_count: 0,
  partial_count: 0,
  overdue_count: 0,
  total_amount: "0.00",
});

const createDialog = ref(false);
const prefillContractId = ref<number | null>(null);
const receiveDialog = ref(false);
const receivePoId = ref<number | null>(null);
const receiveMode = ref<"partial" | "all">("partial");
const detailDrawer = ref(false);
const detailLoading = ref(false);
const activePo = ref<PurchaseOrder | null>(null);
const purchaseReturnVisible = ref(false);
const supplierClaimVisible = ref(false);

const editDialog = ref(false);
const savingEdit = ref(false);
const editingPo = ref<PurchaseOrder | null>(null);
const editForm = reactive({
  warehouse_id: undefined as number | undefined,
  shipping_fee: 0,
  expect_arrive_date: undefined as string | undefined,
  remark: "",
});

const activeFilterCount = computed(() => {
  let n = 0;
  if (keyword.value.trim()) n += 1;
  if (supplierFilter.value !== undefined) n += 1;
  if (warehouseFilter.value !== undefined) n += 1;
  if (statusFilter.value !== undefined) n += 1;
  if (dateRange.value && dateRange.value.length === 2) n += 1;
  if (overdueOnly.value) n += 1;
  return n;
});

async function loadList() {
  if (!canViewPurchases.value) return;
  loading.value = true;
  const { seq, signal } = listLoader.next();
  try {
    const res = await purchaseApi.list(
      {
        page: page.value,
        page_size: pageSize.value,
        keyword: keyword.value.trim() || undefined,
        supplier_id: supplierFilter.value,
        warehouse_id: warehouseFilter.value,
        status: statusFilter.value,
        start_date: dateRange.value?.[0] || undefined,
        end_date: dateRange.value?.[1] || undefined,
        overdue_only: overdueOnly.value || undefined,
      },
      { signal },
    );
    if (!listLoader.isLatest(seq)) return;
    list.value = res.items;
    total.value = res.pagination.total;
    if (res.summary) {
      Object.assign(summary, res.summary);
    }
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (listLoader.isLatest(seq)) loading.value = false;
  }
}

function handleSearch() {
  page.value = 1;
  loadList();
}

const debouncedSearch = useDebouncedFn(handleSearch, 300);

function quickStatusFilter(status: number) {
  overdueOnly.value = false;
  statusFilter.value = statusFilter.value === status ? undefined : status;
  handleSearch();
}

function quickOverdueFilter() {
  statusFilter.value = undefined;
  overdueOnly.value = !overdueOnly.value;
  handleSearch();
}

function resetFilters() {
  keyword.value = "";
  supplierFilter.value = undefined;
  warehouseFilter.value = undefined;
  statusFilter.value = undefined;
  dateRange.value = null;
  overdueOnly.value = false;
  handleSearch();
}

function openReceive(id: number, mode: "partial" | "all") {
  receivePoId.value = id;
  receiveMode.value = mode;
  receiveDialog.value = true;
}

async function openDetail(id: number) {
  detailDrawer.value = true;
  detailLoading.value = true;
  activePo.value = null;
  const { seq, signal } = detailLoader.next();
  try {
    const res = await purchaseApi.get(id, { signal });
    if (!detailLoader.isLatest(seq)) return;
    activePo.value = res;
  } catch {
    if (detailLoader.isLatest(seq)) detailDrawer.value = false;
  } finally {
    if (detailLoader.isLatest(seq)) detailLoading.value = false;
  }
}

function openEditDialog(row: PurchaseOrder) {
  editingPo.value = row;
  editForm.warehouse_id = row.warehouse_id;
  editForm.shipping_fee = Number(row.shipping_fee || 0);
  editForm.expect_arrive_date = row.expect_arrive_date || undefined;
  editForm.remark = row.remark || "";
  editDialog.value = true;
}

async function submitEdit() {
  if (!editingPo.value) return;
  savingEdit.value = true;
  try {
    await purchaseApi.update(editingPo.value.id, {
      expect_arrive_date: editForm.expect_arrive_date || null,
      remark: editForm.remark.trim(),
      ...(editingPo.value.status === 1
        ? { warehouse_id: editForm.warehouse_id, shipping_fee: editForm.shipping_fee || 0 }
        : {}),
    });
    editDialog.value = false;
    ElMessage.success("采购单已更新");
    await loadList();
  } catch {
    // Handled by interceptor
  } finally {
    savingEdit.value = false;
  }
}

async function cancelPo(id: number) {
  await rowLock.runLocked(id, async () => {
    if (!(await confirmAction("确认取消该采购单？", "取消采购单"))) return;
    try {
      await purchaseApi.cancel(id);
      ElMessage.success("采购单已取消");
      await loadList();
    } catch {
      // Handled by interceptor
    }
  });
}

async function deletePo(row: PurchaseOrder) {
  await rowLock.runLocked(row.id, async () => {
    if (!(await confirmAction(`确认删除采购单【${row.purchase_no}】？删除后将无法恢复。`, "删除采购单"))) {
      return;
    }
    try {
      await purchaseApi.delete(row.id);
      ElMessage.success("采购单已删除");
      await loadList();
    } catch {
      // Handled by interceptor
    }
  });
}

function handleRowCommand(cmd: string, row: PurchaseOrder) {
  if (cmd === "edit") openEditDialog(row);
  else if (cmd === "cancel") cancelPo(row.id);
  else if (cmd === "delete") deletePo(row);
}

function onCreateDialogToggle(val: boolean) {
  createDialog.value = val;
  if (!val) prefillContractId.value = null;
}

function handleRouteQuery() {
  const action = typeof route.query.action === "string" ? route.query.action : "";
  const rawContractId =
    typeof route.query.contract_id === "string" ? Number(route.query.contract_id) : NaN;
  const rawPurchaseId =
    typeof route.query.purchase_id === "string" ? Number(route.query.purchase_id) : NaN;

  if (action === "create" && authStore.hasPerm("purchase:write")) {
    prefillContractId.value =
      Number.isFinite(rawContractId) && rawContractId > 0 ? rawContractId : null;
    createDialog.value = true;
    router.replace({ path: route.path });
  } else if (Number.isFinite(rawPurchaseId) && rawPurchaseId > 0 && canViewPurchases.value) {
    openDetail(rawPurchaseId);
    router.replace({ path: route.path });
  }
}

watch(
  () => [route.query.action, route.query.contract_id, route.query.purchase_id],
  () => handleRouteQuery(),
);

onMounted(() => {
  if (canViewPurchases.value) loadList();
  handleRouteQuery();
});
</script>

<style scoped>
.purchase-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.po-kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
@media (max-width: 900px) {
  .po-kpi-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.po-kpi-tile {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 13px 16px;
  border-radius: 12px;
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  transition: border-color 140ms var(--xc-ease);
}
.po-kpi-tile.is-clickable {
  cursor: pointer;
}
.po-kpi-tile.is-clickable:hover {
  border-color: var(--xc-primary);
}
.po-kpi-tile.is-danger-tile {
  border-color: rgba(201, 52, 52, 0.35);
}
.po-kpi-label {
  font-size: 12.5px;
  color: var(--xc-text-muted);
}
.po-kpi-value {
  font-size: 20px;
  font-weight: 600;
  color: var(--xc-text);
}
.po-kpi-value.is-primary {
  color: var(--xc-primary);
}
.po-kpi-value.is-warning {
  color: var(--xc-warning);
}
.po-kpi-value.is-danger {
  color: var(--xc-negative);
}
.money-stack {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  line-height: 1.35;
}
.money-sub {
  font-size: 11px;
  color: var(--xc-text-muted);
}
.status-stack {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.progress-sub {
  font-size: 11.5px;
  color: var(--xc-text-muted);
}
.arrive-cell {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
}
.is-overdue-text {
  color: var(--xc-negative);
  font-weight: 600;
}
.text-muted-sm {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.row-actions-inline {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}
.row-actions-inline :deep(.el-button + .el-button) {
  margin-left: 0;
}
.row-more-btn {
  display: inline-flex;
  align-items: center;
}
.dropdown-item-warning {
  color: var(--el-color-warning);
}
.dropdown-item-danger {
  color: var(--el-color-danger);
}
.po-empty {
  padding: 24px 0;
  text-align: center;
}
.po-empty-title {
  margin: 0 0 8px;
  color: var(--xc-text-muted);
}
</style>
