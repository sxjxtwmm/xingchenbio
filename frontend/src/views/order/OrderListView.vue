<template>
  <div class="order-list-page">
    <section class="page-card filter-card">
      <div class="filter-row">
        <el-input
          v-model="keyword"
          class="filter-control filter-search"
          placeholder="订单号 / 平台单号 / 收货人 / 客户名"
          clearable
          @keyup.enter="handleSearch"
        />
        <el-select
          v-model="entityFilter"
          class="filter-control"
          placeholder="全部公司主体"
          clearable
          filterable
          @change="handleSearch"
        >
          <el-option
            v-for="ent in appStore.entities"
            :key="ent.id"
            :label="`${ent.entity_name}（${ent.taxpayer_type === 'GENERAL' ? '一般' : '小规模'}）`"
            :value="ent.id"
          />
        </el-select>
        <el-select
          v-model="taxpayerFilter"
          class="filter-control filter-control-sm"
          placeholder="纳税人资质"
          clearable
          @change="handleSearch"
        >
          <el-option label="一般纳税人" value="GENERAL" />
          <el-option label="小规模" value="SMALL_SCALE" />
        </el-select>
        <el-select
          v-model="shopFilter"
          class="filter-control"
          placeholder="全部店铺"
          clearable
          filterable
          @change="handleSearch"
        >
          <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
        </el-select>
        <el-select
          v-model="channelFilter"
          class="filter-control filter-control-sm"
          placeholder="线上/线下"
          clearable
          @change="handleSearch"
        >
          <el-option label="线上订单" value="ONLINE" />
          <el-option label="线下订单" value="OFFLINE" />
        </el-select>
        <el-select
          v-model="statusFilter"
          class="filter-control filter-control-sm"
          placeholder="订单状态"
          clearable
          @change="handleSearch"
        >
          <el-option v-for="(cfg, key) in ORDER_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
        </el-select>
        <el-checkbox v-model="includeBrush" class="filter-brush" @change="handleSearch">包含刷单</el-checkbox>
        <div class="filter-query">
          <el-button type="primary" @click="handleSearch">查询</el-button>
          <el-button v-if="hasActiveOrderFilters" link type="info" @click="resetOrderFilters">重置</el-button>
        </div>
      </div>
    </section>

    <section class="page-card table-card">
      <div class="page-toolbar table-toolbar">
        <div class="table-title">订单列表</div>
        <div class="page-toolbar-actions">
          <el-button v-perm="'order:write'" type="primary" icon="Plus" @click="createDialog = true">
            新建销售订单
          </el-button>
        </div>
      </div>

      <ConfigurableTable table-key="order.list" :data="orders" v-loading="loading" stripe size="small" :action-default-width="205">
      <el-table-column prop="order_no" label="订单号" min-width="180" class-name="mono">
        <template #default="{ row }">
          <el-tag :type="row.order_channel === 'ONLINE' ? 'primary' : 'info'" size="small" style="margin-right: 6px">
            {{ row.order_channel === "ONLINE" ? "线上" : "线下" }}
          </el-tag>
          <span>{{ row.order_no }}</span>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="75" align="center">
        <template #default="{ row }">
          <el-tag :type="row.order_type === 'BRUSH' ? 'danger' : 'info'" size="small">
            {{ row.order_type === "BRUSH" ? "刷单" : "正常" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="店铺" min-width="160" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.shopName(row.shop_id, row.shop_name) }}</template>
      </el-table-column>
      <el-table-column label="客户" min-width="135" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
      </el-table-column>
      <el-table-column label="销售" width="100" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.employeeName(row.employee_id, row.employee_name) }}</template>
      </el-table-column>
      <el-table-column label="实付金额" width="115" align="right">
        <template #default="{ row }">{{ formatMoney(row.pay_amount) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="160">
        <template #default="{ row }">
          <div style="display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap">
            <el-tag :type="ORDER_STATUS_MAP[row.order_status]?.type || 'info'" size="small">
              {{ ORDER_STATUS_MAP[row.order_status]?.label || row.order_status }}
              <template v-if="row.order_status === 'PARTIAL_DELIVERED'">
                ({{ row.delivery_count || 1 }}批)
              </template>
            </el-tag>
            <el-tag
              v-if="!['FINISHED', 'CANCELLED'].includes(row.order_status) && row.sign_progress === 'ALL_SIGNED'"
              type="success"
              effect="plain"
              size="small"
            >
              已签收
            </el-tag>
            <el-tag
              v-else-if="!['FINISHED', 'CANCELLED'].includes(row.order_status) && row.sign_progress === 'PARTIAL_SIGNED'"
              type="success"
              effect="plain"
              size="small"
            >
              已签{{ row.signed_delivery_count }}/{{ row.delivery_count }}
            </el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="下单时间" width="160">
        <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="205" fixed="right" align="center">
        <template #default="{ row }">
          <el-button
            v-if="canShipRow(row)"
            link
            type="primary"
            size="small"
            @click="openShip(row)"
          >
            {{ row.ship_progress === "PARTIAL" ? "继续发货" : "发货" }}
          </el-button>
          <el-button link type="info" size="small" @click="openDetail(row.id)">详情</el-button>
          <el-dropdown
            v-if="hasMoreActions(row)"
            trigger="click"
            style="margin-left: 8px; vertical-align: middle"
            @command="(cmd: string) => onRowCommand(cmd, row)"
          >
            <el-button link type="primary" size="small" :loading="rowLock.isBusy(row.id)">
              更多<el-icon class="el-icon--right"><ArrowDown /></el-icon>
            </el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-if="canEditRow(row)" command="edit">编辑收货/备注</el-dropdown-item>
                <el-dropdown-item v-if="canAssignRow(row)" command="assign">改派归属销售</el-dropdown-item>
                <el-dropdown-item v-if="canFinishRow(row)" command="finish">完结订单</el-dropdown-item>
                <el-dropdown-item v-if="canReissueRow(row)" command="reissue">售后 0 元补发</el-dropdown-item>
                <el-dropdown-item v-if="canCancelRow(row)" command="cancel" divided>
                  <span style="color: var(--el-color-danger)">取消订单</span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </template>
      </el-table-column>
    </ConfigurableTable>

      <div class="page-pagination">
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadList"
          @size-change="handleSizeChange"
        />
      </div>
    </section>

    <OrderCreateDialog v-model="createDialog" @success="loadList" />

    <OrderShipDialog
      v-model="shipDialog"
      :order-id="shipOrderId"
      @success="onOrderMutated"
    />

    <OrderDetailDrawer
      v-model="detailDrawer"
      :order="activeOrder"
      :loading="detailLoading"
      @edit="openEditOrder"
      @ship="openShip"
    />

    <OrderEditAssignDialogs
      v-model:edit-visible="editDialog"
      v-model:assign-visible="assignDialog"
      :target-order="dialogTargetOrder"
      @success="onOrderMutated"
    />

    <ReissueDialog v-model="reissueVisible" :order="reissueOrder" @success="loadList" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import { orderApi } from "@/api/order";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { OrderInfo } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import { formatDateTime, formatMoney, ORDER_STATUS_MAP } from "@/utils/format";
import OrderCreateDialog from "./OrderCreateDialog.vue";
import OrderDetailDrawer from "./OrderDetailDrawer.vue";
import OrderEditAssignDialogs from "./OrderEditAssignDialogs.vue";
import OrderShipDialog from "./OrderShipDialog.vue";
import ReissueDialog from "./ReissueDialog.vue";

const appStore = useAppStore();
const authStore = useAuthStore();
const listLoader = useLatestAsync();
const detailLoader = useLatestAsync();
const rowLock = useActionLock();

const loading = ref(false);
const keyword = ref("");
const entityFilter = ref<number | undefined>(undefined);
const taxpayerFilter = ref<string | undefined>(undefined);
const shopFilter = ref<number | undefined>(undefined);
const channelFilter = ref<string | undefined>(undefined);
const statusFilter = ref<string | undefined>(undefined);
const includeBrush = ref(false);
const page = ref(1);
const pageSize = ref(10);
const total = ref(0);
const orders = ref<OrderInfo[]>([]);

const createDialog = ref(false);
const shipDialog = ref(false);
const shipOrderId = ref<number | null>(null);
const detailDrawer = ref(false);
const detailLoading = ref(false);
const activeOrder = ref<OrderInfo | null>(null);
const editDialog = ref(false);
const assignDialog = ref(false);
const dialogTargetOrder = ref<OrderInfo | null>(null);
const reissueVisible = ref(false);
const reissueOrder = ref<OrderInfo | null>(null);

const canShipRow = (row: OrderInfo) =>
  authStore.hasPerm("fulfillment:ship") &&
  ["PAID", "PARTIAL_DELIVERED"].includes(row.order_status) &&
  row.ship_progress !== "FULL";

const canEditRow = (row: OrderInfo) =>
  authStore.hasPerm("order:write") && !["CANCELLED", "FINISHED"].includes(row.order_status);

const canAssignRow = (row: OrderInfo) =>
  authStore.hasPerm("order:assign") && !["CANCELLED", "FINISHED"].includes(row.order_status);

const canFinishRow = (row: OrderInfo) =>
  authStore.hasPerm("order:write") && ["DELIVERED", "PARTIAL_DELIVERED"].includes(row.order_status);

const canReissueRow = (row: OrderInfo) =>
  authStore.hasPerm("order:write") &&
  row.order_status !== "CANCELLED" &&
  Boolean(row.customer_id) &&
  row.order_type !== "BRUSH" &&
  row.is_exclude_stat !== 1;

const canCancelRow = (row: OrderInfo) =>
  authStore.hasPerm("order:write") &&
  row.order_status === "PAID" &&
  row.ship_progress === "UNSHIPPED";

const hasMoreActions = (row: OrderInfo) =>
  canEditRow(row) || canAssignRow(row) || canFinishRow(row) || canReissueRow(row) || canCancelRow(row);

const hasActiveOrderFilters = computed(() =>
  Boolean(
    keyword.value.trim() ||
      entityFilter.value !== undefined ||
      taxpayerFilter.value ||
      shopFilter.value !== undefined ||
      channelFilter.value ||
      statusFilter.value ||
      includeBrush.value,
  ),
);

async function loadList() {
  loading.value = true;
  const { seq, signal } = listLoader.next();
  try {
    const res = await orderApi.list(
      {
        page: page.value,
        page_size: pageSize.value,
        keyword: keyword.value.trim() || undefined,
        entity_id: entityFilter.value,
        taxpayer_type: taxpayerFilter.value || undefined,
        shop_id: shopFilter.value,
        order_channel: channelFilter.value || undefined,
        order_status: statusFilter.value,
        include_brush: includeBrush.value,
      },
      { signal },
    );
    if (!listLoader.isLatest(seq)) return;
    orders.value = res.items;
    total.value = res.pagination.total;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (listLoader.isLatest(seq)) {
      loading.value = false;
    }
  }
}

function handleSearch() {
  page.value = 1;
  loadList();
}

function resetOrderFilters() {
  keyword.value = "";
  entityFilter.value = undefined;
  taxpayerFilter.value = "";
  shopFilter.value = undefined;
  channelFilter.value = "";
  statusFilter.value = "";
  includeBrush.value = false;
  handleSearch();
}

function handleSizeChange(size: number) {
  pageSize.value = size;
  page.value = 1;
  loadList();
}

function openShip(row: OrderInfo) {
  shipOrderId.value = row.id;
  shipDialog.value = true;
}

function openEditOrder(row: OrderInfo) {
  dialogTargetOrder.value = row;
  editDialog.value = true;
}

function openAssignSales(row: OrderInfo) {
  dialogTargetOrder.value = row;
  assignDialog.value = true;
}

function openReissue(row: OrderInfo) {
  reissueOrder.value = row;
  reissueVisible.value = true;
}

async function openDetail(id: number) {
  detailDrawer.value = true;
  detailLoading.value = true;
  activeOrder.value = null;
  const { seq, signal } = detailLoader.next();
  try {
    const detail = await orderApi.get(id, { signal });
    if (!detailLoader.isLatest(seq)) return;
    activeOrder.value = detail;
  } catch {
    if (detailLoader.isLatest(seq)) {
      detailDrawer.value = false;
    }
  } finally {
    if (detailLoader.isLatest(seq)) {
      detailLoading.value = false;
    }
  }
}

async function onOrderMutated(orderId?: number) {
  await loadList();
  if (orderId && detailDrawer.value && activeOrder.value?.id === orderId) {
    await openDetail(orderId);
  }
}

async function finishOrder(id: number) {
  await rowLock.runLocked(id, async () => {
    if (!(await confirmAction("确认将该订单标记为已完结？"))) return;
    try {
      await orderApi.finish(id);
      ElMessage.success("订单已完结");
      await onOrderMutated(id);
    } catch {
      // Handled by interceptor
    }
  });
}

async function cancelOrder(id: number) {
  await rowLock.runLocked(id, async () => {
    if (
      !(await confirmAction(
        "确认取消该订单？取消后无法再发货。已有净收款的订单需先完成退款，否则系统将拒绝取消。",
        "取消订单",
      ))
    ) {
      return;
    }
    try {
      await orderApi.cancel(id);
      ElMessage.success("订单已取消");
      await onOrderMutated(id);
    } catch {
      // Handled by interceptor
    }
  });
}

function onRowCommand(cmd: string, row: OrderInfo) {
  if (cmd === "edit") openEditOrder(row);
  else if (cmd === "assign") openAssignSales(row);
  else if (cmd === "finish") finishOrder(row.id);
  else if (cmd === "reissue") openReissue(row);
  else if (cmd === "cancel") cancelOrder(row.id);
}

onMounted(loadList);
</script>

<style scoped>
.order-list-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.filter-card {
  padding: 14px 16px;
}

.filter-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 12px;
}

.filter-control {
  width: 150px;
  flex: 0 1 150px;
}

.filter-control-sm {
  width: 132px;
  flex-basis: 132px;
}

.filter-search {
  width: 230px;
  flex-basis: 230px;
}

.filter-brush {
  margin-right: 0;
  white-space: nowrap;
}

.filter-query {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
}

.table-card {
  padding: 16px;
}

.table-toolbar {
  align-items: center;
  margin-bottom: 12px;
}

.table-title {
  color: var(--xc-text);
  font-size: 15px;
  font-weight: 600;
}

@media (max-width: 760px) {
  .filter-control,
  .filter-control-sm,
  .filter-search {
    flex: 1 1 calc(50% - 6px);
    width: auto;
    min-width: 0;
  }

  .filter-query {
    width: 100%;
    margin-left: 0;
    justify-content: flex-end;
  }
}

@media (max-width: 480px) {
  .filter-control,
  .filter-control-sm,
  .filter-search {
    flex-basis: 100%;
  }
}
</style>
