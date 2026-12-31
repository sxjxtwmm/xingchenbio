<template>
  <div class="order-list-page">
    <section class="page-card filter-card">
      <div class="filter-row">
        <el-input
          v-model="keyword"
          class="filter-control filter-search"
          placeholder="订单号 / 平台单号 / 快递单号 / 收货人 / 客户名"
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
      <el-table-column column-key="tracking_nos" label="快递单号" min-width="290">
        <template #default="{ row }">
          <button
            v-if="!(row.tracking_items && row.tracking_items.length) && (row.delivery_count || 0) > 0"
            type="button"
            class="tracking-pending-btn"
            @click.stop="openDetail(row.id)"
          >
            已发货 · 待上传单号
          </button>
          <span v-else-if="!(row.tracking_items && row.tracking_items.length)" class="tracking-empty">-</span>
          <div v-else class="tracking-stack">
            <div class="tracking-cell">
              <span
                v-if="row.tracking_items[0].logistics_company"
                class="tracking-carrier"
                :title="row.tracking_items[0].logistics_company"
              >
                {{ row.tracking_items[0].logistics_company }}
              </span>
              <button
                type="button"
                class="tracking-copy-btn mono tabular"
                :title="`复制快递单号 ${row.tracking_items[0].tracking_no}`"
                @click.stop="copyTrackingNo(row.tracking_items[0].tracking_no)"
              >
                <span class="tracking-no">{{ row.tracking_items[0].tracking_no }}</span>
                <el-icon class="tracking-copy-icon"><CopyDocument /></el-icon>
              </button>
              <el-popover
                v-if="row.tracking_items.length > 1"
                trigger="click"
                :width="310"
                placement="bottom-end"
                :fallback-placements="['bottom-end', 'top-end', 'bottom-start', 'bottom']"
              >
                <template #reference>
                  <button
                    type="button"
                    class="tracking-more-badge tabular"
                    :title="`查看全部 ${row.tracking_items.length} 条快递单号`"
                    @click.stop
                  >
                    +{{ row.tracking_items.length - 1 }}
                  </button>
                </template>
                <div class="tracking-popover">
                  <div class="tracking-popover-head">
                    <span>物流包裹</span>
                    <span class="tracking-popover-count tabular">{{ row.tracking_items.length }} 条</span>
                  </div>
                  <div class="tracking-popover-list">
                    <div
                      v-for="item in row.tracking_items"
                      :key="`${item.delivery_id}-${item.tracking_no}`"
                      class="tracking-popover-item"
                    >
                      <div class="tracking-popover-meta">
                        <span class="tracking-popover-carrier">{{ item.logistics_company || "未填物流" }}</span>
                        <div class="tracking-popover-tags">
                          <span v-if="item.needs_sign_confirm" class="sign-confirm-pill">
                            <el-icon><Check /></el-icon>
                            <span>物流已签收·待确认</span>
                          </span>
                          <el-tag
                            v-else
                            :type="getLogisticsTransitStateMeta(item.transit_state).type"
                            size="small"
                            effect="plain"
                          >
                            {{ getLogisticsTransitStateMeta(item.transit_state).label }}
                          </el-tag>
                          <el-tag
                            :type="DELIVERY_STATUS_MAP[item.status]?.type || 'info'"
                            size="small"
                            effect="plain"
                          >
                            {{ DELIVERY_STATUS_MAP[item.status]?.label || item.status || "-" }}
                          </el-tag>
                        </div>
                      </div>
                      <div class="tracking-popover-row">
                        <span class="tracking-popover-no mono tabular">{{ item.tracking_no }}</span>
                        <div class="tracking-popover-actions">
                          <el-button
                            link
                            type="primary"
                            size="small"
                            @click="copyTrackingNo(item.tracking_no)"
                          >
                            <el-icon><CopyDocument /></el-icon>
                            <span>复制</span>
                          </el-button>
                          <el-button
                            link
                            type="primary"
                            size="small"
                            @click="openTraceDrawer(item.delivery_id)"
                          >
                            查轨迹
                          </el-button>
                        </div>
                      </div>
                      <div
                        class="tracking-popover-route"
                        :title="item.latest_route_context || undefined"
                      >
                        {{ item.latest_route_context || "暂无最新路由，点击查轨迹刷新" }}
                      </div>
                    </div>
                  </div>
                </div>
              </el-popover>
            </div>
            <button
              type="button"
              class="tracking-route-btn"
              :title="row.tracking_items[0].latest_route_context || '点击查询最新路由'"
              @click.stop="openTraceDrawer(row.tracking_items[0].delivery_id)"
            >
              <span v-if="row.tracking_items[0].needs_sign_confirm" class="sign-confirm-pill">
                <el-icon><Check /></el-icon>
                <span>物流已签收·待确认</span>
              </span>
              <el-tag
                v-else
                :type="getLogisticsTransitStateMeta(row.tracking_items[0].transit_state).type"
                size="small"
                class="tracking-state-tag"
              >
                {{ getLogisticsTransitStateMeta(row.tracking_items[0].transit_state).label }}
              </el-tag>
              <span
                class="tracking-route-text"
                :class="{ 'is-empty': !row.tracking_items[0].latest_route_context }"
              >
                {{ row.tracking_items[0].latest_route_context || "点击查询最新路由" }}
              </span>
            </button>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="下单时间" width="160">
        <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="205" :fixed="isCompactViewport ? false : 'right'" align="center">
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

    <OrderCreateDialog
      v-model="createDialog"
      :initial-customer-id="prefillCustomerId"
      :initial-contract-id="prefillContractId"
      @update:model-value="onCreateDialogToggle"
      @success="loadList"
    />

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
      @tracking-updated="onOrderMutated"
    />

    <LogisticsTraceDrawer
      v-model="traceDrawerVisible"
      :delivery-id="activeTraceDeliveryId"
      @refreshed="loadList"
      @signed="onTraceSigned"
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
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { orderApi } from "@/api/order";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import LogisticsTraceDrawer from "@/components/LogisticsTraceDrawer.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { OrderInfo } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  DELIVERY_STATUS_MAP,
  formatDateTime,
  formatMoney,
  getLogisticsTransitStateMeta,
  ORDER_STATUS_MAP,
} from "@/utils/format";
import OrderCreateDialog from "./OrderCreateDialog.vue";
import OrderDetailDrawer from "./OrderDetailDrawer.vue";
import OrderEditAssignDialogs from "./OrderEditAssignDialogs.vue";
import OrderShipDialog from "./OrderShipDialog.vue";
import ReissueDialog from "./ReissueDialog.vue";

const route = useRoute();
const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();
const listLoader = useLatestAsync();
const detailLoader = useLatestAsync();
const rowLock = useActionLock();

const loading = ref(false);
const isCompactViewport = ref(typeof window !== "undefined" ? window.innerWidth <= 900 : false);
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
const prefillCustomerId = ref<number | null>(null);
const prefillContractId = ref<number | null>(null);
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
const traceDrawerVisible = ref(false);
const activeTraceDeliveryId = ref<number | null>(null);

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
        order_status: statusFilter.value || undefined,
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
  taxpayerFilter.value = undefined;
  shopFilter.value = undefined;
  channelFilter.value = undefined;
  statusFilter.value = undefined;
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

function openTraceDrawer(deliveryId: number) {
  activeTraceDeliveryId.value = deliveryId;
  traceDrawerVisible.value = true;
}

function onTraceSigned() {
  onOrderMutated(activeOrder.value?.id);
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

function onCreateDialogToggle(val: boolean) {
  createDialog.value = val;
  if (!val) {
    prefillCustomerId.value = null;
    prefillContractId.value = null;
  }
}

function handleRouteQuery() {
  const action = typeof route.query.action === "string" ? route.query.action : "";
  const rawCustomerId = typeof route.query.customer_id === "string" ? Number(route.query.customer_id) : NaN;
  const rawContractId = typeof route.query.contract_id === "string" ? Number(route.query.contract_id) : NaN;
  const rawOrderId = typeof route.query.order_id === "string" ? Number(route.query.order_id) : NaN;

  if (action === "create" && authStore.hasPerm("order:write")) {
    prefillCustomerId.value = Number.isFinite(rawCustomerId) && rawCustomerId > 0 ? rawCustomerId : null;
    prefillContractId.value = Number.isFinite(rawContractId) && rawContractId > 0 ? rawContractId : null;
    createDialog.value = true;
    router.replace({ path: route.path });
  } else if (Number.isFinite(rawOrderId) && rawOrderId > 0) {
    openDetail(rawOrderId);
    router.replace({ path: route.path });
  }
}

watch(
  () => [route.query.action, route.query.customer_id, route.query.contract_id, route.query.order_id],
  () => handleRouteQuery(),
);

function syncCompactViewport() {
  isCompactViewport.value = typeof window !== "undefined" ? window.innerWidth <= 900 : false;
}

function copyTextFallback(text: string): boolean {
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.top = "0";
  textarea.style.left = "-9999px";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  try {
    textarea.select();
    textarea.setSelectionRange(0, text.length);
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    textarea.remove();
  }
}

async function copyTrackingNo(trackingNo: string) {
  const value = trackingNo.trim();
  if (!value) return;
  let copied = false;
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(value);
      copied = true;
    } catch {
      copied = copyTextFallback(value);
    }
  } else {
    copied = copyTextFallback(value);
  }
  if (copied) {
    ElMessage.success("已复制快递单号");
  } else {
    ElMessage.warning("复制失败，请手动复制");
  }
}

onMounted(() => {
  window.addEventListener("resize", syncCompactViewport);
  loadList();
  handleRouteQuery();
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", syncCompactViewport);
});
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
  width: 280px;
  flex-basis: 280px;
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

.tracking-empty {
  color: var(--xc-text-muted);
}

.tracking-pending-btn {
  padding: 2px 6px;
  border: 1px dashed var(--xc-border);
  border-radius: 4px;
  background: transparent;
  color: var(--xc-text-muted);
  font-size: 12px;
  line-height: 1.4;
  cursor: pointer;
}

.tracking-pending-btn:hover {
  border-color: var(--xc-primary);
  color: var(--xc-primary);
}

.tracking-stack {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.tracking-cell {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.tracking-route-btn {
  display: flex;
  align-items: center;
  gap: 4px;
  width: 100%;
  min-width: 0;
  padding: 2px 4px;
  border: 1px solid transparent;
  border-radius: 4px;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.tracking-route-btn:hover {
  background: var(--xc-surface-muted);
  border-color: var(--xc-border);
}

.tracking-state-tag {
  flex: 0 0 auto;
}

.tracking-route-text {
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--xc-text-secondary);
  font-size: 11.5px;
  line-height: 1.45;
}

.tracking-route-text.is-empty {
  color: var(--xc-text-muted);
}

.sign-confirm-pill {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 6px;
  border: 1px solid color-mix(in srgb, var(--xc-positive) 45%, transparent);
  border-radius: 4px;
  background: color-mix(in srgb, var(--xc-positive) 14%, transparent);
  color: var(--xc-positive);
  font-size: 11px;
  font-weight: 500;
  line-height: 1.45;
  white-space: nowrap;
}

.tracking-carrier {
  flex: 0 0 auto;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--xc-surface-muted);
  color: var(--xc-text-secondary);
  font-size: 11px;
  line-height: 1.5;
  white-space: nowrap;
}

.tracking-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  padding: 2px 4px;
  border: 1px solid transparent;
  border-radius: 4px;
  background: transparent;
  color: var(--xc-text);
  font-size: 12px;
  line-height: 1.4;
  cursor: pointer;
}

.tracking-copy-btn:hover {
  color: var(--xc-primary);
  background: var(--xc-surface-muted);
  border-color: var(--xc-border);
}

.tracking-no {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tracking-copy-icon {
  flex: 0 0 auto;
  font-size: 12px;
  color: var(--xc-text-muted);
}

.tracking-copy-btn:hover .tracking-copy-icon {
  color: var(--xc-primary);
}

.tracking-more-badge {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 20px;
  padding: 0 6px;
  border: 1px solid var(--xc-border);
  border-radius: 4px;
  background: var(--xc-surface-muted);
  color: var(--xc-text-secondary);
  font-size: 11px;
  font-weight: 500;
  line-height: 1;
  cursor: pointer;
}

.tracking-more-badge:hover {
  border-color: var(--xc-primary);
  color: var(--xc-primary);
}

.tracking-popover {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tracking-popover-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--xc-border);
  color: var(--xc-text);
  font-size: 13px;
  font-weight: 600;
}

.tracking-popover-count {
  color: var(--xc-text-muted);
  font-size: 12px;
  font-weight: 400;
}

.tracking-popover-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tracking-popover-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px;
  border: 1px solid var(--xc-border);
  border-radius: 6px;
  background: var(--xc-surface-muted);
}

.tracking-popover-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px 8px;
}

.tracking-popover-tags {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}

.tracking-popover-carrier {
  color: var(--xc-text-secondary);
  font-size: 12px;
  font-weight: 500;
}

.tracking-popover-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.tracking-popover-actions {
  display: inline-flex;
  align-items: center;
  flex: 0 0 auto;
  gap: 4px;
}

.tracking-popover-no {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--xc-text);
  font-size: 12.5px;
}

.tracking-popover-route {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--xc-text-muted);
  font-size: 11.5px;
  line-height: 1.45;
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
