<template>
  <el-drawer
    :model-value="modelValue"
    :title="`订单全链路详情 - ${order?.order_no || ''}`"
    size="min(860px, 100vw)"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading">
      <template v-if="order">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="订单号">
            <el-tag :type="order.order_channel === 'ONLINE' ? 'primary' : 'info'" size="small" style="margin-right: 6px">
              {{ order.order_channel === "ONLINE" ? "线上订单" : "线下订单" }}
            </el-tag>
            <span class="mono">{{ order.order_no }}</span>
            <el-tag
              v-if="order.source_order_id || order.source_return_id"
              type="warning"
              size="small"
              style="margin-left: 6px"
            >
              售后补发{{ order.source_order_id ? ` · 原单#${order.source_order_id}` : "" }}
              {{ order.source_return_id ? ` · 退货#${order.source_return_id}` : "" }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="订单状态">
            <el-tag :type="ORDER_STATUS_MAP[order.order_status]?.type || 'info'" size="small">
              {{ ORDER_STATUS_MAP[order.order_status]?.label || order.order_status }}
              <template v-if="order.order_status === 'PARTIAL_DELIVERED'">
                ({{ order.delivery_count || order.deliveries?.length || 1 }}批)
              </template>
            </el-tag>
            <el-tag
              :type="order.pay_status === 1 ? 'success' : 'warning'"
              size="small"
              effect="plain"
              style="margin-left: 6px"
            >
              {{ order.pay_status === 1 ? "已收齐" : "待收款" }}
            </el-tag>
            <el-tag v-if="order.settlement_type === 'MONTHLY'" type="warning" size="small" style="margin-left: 6px">
              月结{{ order.due_date ? ` · 到期 ${order.due_date}` : "" }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="来源店铺">{{ appStore.shopName(order.shop_id, order.shop_name) }}</el-descriptions-item>
          <el-descriptions-item label="所属公司主体">
            <span>{{ order.entity_name || appStore.entityName(order.entity_id) }}</span>
            <el-tag v-if="order.taxpayer_type === 'GENERAL'" type="primary" size="small" style="margin-left: 6px">
              一般纳税人
            </el-tag>
            <el-tag v-else-if="order.taxpayer_type === 'SMALL_SCALE'" type="warning" size="small" style="margin-left: 6px">
              小规模
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="客户">{{ appStore.customerName(order.customer_id, order.customer_name) }}</el-descriptions-item>
          <el-descriptions-item label="实付 / 应收 / 未收">
            <span>{{ formatMoney(order.pay_amount) }}</span>
            <span v-if="order.unpaid_amount != null" style="margin-left: 8px; font-size: 12px; color: var(--xc-text-muted)">
              净已收 {{ formatMoney(order.net_paid_amount) }} · 待收
              <strong :style="{ color: Number(order.unpaid_amount) > 0 ? 'var(--xc-negative)' : 'var(--xc-positive)' }">
                {{ formatMoney(order.unpaid_amount) }}
              </strong>
            </span>
          </el-descriptions-item>
          <el-descriptions-item label="物流总成本">{{ formatMoney(order.shipping_cost) }}</el-descriptions-item>
          <el-descriptions-item label="下单成本快照总额">{{ formatMoney(order.snapshot_cost_total) }}</el-descriptions-item>
          <el-descriptions-item label="快照预估毛利">
            <strong :style="{ color: Number(order.snapshot_profit_est || 0) < 0 ? 'var(--xc-negative)' : 'var(--xc-positive)' }">
              {{ formatMoney(order.snapshot_profit_est) }}
            </strong>
          </el-descriptions-item>
          <el-descriptions-item label="归属销售">{{ appStore.employeeName(order.employee_id, order.employee_name) }}</el-descriptions-item>
          <el-descriptions-item label="关联合同" :span="2">
            <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap">
              <template v-if="order.contract_id">
                <el-button link type="primary" size="small" class="mono" @click="goLinkedContract(order.contract_id)">
                  {{ order.contract_no || `合同 #${order.contract_id}` }}
                </el-button>
              </template>
              <span v-else style="color: var(--xc-text-muted)">暂未关联合同</span>
              <el-button
                v-if="
                  authStore.canWriteSalesContracts &&
                  !order.contract_id &&
                  order.order_type !== 'BRUSH' &&
                  order.order_status !== 'CANCELLED'
                "
                type="primary"
                plain
                size="small"
                icon="Document"
                @click="goCreateContractFromOrder(order)"
              >
                生成销售合同
              </el-button>
            </div>
          </el-descriptions-item>
          <el-descriptions-item label="收货人 / 电话" :span="2">
            {{ order.consignee || "-" }} {{ order.consignee_phone }}
          </el-descriptions-item>
          <el-descriptions-item label="收货地址" :span="2">{{ order.consignee_address || "-" }}</el-descriptions-item>
          <el-descriptions-item label="订单备注" :span="2">
            <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px">
              <span>{{ order.remark || "-" }}</span>
              <el-button
                v-if="!['CANCELLED', 'FINISHED'].includes(order.order_status)"
                v-perm="'order:write'"
                link
                type="primary"
                size="small"
                @click="emit('edit', order)"
              >
                编辑收货/备注
              </el-button>
            </div>
          </el-descriptions-item>
        </el-descriptions>

        <h4>商品明细（含固化成本快照与发货进度）</h4>
        <el-table :data="order.items || []" size="small" border stripe style="margin-bottom: 18px">
          <el-table-column label="商品 / SKU / 规格" min-width="200">
            <template #default="{ row }">
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                <span style="font-weight: 600">{{ row.product_name || `SKU #${row.sku_id}` }}</span>
                <el-tag
                  v-if="row.line_type && row.line_type !== 'NORMAL'"
                  :type="ORDER_LINE_TYPE_MAP[row.line_type]?.type || 'warning'"
                  size="small"
                >
                  {{ ORDER_LINE_TYPE_MAP[row.line_type]?.label || row.line_type }}
                </el-tag>
              </div>
              <div style="font-size: 11px; color: var(--xc-text-muted)">
                {{ row.sku_code || "-" }} · {{ row.package_size || "-" }}
                <span v-if="row.line_reason"> · {{ row.line_reason }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="下单量" width="95" align="right">
            <template #default="{ row }">{{ formatQtyNumber(row.quantity) }} {{ row.unit || row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column label="已发 / 仅退" width="90" align="right">
            <template #default="{ row }">
              <div>{{ formatQtyNumber(row.shipped_qty) }}</div>
              <div v-if="Number(row.refund_only_qty || 0) > 0" style="font-size: 11px; color: var(--xc-negative)">
                仅退 {{ formatQtyNumber(row.refund_only_qty) }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="未发量" width="75" align="right">
            <template #default="{ row }">
              <span :style="{ color: Number(row.remaining_qty || 0) > 0 ? 'var(--xc-negative)' : 'var(--xc-positive)', fontWeight: 600 }">
                {{ formatQtyNumber(row.remaining_qty) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="成本快照" width="145" align="right">
            <template #default="{ row }">
              {{ formatMoney(row.cost_price_snapshot) }}<span v-if="row.base_unit" style="font-size: 11px; color: var(--xc-text-muted)">/{{ row.base_unit }}</span>
              <el-tag size="small" type="info" style="margin-left: 4px">
                {{ COST_SOURCE_LABEL[row.cost_source] || row.cost_source || "-" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="成交单价" width="90" align="right">
            <template #default="{ row }">{{ formatMoney(row.unit_price) }}</template>
          </el-table-column>
          <el-table-column label="快照毛利" width="95" align="right">
            <template #default="{ row }">
              <strong :style="{ color: Number(row.snapshot_line_profit || 0) < 0 ? 'var(--xc-negative)' : 'var(--xc-positive)' }">
                {{ formatMoney(row.snapshot_line_profit) }}
              </strong>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px">
          <h4 style="margin: 0">发货批次记录 (共 {{ order.deliveries?.length || 0 }} 批)</h4>
          <el-button
            v-if="['PAID', 'PARTIAL_DELIVERED'].includes(order.order_status) && order.ship_progress !== 'FULL'"
            v-perm="'fulfillment:ship'"
            type="success"
            size="small"
            @click="emit('ship', order)"
          >
            {{ order.ship_progress === "PARTIAL" ? "继续分批发货" : "去发货" }}
          </el-button>
        </div>

        <el-empty v-if="!order.deliveries?.length" description="暂未发货" :image-size="60" />

        <div
          v-for="dn in order.deliveries || []"
          :key="dn.id"
          class="delivery-batch-card"
        >
          <div class="delivery-batch-head">
            <div class="delivery-batch-title">
              <el-tag size="small" type="info">第 {{ dn.batch_seq || "-" }} 批</el-tag>
              <span class="mono delivery-batch-no">{{ dn.delivery_no }}</span>
              <el-tag :type="dn.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
                {{ dn.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
              </el-tag>
              <span class="delivery-batch-source">
                {{
                  dn.delivery_type === "DROP_SHIP"
                    ? `代发商：${appStore.supplierName(dn.supplier_id, dn.supplier_name)}`
                    : `出库仓：${appStore.warehouseName(dn.warehouse_id, dn.warehouse_name)}`
                }}
              </span>
            </div>
            <div class="delivery-batch-badges">
              <span v-if="dn.needs_sign_confirm" class="delivery-sign-badge">
                <el-icon><Check /></el-icon>
                <span>物流已签收，待确认</span>
              </span>
              <el-tag
                v-if="dn.tracking_no"
                :type="getLogisticsTransitStateMeta(dn.transit_state).type"
                size="small"
                effect="plain"
              >
                {{ getLogisticsTransitStateMeta(dn.transit_state).label }}
              </el-tag>
              <el-tag :type="DELIVERY_STATUS_MAP[dn.status]?.type || 'info'" size="small">
                {{ DELIVERY_STATUS_MAP[dn.status]?.label || dn.status }}
              </el-tag>
            </div>
          </div>

          <div class="delivery-batch-meta-bar">
            <div class="delivery-batch-meta">
              <span>物流：{{ dn.logistics_company || "-" }}</span>
              <span>单号：<span class="mono tabular">{{ dn.tracking_no || "-" }}</span></span>
              <span>物流成本：{{ formatMoney(dn.shipping_cost) }}</span>
              <span>发货时间：{{ formatDateTime(dn.ship_time) }}</span>
              <span v-if="dn.remark">备注：{{ dn.remark }}</span>
            </div>
            <div class="delivery-batch-actions">
              <el-button
                v-if="dn.tracking_no"
                link
                type="primary"
                size="small"
                @click="openTraceDrawer(dn.id)"
              >
                查路由
              </el-button>
              <el-button
                v-if="canEditTracking"
                link
                type="primary"
                size="small"
                @click="openTrackingDialog(dn)"
              >
                {{ dn.tracking_no ? "改单号" : "上传单号" }}
              </el-button>
            </div>
          </div>

          <button
            v-if="dn.tracking_no"
            type="button"
            class="delivery-route-strip"
            :title="dn.latest_route_context || '点击查看完整物流轨迹'"
            @click="openTraceDrawer(dn.id)"
          >
            <span class="delivery-route-strip-main">
              <span class="delivery-route-strip-text" :class="{ 'is-empty': !dn.latest_route_context }">
                {{ dn.latest_route_context || "暂无最新路由，点击查看或刷新轨迹" }}
              </span>
              <span v-if="dn.trace_error" class="delivery-route-strip-error">
                （{{ dn.trace_error }}）
              </span>
            </span>
            <span v-if="dn.latest_route_time" class="delivery-route-strip-time tabular">
              {{ formatDateTime(dn.latest_route_time) }}
            </span>
          </button>

          <DeliveryItemsTable :items="dn.items || []" show-remark />
        </div>

        <template v-if="order.payments?.length">
          <h4 style="margin: 14px 0 8px">收款记录 (共 {{ order.payments.length }} 笔)</h4>
          <el-table :data="order.payments" size="small" border style="margin-bottom: 14px">
            <el-table-column prop="pay_no" label="收款单号" min-width="150" class-name="mono" />
            <el-table-column label="金额" width="110" align="right">
              <template #default="{ row }">{{ formatMoney(row.pay_amount) }}</template>
            </el-table-column>
            <el-table-column label="方式" width="110">
              <template #default="{ row }">{{ formatPayMethod(row.pay_method) }}</template>
            </el-table-column>
            <el-table-column label="收款时间" width="155">
              <template #default="{ row }">{{ formatDateTime(row.pay_time) }}</template>
            </el-table-column>
            <el-table-column prop="remark" label="备注" min-width="120" show-overflow-tooltip>
              <template #default="{ row }">{{ row.remark || "-" }}</template>
            </el-table-column>
          </el-table>
        </template>

        <template v-if="order.refunds?.length">
          <h4 style="margin: 14px 0 8px">退款与应收调整记录 (共 {{ order.refunds.length }} 笔)</h4>
          <el-table :data="order.refunds" size="small" border>
            <el-table-column prop="refund_no" label="退款单号" min-width="150" class-name="mono" />
            <el-table-column label="金额" width="105" align="right">
              <template #default="{ row }">{{ formatMoney(row.refund_amount) }}</template>
            </el-table-column>
            <el-table-column label="方式" width="110">
              <template #default="{ row }">{{ formatPayMethod(row.refund_method) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="85">
              <template #default="{ row }">
                <el-tag :type="REFUND_STATUS_MAP[row.status]?.type || 'info'" size="small">
                  {{ REFUND_STATUS_MAP[row.status]?.label || row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip>
              <template #default="{ row }">{{ row.remark || "-" }}</template>
            </el-table-column>
          </el-table>
        </template>
      </template>
    </div>

    <LogisticsTraceDrawer
      v-model="traceDrawerVisible"
      :delivery-id="activeTraceDeliveryId"
      @refreshed="notifyTrackingUpdated"
      @signed="notifyTrackingUpdated"
    />

    <DeliveryTrackingDialog
      v-model="trackingDialogVisible"
      :delivery="trackingDialogTarget"
      @success="notifyTrackingUpdated"
    />
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import DeliveryItemsTable from "@/components/DeliveryItemsTable.vue";
import DeliveryTrackingDialog, {
  type DeliveryTrackingTarget,
} from "@/components/DeliveryTrackingDialog.vue";
import LogisticsTraceDrawer from "@/components/LogisticsTraceDrawer.vue";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { DeliveryNote, OrderInfo } from "@/types/api";
import {
  COST_SOURCE_LABEL,
  DELIVERY_STATUS_MAP,
  formatDateTime,
  formatMoney,
  formatPayMethod,
  getLogisticsTransitStateMeta,
  ORDER_LINE_TYPE_MAP,
  ORDER_STATUS_MAP,
  REFUND_STATUS_MAP,
} from "@/utils/format";
import { formatQtyNumber } from "@/utils/unit";

const props = defineProps<{
  modelValue: boolean;
  order: OrderInfo | null;
  loading?: boolean;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "edit", order: OrderInfo): void;
  (e: "ship", order: OrderInfo): void;
  (e: "tracking-updated", orderId?: number): void;
}>();

const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();

const traceDrawerVisible = ref(false);
const activeTraceDeliveryId = ref<number | null>(null);
const trackingDialogVisible = ref(false);
const trackingDialogTarget = ref<DeliveryTrackingTarget | null>(null);

const canEditTracking = computed(
  () =>
    authStore.hasPerm("fulfillment:ship") &&
    Boolean(props.order) &&
    props.order?.order_status !== "CANCELLED",
);

function openTraceDrawer(deliveryId: number) {
  activeTraceDeliveryId.value = deliveryId;
  traceDrawerVisible.value = true;
}

function openTrackingDialog(dn: DeliveryNote) {
  trackingDialogTarget.value = {
    id: dn.id,
    delivery_no: dn.delivery_no,
    logistics_company: dn.logistics_company,
    tracking_no: dn.tracking_no,
  };
  trackingDialogVisible.value = true;
}

function notifyTrackingUpdated() {
  emit("tracking-updated", props.order?.id);
}

function goLinkedContract(contractId: number) {
  emit("update:modelValue", false);
  router.push({ path: "/contracts", query: { contract_id: String(contractId), direction: "SALES" } });
}

function goCreateContractFromOrder(order: OrderInfo) {
  emit("update:modelValue", false);
  router.push({
    path: "/contracts/editor",
    query: { direction: "SALES", source_order_id: String(order.id) },
  });
}
</script>

<style scoped>
.delivery-batch-card {
  padding: 12px;
  margin-bottom: 12px;
  border: 1px solid var(--xc-border);
  border-radius: 8px;
  background: var(--xc-card-bg);
}

.delivery-batch-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}

.delivery-batch-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.delivery-batch-no {
  font-weight: 600;
  color: var(--xc-text);
}

.delivery-batch-source {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.delivery-batch-badges {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.delivery-sign-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 8px;
  border: 1px solid color-mix(in srgb, var(--xc-positive) 45%, transparent);
  border-radius: 4px;
  background: color-mix(in srgb, var(--xc-positive) 14%, transparent);
  color: var(--xc-positive);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.5;
}

.delivery-batch-meta-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 8px;
}

.delivery-batch-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  font-size: 12px;
  color: var(--xc-text-secondary);
}

.delivery-batch-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
}

.delivery-route-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  padding: 8px 12px;
  margin-bottom: 8px;
  border: 1px solid var(--xc-border);
  border-radius: 6px;
  background: var(--xc-surface-muted);
  text-align: left;
  cursor: pointer;
}

.delivery-route-strip:hover {
  border-color: var(--xc-primary);
}

.delivery-route-strip-main {
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  line-height: 1.45;
}

.delivery-route-strip-text {
  color: var(--xc-text);
}

.delivery-route-strip-text.is-empty {
  color: var(--xc-text-muted);
}

.delivery-route-strip-error {
  color: var(--xc-warning);
}

.delivery-route-strip-time {
  flex: 0 0 auto;
  color: var(--xc-text-muted);
  font-size: 11.5px;
}

@media (max-width: 600px) {
  .delivery-route-strip {
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
  }

  .delivery-route-strip-main {
    width: 100%;
    white-space: normal;
  }
}
</style>
