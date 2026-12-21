<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Deliveries -->
      <el-tab-pane label="发货单管理" name="deliveries">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="deliveryKeyword"
              placeholder="搜索发货单号 / 快递单号"
              clearable
              style="width: 220px"
              @keyup.enter="searchDeliveries"
            />
            <el-select
              v-model="deliveryStatusFilter"
              placeholder="全部状态"
              clearable
              style="width: 130px"
              @change="searchDeliveries"
            >
              <el-option label="待发货" value="PENDING" />
              <el-option label="已发货" value="SHIPPED" />
              <el-option label="已签收" value="SIGNED" />
            </el-select>
            <el-button @click="searchDeliveries">查询</el-button>
            <el-button
              v-if="deliveryKeyword.trim() || deliveryStatusFilter"
              link
              type="info"
              @click="deliveryKeyword = ''; deliveryStatusFilter = ''; searchDeliveries()"
            >
              重置
            </el-button>
          </div>
        </div>
        <el-table :data="deliveries" v-loading="deliveryLoading" stripe size="small" empty-text="暂无发货单">
          <el-table-column prop="delivery_no" label="发货单号" min-width="150" class-name="mono" />
          <el-table-column label="关联订单" min-width="145" class-name="mono">
            <template #default="{ row }">{{ row.order_no || `#${row.order_id}` }}</template>
          </el-table-column>
          <el-table-column label="客户" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column label="发货方式" width="100">
            <template #default="{ row }">
              <el-tag :type="row.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
                {{ row.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="发货仓 / 代发商" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">
              {{
                row.delivery_type === "DROP_SHIP"
                  ? appStore.supplierName(row.supplier_id, row.supplier_name)
                  : appStore.warehouseName(row.warehouse_id, row.warehouse_name)
              }}
            </template>
          </el-table-column>
          <el-table-column label="本次发货内容" min-width="230" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag size="small" type="info" style="margin-right: 6px">
                {{ row.items?.length || row.item_count || 0 }} 品
              </el-tag>
              <span>{{ row.items_summary || "-" }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="logistics_company" label="物流公司" width="100" />
          <el-table-column prop="tracking_no" label="快递单号" min-width="130" class-name="mono" />
          <el-table-column label="物流成本" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.shipping_cost) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="85">
            <template #default="{ row }">
              <el-tag :type="DELIVERY_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ DELIVERY_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status !== 'SIGNED'" v-perm="'fulfillment:ship'" link type="primary" size="small" @click="signDelivery(row.id)">
                确认签收
              </el-button>
              <el-button link type="info" size="small" @click="openDeliveryDetail(row.id)">详情</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="deliveryPage"
            :page-size="20"
            :total="deliveryTotal"
            layout="total, prev, pager, next"
            @current-change="loadDeliveries"
          />
        </div>
      </el-tab-pane>

      <!-- Sales Returns -->
      <el-tab-pane label="销售退货单" name="returns">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="returnKeyword"
              placeholder="搜索退货单号"
              clearable
              style="width: 210px"
              @keyup.enter="searchReturns"
            />
            <el-select
              v-model="returnStatusFilter"
              placeholder="全部状态"
              clearable
              style="width: 130px"
              @change="searchReturns"
            >
              <el-option label="申请中" value="APPLY" />
              <el-option label="已签收" value="RECEIVED" />
              <el-option label="已入库" value="STORED" />
              <el-option label="已退款" value="REFUNDED" />
              <el-option label="已拒绝" value="REJECTED" />
            </el-select>
            <el-button @click="searchReturns">查询</el-button>
            <el-button
              v-if="returnKeyword.trim() || returnStatusFilter"
              link
              type="info"
              @click="returnKeyword = ''; returnStatusFilter = ''; searchReturns()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'fulfillment:return'" type="primary" icon="Plus" @click="openReturnDialog">新建退货申请</el-button>
          </div>
        </div>
        <el-table :data="returns" v-loading="returnLoading" stripe size="small" empty-text="暂无退货单">
          <el-table-column prop="return_no" label="退货单号" min-width="155" class-name="mono" />
          <el-table-column label="关联订单" min-width="160" class-name="mono" show-overflow-tooltip>
            <template #default="{ row }">{{ row.order_no || orderNoLabel(row.order_id) }}</template>
          </el-table-column>
          <el-table-column label="客户" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column prop="return_reason" label="退货原因" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">{{ row.return_reason || "-" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="RETURN_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ RETURN_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="申请时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="230" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openReturnDetail(row.id)">详情</el-button>
              <el-button
                v-if="row.status === 'APPLY'"
                v-perm="'fulfillment:return'"
                link
                type="warning"
                size="small"
                @click="transitionReturn(row.id, 'RECEIVED', '确认仓库已签收该退货包裹？')"
              >
                确认签收
              </el-button>
              <el-button
                v-if="row.status === 'APPLY' || row.status === 'RECEIVED'"
                v-perm="'fulfillment:return'"
                link
                type="success"
                size="small"
                @click="transitionReturn(row.id, 'STORED', '确认质检通过并执行退货入库回补库存？')"
              >
                质检入库
              </el-button>
              <el-button
                v-if="row.status === 'APPLY' || row.status === 'RECEIVED'"
                v-perm="'fulfillment:return'"
                link
                type="danger"
                size="small"
                @click="transitionReturn(row.id, 'REJECTED', '确认驳回该退货申请？')"
              >
                驳回
              </el-button>
              <el-button
                v-if="row.status === 'STORED'"
                v-perm="'fulfillment:return'"
                link
                type="primary"
                size="small"
                @click="transitionReturn(row.id, 'REFUNDED', '确认该退货单已在财务模块足额退款并关闭？')"
              >
                确认已退款
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="returnPage"
            :page-size="20"
            :total="returnTotal"
            layout="total, prev, pager, next"
            @current-change="loadReturns"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- Return Dialog -->
    <el-dialog v-model="returnDialog" title="新建销售退货申请（审核/质检后入库）" width="560px">
      <el-form :model="returnForm" label-width="105px">
        <el-form-item label="选择原订单" required>
          <el-select
            v-model="returnForm.order_id"
            filterable
            remote
            reserve-keyword
            :remote-method="searchOrdersForReturn"
            :loading="searchingOrders"
            placeholder="输入订单号或客户名搜索原订单"
            style="width: 100%"
            @change="onReturnOrderChange"
          >
            <el-option
              v-for="o in orderOptions"
              :key="o.id"
              :label="`${o.order_no} · ${appStore.customerName(o.customer_id, o.customer_name)} · ${formatMoney(o.pay_amount)}`"
              :value="o.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="退货类型" required>
          <el-radio-group v-model="returnForm.return_type" @change="onReturnTypeChange">
            <el-radio :value="1">退货退款（实物回库）</el-radio>
            <el-radio :value="2">仅退款（不退实物）</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="退货商品明细" required>
          <el-select
            v-model="returnForm.order_item_id"
            :loading="loadingOrderItems"
            :disabled="!returnForm.order_id"
            placeholder="请先选择原订单，再勾选退货商品"
            style="width: 100%"
            @change="onReturnItemChange"
          >
            <el-option
              v-for="it in returnOrderItems"
              :key="it.id"
              :label="`${it.product_name || appStore.skuLabel(it.sku_id)}${it.package_size ? ` (${it.package_size})` : ''} · 下单 ${formatQty(it.quantity)}${it.unit || it.base_unit || ''} / 已发 ${formatQty(it.shipped_qty ?? 0)}`"
              :value="it.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-if="returnForm.return_type === 1" label="入库仓库">
          <el-select
            v-model="returnForm.warehouse_id"
            clearable
            placeholder="留空按原发货批次"
            style="width: 100%"
          >
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="退货数量" required>
          <div style="display: flex; align-items: center; gap: 8px; width: 100%">
            <el-input-number v-model="returnForm.return_qty" :min="0.0001" :precision="4" style="flex: 1" />
            <span v-if="selectedReturnItemUnit" style="font-size: 12px; color: var(--xc-text-muted); white-space: nowrap">
              {{ selectedReturnItemUnit }}（订单单位）
            </span>
          </div>
        </el-form-item>
        <el-form-item v-if="returnForm.return_type === 1" label="质检处理结果">
          <el-select v-model="returnForm.quality_status" style="width: 100%">
            <el-option label="良品回原批次库（恢复可售）" :value="1" />
            <el-option label="次品锁定隔离库（不可售）" :value="2" />
            <el-option label="报损销毁（仅留审计记录）" :value="3" />
          </el-select>
        </el-form-item>
        <el-form-item label="退货原因">
          <el-input v-model="returnForm.return_reason" placeholder="选填，如包装破损、规格不符等" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="returnDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingReturn" @click="submitReturn">提交申请</el-button>
      </template>
    </el-dialog>

    <!-- Delivery Detail Drawer -->
    <el-drawer v-model="deliveryDetailDrawer" :title="`发货单详情 - ${activeDelivery?.delivery_no || ''}`" size="720px">
      <div v-if="activeDelivery">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="发货单号">{{ activeDelivery.delivery_no }}</el-descriptions-item>
          <el-descriptions-item label="关联订单号">{{ activeDelivery.order_no || `#${activeDelivery.order_id}` }}</el-descriptions-item>
          <el-descriptions-item label="客户">
            {{ appStore.customerName(activeDelivery.customer_id, activeDelivery.customer_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="来源店铺">
            {{ appStore.shopName(activeDelivery.shop_id, activeDelivery.shop_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="发货方式">
            <el-tag :type="activeDelivery.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
              {{ activeDelivery.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="activeDelivery.delivery_type === 'DROP_SHIP' ? '代发供应商' : '出库仓库'">
            {{
              activeDelivery.delivery_type === "DROP_SHIP"
                ? appStore.supplierName(activeDelivery.supplier_id, activeDelivery.supplier_name)
                : appStore.warehouseName(activeDelivery.warehouse_id, activeDelivery.warehouse_name)
            }}
          </el-descriptions-item>
          <el-descriptions-item label="物流公司">{{ activeDelivery.logistics_company || "-" }}</el-descriptions-item>
          <el-descriptions-item label="快递单号">{{ activeDelivery.tracking_no || "-" }}</el-descriptions-item>
          <el-descriptions-item label="物流成本">{{ formatMoney(activeDelivery.shipping_cost) }}</el-descriptions-item>
          <el-descriptions-item label="发货时间">{{ formatDateTime(activeDelivery.ship_time) }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            {{ DELIVERY_STATUS_MAP[activeDelivery.status]?.label || activeDelivery.status }}
          </el-descriptions-item>
          <el-descriptions-item label="备注">{{ activeDelivery.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>本批发货商品明细（共 {{ activeDelivery.items?.length || 0 }} 行）</h4>
        <el-table :data="activeDelivery.items || []" size="small" stripe border>
          <el-table-column label="实发原料 / SKU" min-width="190">
            <template #default="{ row }">
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                <strong>{{ row.product_name || `SKU #${row.sku_id}` }}</strong>
                <el-tag v-if="row.is_substituted" type="warning" size="small">换规/自定</el-tag>
              </div>
              <div style="font-size: 11px; color: var(--xc-text-muted)">
                {{ row.sku_code || "-" }} · {{ row.package_size || "-" }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="关联订单品" min-width="155" show-overflow-tooltip>
            <template #default="{ row }">
              <div>{{ row.order_product_name || `订单行 #${row.order_item_id}` }}</div>
              <div style="font-size: 11px; color: var(--xc-text-muted)">
                下单 {{ formatQty(row.order_item_quantity) }}{{ row.order_item_unit || "" }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="实发数量" width="110" align="right">
            <template #default="{ row }">{{ formatQty(row.quantity) }} {{ row.unit || row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column :label="activeDelivery.delivery_type === 'DROP_SHIP' ? '代发单价' : '扣减批次'" min-width="135">
            <template #default="{ row }">
              <span v-if="activeDelivery.delivery_type === 'DROP_SHIP'">{{ formatMoney(row.drop_ship_cost_price) }}</span>
              <span v-else class="mono">{{ row.batch_nos || "-" }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="明细说明" min-width="130">
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>

    <!-- Return Detail Drawer -->
    <el-drawer v-model="returnDetailDrawer" :title="`退货单详情 - ${activeReturn?.return_no || ''}`" size="660px">
      <div v-if="activeReturn">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="退货单号">{{ activeReturn.return_no }}</el-descriptions-item>
          <el-descriptions-item label="关联订单">{{ activeReturn.order_no || orderNoLabel(activeReturn.order_id) }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ appStore.customerName(activeReturn.customer_id, activeReturn.customer_name) }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="RETURN_STATUS_MAP[activeReturn.status]?.type || 'info'" size="small">
              {{ RETURN_STATUS_MAP[activeReturn.status]?.label || activeReturn.status }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="入库仓库">{{ appStore.warehouseName(activeReturn.warehouse_id) }}</el-descriptions-item>
          <el-descriptions-item label="申请时间">{{ formatDateTime(activeReturn.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="退货原因" :span="2">{{ activeReturn.return_reason || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>退货明细（共 {{ activeReturn.items?.length || 0 }} 条）</h4>
        <el-table :data="activeReturn.items || []" size="small" stripe border>
          <el-table-column prop="order_item_id" label="原订单明细ID" width="110" />
          <el-table-column label="退货类型" width="95">
            <template #default="{ row }">
              <el-tag :type="row.return_type === 2 ? 'info' : 'primary'" size="small">
                {{ row.return_type === 2 ? "仅退款" : "退货退款" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="return_qty" label="申请退货量（订单单位）" width="150" align="right">
            <template #default="{ row }">{{ formatQty(row.return_qty) }}</template>
          </el-table-column>
          <el-table-column prop="actual_qty" label="实际回库量（基准单位）" width="150" align="right">
            <template #default="{ row }">{{ formatQty(row.actual_qty) }}</template>
          </el-table-column>
          <el-table-column label="质检处理结果" min-width="145">
            <template #default="{ row }">
              <el-tag :type="QUALITY_STATUS_MAP[row.quality_status]?.type || 'info'" size="small">
                {{ QUALITY_STATUS_MAP[row.quality_status]?.label || row.quality_status }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
        <div
          v-if="activeReturn.status === 'APPLY' || activeReturn.status === 'RECEIVED'"
          style="margin-top: 16px; display: flex; gap: 8px; justify-content: flex-end"
        >
          <el-button
            v-if="activeReturn.status === 'APPLY'"
            v-perm="'fulfillment:return'"
            type="warning"
            @click="transitionReturn(activeReturn.id, 'RECEIVED', '确认仓库已签收该退货包裹？')"
          >
            确认签收
          </el-button>
          <el-button
            v-perm="'fulfillment:return'"
            type="success"
            @click="transitionReturn(activeReturn.id, 'STORED', '确认质检通过并执行退货入库回补库存？')"
          >
            质检确认入库
          </el-button>
          <el-button
            v-perm="'fulfillment:return'"
            type="danger"
            plain
            @click="transitionReturn(activeReturn.id, 'REJECTED', '确认驳回该退货申请？')"
          >
            驳回申请
          </el-button>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { orderApi } from "@/api/order";
import { useAppStore } from "@/stores/app";
import type {
  DeliveryNote,
  OrderInfo,
  OrderItem,
  SalesReturnNote,
} from "@/types/api";
import {
  DELIVERY_STATUS_MAP,
  formatDateTime,
  formatMoney,
  QUALITY_STATUS_MAP,
  RETURN_STATUS_MAP,
} from "@/utils/format";

const appStore = useAppStore();
const activeTab = ref("deliveries");

const orderOptions = ref<OrderInfo[]>([]);
const orderMap = computed(() => {
  const m = new Map<number, OrderInfo>();
  orderOptions.value.forEach((o) => m.set(o.id, o));
  return m;
});

function orderNoLabel(orderId: number): string {
  return orderMap.value.get(orderId)?.order_no || `订单 #${orderId}`;
}

const deliveryLoading = ref(false);
const deliveryKeyword = ref("");
const deliveryStatusFilter = ref("");
const deliveryPage = ref(1);
const deliveryTotal = ref(0);
const deliveries = ref<DeliveryNote[]>([]);

const returnLoading = ref(false);
const returnKeyword = ref("");
const returnStatusFilter = ref("");
const returnPage = ref(1);
const returnTotal = ref(0);
const returns = ref<SalesReturnNote[]>([]);

const returnDialog = ref(false);
const submittingReturn = ref(false);
const searchingOrders = ref(false);
const loadingOrderItems = ref(false);
const returnOrderItems = ref<OrderItem[]>([]);
const returnDetailDrawer = ref(false);
const activeReturn = ref<SalesReturnNote | null>(null);
const returnForm = reactive({
  order_id: undefined as number | undefined,
  order_item_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  return_type: 1 as 1 | 2,
  return_qty: 1,
  quality_status: 1,
  return_reason: "",
});

const selectedReturnItemUnit = computed(() => {
  const it = returnOrderItems.value.find((x) => x.id === returnForm.order_item_id);
  return it ? it.unit || it.base_unit || "" : "";
});

const deliveryDetailDrawer = ref(false);
const activeDelivery = ref<DeliveryNote | null>(null);

function formatQty(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0";
  return Number(num.toFixed(4)).toString();
}

async function openDeliveryDetail(id: number) {
  try {
    activeDelivery.value = await fulfillmentApi.getDelivery(id);
    deliveryDetailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function loadOrderOptions(keyword?: string) {
  searchingOrders.value = true;
  try {
    const res = await orderApi
      .list({ page: 1, page_size: 50, keyword: keyword?.trim() || undefined })
      .catch(() => ({ items: [] as OrderInfo[] }));
    orderOptions.value = res.items;
  } finally {
    searchingOrders.value = false;
  }
}

function searchOrdersForReturn(query: string) {
  loadOrderOptions(query);
}

async function openReturnDialog() {
  await loadOrderOptions();
  returnOrderItems.value = [];
  returnForm.order_id = undefined;
  returnForm.order_item_id = undefined;
  returnForm.warehouse_id = undefined;
  returnForm.return_type = 1;
  returnForm.return_qty = 1;
  returnForm.quality_status = 1;
  returnForm.return_reason = "";
  returnDialog.value = true;
}

function onReturnTypeChange() {
  if (returnForm.order_item_id) {
    onReturnItemChange(returnForm.order_item_id);
  }
}

async function onReturnOrderChange(orderId: number) {
  returnForm.order_item_id = undefined;
  returnOrderItems.value = [];
  if (!orderId) return;
  loadingOrderItems.value = true;
  try {
    const detail = await orderApi.get(orderId);
    returnOrderItems.value = detail.items || [];
    if (returnOrderItems.value.length === 1) {
      returnForm.order_item_id = returnOrderItems.value[0].id;
      onReturnItemChange(returnOrderItems.value[0].id);
    }
  } finally {
    loadingOrderItems.value = false;
  }
}

function onReturnItemChange(itemId: number) {
  const it = returnOrderItems.value.find((x) => x.id === itemId);
  if (!it) return;
  if (returnForm.return_type === 2) {
    const rem = Number(it.remaining_qty ?? it.quantity ?? 1);
    returnForm.return_qty = rem > 0 ? rem : Number(it.quantity || 1);
  } else {
    const shipped = Number(it.shipped_qty ?? it.quantity ?? 1);
    returnForm.return_qty = shipped > 0 ? shipped : Number(it.quantity || 1);
  }
}

async function openReturnDetail(id: number) {
  try {
    activeReturn.value = await fulfillmentApi.getReturn(id);
    returnDetailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function loadDeliveries() {
  deliveryLoading.value = true;
  try {
    const d = await fulfillmentApi.listDeliveries({
      page: deliveryPage.value,
      page_size: 20,
      keyword: deliveryKeyword.value.trim() || undefined,
      status: deliveryStatusFilter.value || undefined,
    });
    deliveries.value = d.items;
    deliveryTotal.value = d.pagination.total;
  } finally {
    deliveryLoading.value = false;
  }
}

async function loadReturns() {
  returnLoading.value = true;
  try {
    const r = await fulfillmentApi.listReturns({
      page: returnPage.value,
      page_size: 20,
      keyword: returnKeyword.value.trim() || undefined,
      status: returnStatusFilter.value || undefined,
    });
    returns.value = r.items;
    returnTotal.value = r.pagination.total;
  } finally {
    returnLoading.value = false;
  }
}

function searchDeliveries() {
  deliveryPage.value = 1;
  loadDeliveries();
}
function searchReturns() {
  returnPage.value = 1;
  loadReturns();
}

async function loadAll() {
  await Promise.all([loadOrderOptions(), loadDeliveries(), loadReturns()]);
}

async function signDelivery(id: number) {
  try {
    await fulfillmentApi.signDelivery(id);
    ElMessage.success("发货单已签收");
    await loadDeliveries();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function submitReturn() {
  if (!returnForm.order_id) {
    ElMessage.warning("请选择原订单");
    return;
  }
  if (!returnForm.order_item_id) {
    ElMessage.warning("请选择退货商品明细");
    return;
  }
  if (!returnForm.return_qty || returnForm.return_qty <= 0) {
    ElMessage.warning("退货数量必须大于 0");
    return;
  }
  submittingReturn.value = true;
  try {
    await fulfillmentApi.createReturn({
      order_id: returnForm.order_id,
      warehouse_id: returnForm.return_type === 1 ? (returnForm.warehouse_id || 0) : 0,
      return_reason: returnForm.return_reason.trim(),
      items: [
        {
          order_item_id: returnForm.order_item_id,
          return_qty: returnForm.return_qty,
          return_type: returnForm.return_type,
          quality_status: returnForm.return_type === 1 ? returnForm.quality_status : 1,
        },
      ],
    });
    returnDialog.value = false;
    ElMessage.success(
      returnForm.return_type === 2
        ? "仅退款申请已提交"
        : "退货申请已提交（待仓库签收与质检入库）",
    );
    await loadReturns();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    submittingReturn.value = false;
  }
}

async function transitionReturn(id: number, targetStatus: string, confirmText: string) {
  try {
    await ElMessageBox.confirm(confirmText, "退货流程确认", { type: "warning" });
  } catch {
    return;
  }
  try {
    const updated = (await fulfillmentApi.updateReturnStatus(id, targetStatus)) as SalesReturnNote & {
      credit_memo?: { refund_no: string; refund_amount: string };
    };
    const labelMap: Record<string, string> = {
      RECEIVED: "已确认签收",
      STORED: updated?.credit_memo
        ? `质检入库完成，已自动生成月结应收冲减 ${updated.credit_memo.refund_no}（¥${updated.credit_memo.refund_amount}）`
        : "质检通过并已入库回补库存",
      REFUNDED: "退货单已确认退款关闭",
      REJECTED: "退货申请已驳回",
    };
    ElMessage.success(labelMap[targetStatus] || "状态已更新");
    await loadReturns();
    if (returnDetailDrawer.value && activeReturn.value?.id === id) {
      activeReturn.value = await fulfillmentApi.getReturn(id);
    }
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

onMounted(loadAll);
</script>
