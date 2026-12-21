<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Payments -->
      <el-tab-pane label="收款流水" name="payments">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="payKeyword"
              placeholder="搜索支付流水号"
              clearable
              style="width: 220px"
              @keyup.enter="searchPayments"
            />
            <el-button @click="searchPayments">查询</el-button>
            <el-button v-if="payKeyword" link type="info" @click="payKeyword = ''; searchPayments()">重置</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'finance:write'" type="primary" icon="Plus" @click="openPayDialog">登记收款</el-button>
          </div>
        </div>
        <el-table :data="payments" v-loading="payLoading" stripe size="small" empty-text="暂无收款记录">
          <el-table-column prop="pay_no" label="支付流水号" min-width="155" class-name="mono" />
          <el-table-column label="关联订单" min-width="190" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="mono">{{ orderNoLabel(row.order_id) }}</span>
              <span v-if="orderCustomerLabel(row.order_id)" style="margin-left: 6px; font-size: 12px; color: var(--xc-text-muted)">
                {{ orderCustomerLabel(row.order_id) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="收款金额" width="115" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.pay_amount) }}</template>
          </el-table-column>
          <el-table-column label="支付方式" width="130">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ formatPayMethod(row.pay_method) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="支付时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.pay_time) }}</template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="payPage"
            :page-size="20"
            :total="payTotal"
            layout="total, prev, pager, next"
            @current-change="loadPayments"
          />
        </div>
      </el-tab-pane>

      <!-- Refunds -->
      <el-tab-pane label="退款流水" name="refunds">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="refundKeyword"
              placeholder="搜索退款单号"
              clearable
              style="width: 220px"
              @keyup.enter="searchRefunds"
            />
            <el-button @click="searchRefunds">查询</el-button>
            <el-button v-if="refundKeyword" link type="info" @click="refundKeyword = ''; searchRefunds()">重置</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'finance:write'" type="primary" icon="Plus" @click="openRefundDialog">登记退款</el-button>
          </div>
        </div>
        <el-table :data="refunds" v-loading="refundLoading" stripe size="small" empty-text="暂无退款记录">
          <el-table-column prop="refund_no" label="退款单号" min-width="155" class-name="mono" />
          <el-table-column label="关联订单" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="mono">{{ orderNoLabel(row.order_id) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="关联退货单" min-width="150" class-name="mono">
            <template #default="{ row }">{{ returnNoLabel(row.return_id) }}</template>
          </el-table-column>
          <el-table-column label="退款金额" width="115" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.refund_amount) }}</template>
          </el-table-column>
          <el-table-column label="退款方式" width="130">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="(row.refund_method || '').toLowerCase() === 'credit_memo' ? 'warning' : 'info'"
              >
                {{ formatPayMethod(row.refund_method) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="REFUND_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ REFUND_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="完成时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.refund_time) }}</template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="refundPage"
            :page-size="20"
            :total="refundTotal"
            layout="total, prev, pager, next"
            @current-change="loadRefunds"
          />
        </div>
      </el-tab-pane>

      <!-- Brush Costs -->
      <el-tab-pane label="刷单费用结算" name="brush">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-select
              v-model="brushStatusFilter"
              placeholder="全部结算状态"
              clearable
              style="width: 150px"
              @change="searchBrushCosts"
            >
              <el-option label="未结算" :value="0" />
              <el-option label="已结算" :value="1" />
            </el-select>
            <el-button @click="searchBrushCosts">查询</el-button>
            <el-button
              v-if="brushStatusFilter !== undefined"
              link
              type="info"
              @click="brushStatusFilter = undefined; searchBrushCosts()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'finance:write'" type="primary" icon="Plus" @click="openBrushDialog">录入刷单费用</el-button>
          </div>
        </div>
        <el-table :data="brushCosts" v-loading="brushLoading" stripe size="small" empty-text="暂无刷单费用记录">
          <el-table-column label="关联订单" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="mono">{{ orderNoLabel(row.order_id) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="垫付本金" width="110" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.principal_amount) }}</template>
          </el-table-column>
          <el-table-column label="佣金" width="100" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.commission_amount) }}</template>
          </el-table-column>
          <el-table-column label="空包费" width="100" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.shipping_cost) }}</template>
          </el-table-column>
          <el-table-column label="总费用" width="115" align="right" class-name="tabular">
            <template #default="{ row }">
              <strong>{{ formatMoney(row.total_cost) }}</strong>
            </template>
          </el-table-column>
          <el-table-column label="结算状态" width="95">
            <template #default="{ row }">
              <el-tag :type="row.pay_status === 1 ? 'success' : 'warning'" size="small">
                {{ row.pay_status === 1 ? "已结算" : "未结算" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="95" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.pay_status === 0" v-perm="'finance:write'" link type="primary" size="small" @click="settleBrush(row.id)">
                确认结算
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="brushPage"
            :page-size="20"
            :total="brushTotal"
            layout="total, prev, pager, next"
            @current-change="loadBrushCosts"
          />
        </div>
      </el-tab-pane>

      <!-- Monthly Statements -->
      <el-tab-pane label="月结对账与核销" name="statements" lazy>
        <MonthlyStatementPane @settled="loadPayments" />
      </el-tab-pane>
    </el-tabs>

    <!-- Record Payment Dialog -->
    <el-dialog v-model="payDialog" title="登记订单收款" width="520px">
      <el-form :model="payForm" label-width="95px">
        <el-form-item label="选择订单" required>
          <el-select
            v-model="payForm.order_id"
            filterable
            remote
            reserve-keyword
            :remote-method="(q: string) => searchOrderOptions(q, false)"
            :loading="searchingOrders"
            placeholder="输入订单号或客户名搜索订单"
            style="width: 100%"
            @change="onPayOrderChange"
          >
            <el-option
              v-for="o in orderOptions"
              :key="o.id"
              :label="`${o.order_no} · ${appStore.customerName(o.customer_id, o.customer_name)} · ${formatMoney(o.pay_amount)}`"
              :value="o.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="收款金额" required>
          <el-input-number v-model="payForm.pay_amount" :min="0.01" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="支付方式" required>
          <el-select v-model="payForm.pay_method" style="width: 100%">
            <el-option v-for="m in PAY_METHOD_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="第三方流水号">
          <el-input v-model="payForm.third_party_no" placeholder="选填，银行回单号 / 支付宝微信单号（防重复收款）" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="payForm.remark" placeholder="选填，如打款人、收款说明等" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="payDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingPay" @click="submitPayment">确认收款</el-button>
      </template>
    </el-dialog>

    <!-- Record Refund Dialog -->
    <el-dialog v-model="refundDialog" title="登记订单退款" width="520px">
      <el-form :model="refundForm" label-width="95px">
        <el-form-item label="选择订单" required>
          <el-select
            v-model="refundForm.order_id"
            filterable
            remote
            reserve-keyword
            :remote-method="(q: string) => searchOrderOptions(q, false)"
            :loading="searchingOrders"
            placeholder="输入订单号或客户名搜索订单"
            style="width: 100%"
            @change="onRefundOrderChange"
          >
            <el-option
              v-for="o in orderOptions"
              :key="o.id"
              :label="`${o.order_no} · ${appStore.customerName(o.customer_id, o.customer_name)} · ${formatMoney(o.pay_amount)}`"
              :value="o.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="关联退货单">
          <el-select
            v-model="refundForm.return_id"
            clearable
            filterable
            placeholder="选填（纯退款可留空）"
            style="width: 100%"
          >
            <el-option
              v-for="ret in filteredReturnsForOrder"
              :key="ret.id"
              :label="`${ret.return_no}${ret.return_reason ? ` · ${ret.return_reason}` : ''}`"
              :value="ret.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="退款金额" required>
          <el-input-number v-model="refundForm.refund_amount" :min="0.01" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="退款方式">
          <el-select v-model="refundForm.refund_method" style="width: 100%">
            <el-option v-for="m in PAY_METHOD_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="退款流水号">
          <el-input v-model="refundForm.third_party_no" placeholder="选填，原路退回/银行退款回单号（防重复退款）" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="refundForm.remark" placeholder="选填，退款原因或账户说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="refundDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingRefund" @click="submitRefund">确认退款</el-button>
      </template>
    </el-dialog>

    <!-- Brush Cost Dialog -->
    <el-dialog v-model="brushDialog" title="录入刷单费用" width="520px">
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
        title="录入刷单费用后，对应订单将自动标记为刷单并排除出经营净业绩统计"
      />
      <el-form :model="brushForm" label-width="95px">
        <el-form-item label="关联订单" required>
          <el-select
            v-model="brushForm.order_id"
            filterable
            remote
            reserve-keyword
            :remote-method="(q: string) => searchOrderOptions(q, true)"
            :loading="searchingOrders"
            placeholder="输入订单号或客户名搜索订单（含刷单）"
            style="width: 100%"
          >
            <el-option
              v-for="o in brushOrderOptions"
              :key="o.id"
              :label="`${o.order_no}${o.order_type === 'BRUSH' ? ' [刷单]' : ''} · ${appStore.customerName(o.customer_id, o.customer_name)} · ${formatMoney(o.pay_amount)}`"
              :value="o.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="垫付本金">
          <el-input-number v-model="brushForm.principal_amount" :min="0" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="刷单佣金">
          <el-input-number v-model="brushForm.commission_amount" :min="0" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="空包快递费">
          <el-input-number v-model="brushForm.shipping_cost" :min="0" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="合计总费用">
          <strong>
            {{
              formatMoney(
                Number(brushForm.principal_amount || 0) +
                  Number(brushForm.commission_amount || 0) +
                  Number(brushForm.shipping_cost || 0),
              )
            }}
          </strong>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="brushDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingBrush" @click="submitBrush">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { orderApi } from "@/api/order";
import { useAppStore } from "@/stores/app";
import MonthlyStatementPane from "@/views/finance/MonthlyStatementPane.vue";
import type { BrushOrderCost, OrderInfo, OrderPayment, Refund, SalesReturnNote } from "@/types/api";
import {
  formatDateTime,
  formatMoney,
  formatPayMethod,
  PAY_METHOD_OPTIONS,
  REFUND_STATUS_MAP,
} from "@/utils/format";
import { confirmAction } from "@/utils/confirm";
import { authApi } from "@/api/auth";

const appStore = useAppStore();
const activeTab = ref("payments");

const orderOptions = ref<OrderInfo[]>([]);
const brushOrderOptions = ref<OrderInfo[]>([]);
const searchingOrders = ref(false);
const returnOptions = ref<SalesReturnNote[]>([]);

const payLoading = ref(false);
const payKeyword = ref("");
const payPage = ref(1);
const payTotal = ref(0);
const payments = ref<OrderPayment[]>([]);

const refundLoading = ref(false);
const refundKeyword = ref("");
const refundPage = ref(1);
const refundTotal = ref(0);
const refunds = ref<Refund[]>([]);

const brushLoading = ref(false);
const brushStatusFilter = ref<number | undefined>(undefined);
const brushPage = ref(1);
const brushTotal = ref(0);
const brushCosts = ref<BrushOrderCost[]>([]);

const payDialog = ref(false);
const submittingPay = ref(false);
const refundDialog = ref(false);
const submittingRefund = ref(false);
const brushDialog = ref(false);
const submittingBrush = ref(false);

const payForm = reactive({
  order_id: undefined as number | undefined,
  pay_amount: 0,
  pay_method: "BANK",
  third_party_no: "",
  idempotency_key: "",
  remark: "",
});
const refundForm = reactive({
  order_id: undefined as number | undefined,
  return_id: undefined as number | undefined,
  refund_amount: 0,
  refund_method: "BANK",
  third_party_no: "",
  idempotency_key: "",
  remark: "",
});
const brushForm = reactive({
  order_id: undefined as number | undefined,
  principal_amount: 0,
  commission_amount: 0,
  shipping_cost: 0,
});

const orderMap = computed(() => {
  const m = new Map<number, OrderInfo>();
  orderOptions.value.forEach((o) => m.set(o.id, o));
  brushOrderOptions.value.forEach((o) => m.set(o.id, o));
  return m;
});

const returnMap = computed(() => {
  const m = new Map<number, SalesReturnNote>();
  returnOptions.value.forEach((r) => m.set(r.id, r));
  return m;
});

const filteredReturnsForOrder = computed(() => {
  if (!refundForm.order_id) return returnOptions.value;
  return returnOptions.value.filter((r) => r.order_id === refundForm.order_id);
});

function orderNoLabel(orderId: number): string {
  return orderMap.value.get(orderId)?.order_no || `订单 #${orderId}`;
}

function orderCustomerLabel(orderId: number): string {
  const o = orderMap.value.get(orderId);
  if (!o) return "";
  return appStore.customerName(o.customer_id, o.customer_name);
}

function returnNoLabel(returnId: number | null | undefined): string {
  if (!returnId) return "-";
  return returnMap.value.get(returnId)?.return_no || `退货单 #${returnId}`;
}

async function loadReferenceOptions(includeBrush = true) {
  const [ordRes, retRes] = await Promise.all([
    orderApi
      .list({ page: 1, page_size: 100, include_brush: includeBrush })
      .catch(() => ({ items: [] as OrderInfo[] })),
    fulfillmentApi.listReturns({ page: 1, page_size: 100 }).catch(() => ({ items: [] as SalesReturnNote[] })),
  ]);
  orderOptions.value = ordRes.items.filter((o) => o.order_type !== "BRUSH");
  brushOrderOptions.value = ordRes.items;
  returnOptions.value = retRes.items;
}

async function searchOrderOptions(keyword: string, includeBrush: boolean) {
  searchingOrders.value = true;
  try {
    const res = await orderApi
      .list({
        page: 1,
        page_size: 50,
        keyword: keyword.trim() || undefined,
        include_brush: includeBrush,
      })
      .catch(() => ({ items: [] as OrderInfo[] }));
    if (includeBrush) {
      brushOrderOptions.value = res.items;
    } else {
      orderOptions.value = res.items;
    }
  } finally {
    searchingOrders.value = false;
  }
}

async function loadPayments() {
  payLoading.value = true;
  try {
    const res = await orderApi.listPayments({
      page: payPage.value,
      page_size: 20,
      keyword: payKeyword.value.trim() || undefined,
    });
    payments.value = res.items;
    payTotal.value = res.pagination.total;
  } finally {
    payLoading.value = false;
  }
}

async function loadRefunds() {
  refundLoading.value = true;
  try {
    const res = await orderApi.listRefunds({
      page: refundPage.value,
      page_size: 20,
      keyword: refundKeyword.value.trim() || undefined,
    });
    refunds.value = res.items;
    refundTotal.value = res.pagination.total;
  } finally {
    refundLoading.value = false;
  }
}

async function loadBrushCosts() {
  brushLoading.value = true;
  try {
    const res = await orderApi.listBrushCosts({
      page: brushPage.value,
      page_size: 20,
      pay_status: brushStatusFilter.value,
    });
    brushCosts.value = res.items;
    brushTotal.value = res.pagination.total;
  } finally {
    brushLoading.value = false;
  }
}

function searchPayments() {
  payPage.value = 1;
  loadPayments();
}
function searchRefunds() {
  refundPage.value = 1;
  loadRefunds();
}
function searchBrushCosts() {
  brushPage.value = 1;
  loadBrushCosts();
}

async function openPayDialog() {
  await loadReferenceOptions(false);
  payForm.order_id = undefined;
  payForm.pay_amount = 0;
  payForm.pay_method = "BANK";
  payForm.third_party_no = "";
  payForm.idempotency_key = "";
  payForm.remark = "";
  payDialog.value = true;
  authApi
    .issueIdempotencyToken("order_payment")
    .then((res) => {
      payForm.idempotency_key = res.idempotency_key;
    })
    .catch(() => {});
}

function onPayOrderChange(orderId: number) {
  const o = orderMap.value.get(orderId);
  if (o && Number(o.pay_amount) > 0) {
    payForm.pay_amount = Number(o.pay_amount);
  }
}

async function openRefundDialog() {
  await loadReferenceOptions(false);
  refundForm.order_id = undefined;
  refundForm.return_id = undefined;
  refundForm.refund_amount = 0;
  refundForm.refund_method = "BANK";
  refundForm.third_party_no = "";
  refundForm.idempotency_key = "";
  refundForm.remark = "";
  refundDialog.value = true;
  authApi
    .issueIdempotencyToken("order_refund")
    .then((res) => {
      refundForm.idempotency_key = res.idempotency_key;
    })
    .catch(() => {});
}

function onRefundOrderChange(orderId: number) {
  refundForm.return_id = undefined;
  const o = orderMap.value.get(orderId);
  if (o && Number(o.pay_amount) > 0) {
    refundForm.refund_amount = Number(o.pay_amount);
  }
}

async function openBrushDialog() {
  await loadReferenceOptions(true);
  brushForm.order_id = undefined;
  brushForm.principal_amount = 0;
  brushForm.commission_amount = 0;
  brushForm.shipping_cost = 0;
  brushDialog.value = true;
}

async function submitPayment() {
  if (!payForm.order_id) {
    ElMessage.warning("请选择关联订单");
    return;
  }
  if (!payForm.pay_amount || payForm.pay_amount <= 0) {
    ElMessage.warning("收款金额必须大于 0");
    return;
  }
  submittingPay.value = true;
  try {
    if (!payForm.idempotency_key) {
      const tok = await authApi.issueIdempotencyToken("order_payment");
      payForm.idempotency_key = tok.idempotency_key;
    }
    await orderApi.createPayment({
      order_id: payForm.order_id,
      pay_amount: payForm.pay_amount,
      pay_method: payForm.pay_method,
      third_party_no: payForm.third_party_no.trim(),
      idempotency_key: payForm.idempotency_key,
      remark: payForm.remark.trim(),
    });
    payDialog.value = false;
    ElMessage.success("收款已登记");
    await loadPayments();
  } finally {
    submittingPay.value = false;
  }
}

async function submitRefund() {
  if (!refundForm.order_id) {
    ElMessage.warning("请选择关联订单");
    return;
  }
  if (!refundForm.refund_amount || refundForm.refund_amount <= 0) {
    ElMessage.warning("退款金额必须大于 0");
    return;
  }
  submittingRefund.value = true;
  try {
    if (!refundForm.idempotency_key) {
      const tok = await authApi.issueIdempotencyToken("order_refund");
      refundForm.idempotency_key = tok.idempotency_key;
    }
    await orderApi.createRefund({
      order_id: refundForm.order_id,
      ...(refundForm.return_id ? { return_id: refundForm.return_id } : {}),
      refund_amount: refundForm.refund_amount,
      refund_method: refundForm.refund_method,
      third_party_no: refundForm.third_party_no.trim(),
      idempotency_key: refundForm.idempotency_key,
      remark: refundForm.remark.trim(),
    });
    refundDialog.value = false;
    ElMessage.success("退款已登记");
    await loadRefunds();
  } finally {
    submittingRefund.value = false;
  }
}

async function submitBrush() {
  if (!brushForm.order_id) {
    ElMessage.warning("请选择关联订单");
    return;
  }
  submittingBrush.value = true;
  try {
    await orderApi.createBrushCost({
      order_id: brushForm.order_id,
      principal_amount: brushForm.principal_amount,
      commission_amount: brushForm.commission_amount,
      shipping_cost: brushForm.shipping_cost,
    });
    brushDialog.value = false;
    ElMessage.success("刷单费用已录入");
    await loadBrushCosts();
  } finally {
    submittingBrush.value = false;
  }
}

async function settleBrush(id: number) {
  if (!(await confirmAction("确认将该笔刷单费用标记为已结算？", "确认结算"))) return;
  await orderApi.settleBrushCost(id);
  ElMessage.success("已标记结算");
  await loadBrushCosts();
}

onMounted(async () => {
  await Promise.all([loadReferenceOptions(), loadPayments(), loadRefunds(), loadBrushCosts()]);
});
</script>
