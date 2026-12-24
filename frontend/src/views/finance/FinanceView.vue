<template>
  <div class="page-card">
    <el-tabs v-model="activeTab" @tab-change="onTabChange">
      <!-- Payments -->
      <el-tab-pane v-if="canReadFinance" label="收款流水" name="payments">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="payKeyword"
              placeholder="搜索支付流水号 / 第三方单号"
              clearable
              style="width: 240px"
              @keyup.enter="searchPayments"
            />
            <el-button @click="searchPayments">查询</el-button>
            <el-button v-if="payKeyword" link type="info" @click="payKeyword = ''; searchPayments()">重置</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'finance:write'" type="primary" icon="Plus" @click="openPayDialog">登记收款</el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="finance.payment"
          :data="payments"
          v-loading="payLoading"
          stripe
          size="small"
          empty-text="暂无收款记录"
        >
          <el-table-column prop="pay_no" label="支付流水号" min-width="155" class-name="mono" />
          <el-table-column label="关联订单" min-width="195" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="mono">{{ row.order_no || `#${row.order_id}` }}</span>
              <span v-if="row.customer_name" style="margin-left: 6px; font-size: 12px; color: var(--xc-text-muted)">
                {{ row.customer_name }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="收款金额" width="115" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.pay_amount) }}</template>
          </el-table-column>
          <el-table-column label="支付方式" width="125" align="center">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ formatPayMethod(row.pay_method) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="回单 / 核销批次号" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="mono">{{ row.third_party_no || row.settle_batch_no || "-" }}</span>
            </template>
          </el-table-column>
          <el-table-column label="支付时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.pay_time || row.created_at) }}</template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
        </ConfigurableTable>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="payPage"
            v-model:page-size="payPageSize"
            :page-sizes="[20, 50, 100]"
            :total="payTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadPayments"
            @size-change="searchPayments"
          />
        </div>
      </el-tab-pane>

      <!-- Refunds -->
      <el-tab-pane v-if="canReadRefunds" label="退款流水" name="refunds">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="refundKeyword"
              placeholder="搜索退款单号"
              clearable
              style="width: 210px"
              @keyup.enter="searchRefunds"
            />
            <el-select
              v-model="refundStatusFilter"
              placeholder="全部状态"
              clearable
              style="width: 130px"
              @change="searchRefunds"
            >
              <el-option v-for="(cfg, key) in REFUND_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
            </el-select>
            <el-select
              v-model="refundKindFilter"
              placeholder="全部类型"
              clearable
              style="width: 140px"
              @change="searchRefunds"
            >
              <el-option
                v-for="opt in REFUND_KIND_FILTER_OPTIONS"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </el-select>
            <el-button @click="searchRefunds">查询</el-button>
            <el-button
              v-if="refundKeyword || refundStatusFilter || refundKindFilter"
              link
              type="info"
              @click="resetRefundFilters"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'finance:write'" type="warning" plain @click="adjustDialog = true">应收调整</el-button>
            <el-button v-perm="'finance:write'" type="primary" icon="Plus" @click="openRefundDialog">登记退款</el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="finance.refund"
          :data="refunds"
          v-loading="refundLoading"
          stripe
          size="small"
          empty-text="暂无退款记录"
        >
          <el-table-column prop="refund_no" label="退款单号" min-width="155" class-name="mono" />
          <el-table-column label="关联订单" min-width="190" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="mono">{{ row.order_no || `#${row.order_id}` }}</span>
              <span v-if="row.customer_name" style="margin-left: 6px; font-size: 12px; color: var(--xc-text-muted)">
                {{ row.customer_name }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="关联退货单" min-width="145" class-name="mono">
            <template #default="{ row }">{{ row.return_no || (row.return_id ? `#${row.return_id}` : "-") }}</template>
          </el-table-column>
          <el-table-column label="退款金额" width="110" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.refund_amount) }}</template>
          </el-table-column>
          <el-table-column label="退款方式" width="125" align="center">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="(row.refund_method || '').toLowerCase() === 'credit_memo' ? 'warning' : 'info'"
              >
                {{ formatPayMethod(row.refund_method) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="类型" width="100" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="REFUND_KIND_MAP[row.refund_kind || '']?.type || 'info'">
                {{ REFUND_KIND_MAP[row.refund_kind || ""]?.label || (row.refund_kind ? row.refund_kind : "其他") }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90" align="center">
            <template #default="{ row }">
              <el-tag :type="REFUND_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ REFUND_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="退款流水号" min-width="135" class-name="mono" show-overflow-tooltip>
            <template #default="{ row }">{{ row.third_party_no || "-" }}</template>
          </el-table-column>
          <el-table-column label="申请 / 完成时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.refund_time || row.created_at) }}</template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
          <el-table-column label="审批" width="130" fixed="right" align="center">
            <template #default="{ row }">
              <RefundApprovalActions :refund="row" @done="onRefundMutated" />
            </template>
          </el-table-column>
        </ConfigurableTable>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="refundPage"
            v-model:page-size="refundPageSize"
            :page-sizes="[20, 50, 100]"
            :total="refundTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadRefunds"
            @size-change="searchRefunds"
          />
        </div>
      </el-tab-pane>

      <!-- Brush Costs -->
      <el-tab-pane v-if="canReadFinance" label="刷单费用结算" name="brush">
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
            <el-button v-perm="'finance:write'" type="primary" icon="Plus" @click="openBrushDialog">
              录入刷单费用
            </el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="finance.brush-cost"
          :data="brushCosts"
          v-loading="brushLoading"
          stripe
          size="small"
          empty-text="暂无刷单费用记录"
        >
          <el-table-column label="关联订单" min-width="190" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="mono">{{ row.order_no || `#${row.order_id}` }}</span>
              <span v-if="row.customer_name" style="margin-left: 6px; font-size: 12px; color: var(--xc-text-muted)">
                {{ row.customer_name }}
              </span>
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
          <el-table-column label="结算状态" width="95" align="center">
            <template #default="{ row }">
              <el-tag :type="row.pay_status === 1 ? 'success' : 'warning'" size="small">
                {{ row.pay_status === 1 ? "已结算" : "未结算" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="结算时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.settled_time) }}</template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
          <el-table-column v-if="canWriteFinance" label="操作" width="100" fixed="right" align="center">
            <template #default="{ row }">
              <el-button
                v-if="row.pay_status === 0"
                link
                type="primary"
                size="small"
                :loading="actionLock.isBusy(`brush-${row.id}`)"
                @click="settleBrush(row.id)"
              >
                确认结算
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="brushPage"
            v-model:page-size="brushPageSize"
            :page-sizes="[20, 50, 100]"
            :total="brushTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadBrushCosts"
            @size-change="searchBrushCosts"
          />
        </div>
      </el-tab-pane>

      <!-- Monthly Statements -->
      <el-tab-pane v-if="canViewStatements" label="月结对账与核销" name="statements" lazy>
        <MonthlyStatementPane ref="statementPaneRef" @settled="onStatementSettled" />
      </el-tab-pane>
    </el-tabs>

    <!-- Record Payment Dialog -->
    <el-dialog v-model="payDialog" title="登记订单收款" width="520px" @closed="onPayDialogClosed">
      <el-alert
        v-if="payIdem.conflictNotice.value"
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
        :title="payIdem.conflictNotice.value"
      />
      <el-form ref="payFormRef" :model="payForm" :rules="payRules" label-width="95px">
        <el-form-item label="选择订单" prop="order_id">
          <el-select
            v-model="payForm.order_id"
            filterable
            remote
            reserve-keyword
            :remote-method="(q: string) => debouncedOrderSearch.trigger(q, false)"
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
        <el-form-item v-if="payOrderBalanceHint" label="订单收款进度">
          <span style="font-size: 12px; color: var(--xc-text-muted)">{{ payOrderBalanceHint }}</span>
        </el-form-item>
        <el-form-item label="收款金额" prop="pay_amount">
          <el-input-number v-model="payForm.pay_amount" :min="0.01" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="支付方式" prop="pay_method">
          <el-select v-model="payForm.pay_method" style="width: 100%">
            <el-option v-for="m in PAY_METHOD_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="第三方流水号">
          <el-input v-model="payForm.third_party_no" maxlength="64" placeholder="选填，银行回单号 / 支付宝微信单号（防重复收款）" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="payForm.remark" maxlength="255" placeholder="选填，如打款人、收款说明等" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="payDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingPay" @click="submitPayment">确认收款</el-button>
      </template>
    </el-dialog>

    <!-- Record Refund Dialog -->
    <el-dialog v-model="refundDialog" title="登记订单现金退款" width="520px" @closed="onRefundDialogClosed">
      <el-alert
        v-if="refundIdem.conflictNotice.value"
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
        :title="refundIdem.conflictNotice.value"
      />
      <el-form ref="refundFormRef" :model="refundForm" :rules="refundRules" label-width="95px">
        <el-form-item label="选择订单" prop="order_id">
          <el-select
            v-model="refundForm.order_id"
            filterable
            remote
            reserve-keyword
            :remote-method="(q: string) => debouncedOrderSearch.trigger(q, false)"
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
        <el-form-item v-if="refundOrderBalanceHint" label="可退余额提示">
          <span
            style="font-size: 12px"
            :style="{ color: refundMaxCash <= 0 ? 'var(--xc-negative)' : 'var(--xc-text-muted)' }"
          >
            {{ refundOrderBalanceHint }}
          </span>
        </el-form-item>
        <el-alert
          v-if="refundForm.order_id && !loadingOrderReturns && refundMaxCash <= 0"
          type="warning"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          title="该订单当前无可退现金余额（未收现或已全额退现）；如需减免月结/未收赊销请使用「应收调整」。"
        />
        <el-form-item label="关联退货单">
          <el-select
            v-model="refundForm.return_id"
            clearable
            filterable
            :loading="loadingOrderReturns"
            placeholder="选填（纯退款可留空）"
            style="width: 100%"
          >
            <el-option
              v-for="ret in orderReturnOptions"
              :key="ret.id"
              :label="`${ret.return_no}${ret.return_reason ? ` · ${ret.return_reason}` : ''}`"
              :value="ret.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="退款金额" prop="refund_amount">
          <el-input-number
            v-model="refundForm.refund_amount"
            :min="0.01"
            :max="refundMaxCash > 0 ? refundMaxCash : undefined"
            :disabled="Boolean(refundForm.order_id && !loadingOrderReturns && refundMaxCash <= 0)"
            :precision="2"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="退款性质">
          <el-select v-model="refundForm.refund_kind" clearable placeholder="按退货单自动判断" style="width: 100%">
            <el-option v-for="opt in REFUND_KIND_FORM_OPTIONS" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="退款方式">
          <el-select v-model="refundForm.refund_method" style="width: 100%">
            <el-option v-for="m in PAY_METHOD_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="退款流水号">
          <el-input v-model="refundForm.third_party_no" maxlength="64" placeholder="选填，原路退回/银行退款回单号（防重复退款）" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="refundForm.remark" maxlength="255" placeholder="选填，退款原因或账户说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="refundDialog = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submittingRefund"
          :disabled="Boolean(refundForm.order_id && !loadingOrderReturns && refundMaxCash <= 0)"
          @click="submitRefund"
        >
          确认退款
        </el-button>
      </template>
    </el-dialog>

    <ReceivableAdjustDialog v-model="adjustDialog" @saved="onRefundMutated" />

    <!-- Brush Cost Dialog -->
    <el-dialog v-model="brushDialog" title="录入刷单费用" width="520px" @closed="brushFormRef?.clearValidate()">
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
        title="录入刷单费用后，对应订单将自动标记为刷单并排除出经营净业绩统计"
      />
      <el-form ref="brushFormRef" :model="brushForm" :rules="brushRules" label-width="95px">
        <el-form-item label="关联订单" prop="order_id">
          <el-select
            v-model="brushForm.order_id"
            filterable
            remote
            reserve-keyword
            :remote-method="(q: string) => debouncedOrderSearch.trigger(q, true)"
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
        <el-form-item label="备注">
          <el-input v-model="brushForm.remark" maxlength="255" placeholder="选填，刷单渠道或结算说明" />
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
import { computed, onMounted, reactive, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { orderApi } from "@/api/order";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { BrushOrderCost, OrderInfo, OrderPayment, Refund, SalesReturnNote } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  formatDateTime,
  formatMoney,
  formatPayMethod,
  PAY_METHOD_OPTIONS,
  REFUND_KIND_FORM_OPTIONS,
  REFUND_KIND_MAP,
  REFUND_STATUS_MAP,
} from "@/utils/format";
import MonthlyStatementPane from "@/views/finance/MonthlyStatementPane.vue";
import ReceivableAdjustDialog from "./ReceivableAdjustDialog.vue";
import RefundApprovalActions from "./RefundApprovalActions.vue";

const REFUND_KIND_FILTER_OPTIONS = Object.entries(REFUND_KIND_MAP).map(([value, m]) => ({
  value,
  label: m.label,
}));

const appStore = useAppStore();
const authStore = useAuthStore();
const actionLock = useActionLock();
const payLoader = useLatestAsync();
const refundLoader = useLatestAsync();
const brushLoader = useLatestAsync();
const orderSearchLoader = useLatestAsync();
const payDetailLoader = useLatestAsync();
const refundDetailLoader = useLatestAsync();
const payIdem = useIdempotencyToken("order_payment");
const refundIdem = useIdempotencyToken("order_refund");

const canReadFinance = computed(() => authStore.hasAnyPerm(["finance:read", "finance:write"]));
const canWriteFinance = computed(() => authStore.hasPerm("finance:write"));
const canReadRefunds = computed(
  () => canReadFinance.value || authStore.hasPerm("finance:approve"),
);
const canViewStatements = computed(
  () => canReadFinance.value && authStore.isCompanyScope,
);

const activeTab = ref<string>(canReadFinance.value ? "payments" : "refunds");
const loadedTabs = reactive({ payments: false, refunds: false, brush: false });
const statementPaneRef = ref<{ reload: () => Promise<void> } | null>(null);

watch(
  [canReadFinance, canReadRefunds],
  () => {
    if (activeTab.value === "payments" && !canReadFinance.value && canReadRefunds.value) {
      activeTab.value = "refunds";
    }
  },
  { immediate: true },
);

const orderOptions = ref<OrderInfo[]>([]);
const brushOrderOptions = ref<OrderInfo[]>([]);
const searchingOrders = ref(false);
const orderReturnOptions = ref<SalesReturnNote[]>([]);
const loadingOrderReturns = ref(false);
const payOrderBalanceHint = ref("");
const refundOrderBalanceHint = ref("");
const refundMaxCash = ref(0);

const payLoading = ref(false);
const payKeyword = ref("");
const payPage = ref(1);
const payPageSize = ref(20);
const payTotal = ref(0);
const payments = ref<OrderPayment[]>([]);

const refundLoading = ref(false);
const refundKeyword = ref("");
const refundStatusFilter = ref<string | undefined>(undefined);
const refundKindFilter = ref<string | undefined>(undefined);
const refundPage = ref(1);
const refundPageSize = ref(20);
const refundTotal = ref(0);
const refunds = ref<Refund[]>([]);
const adjustDialog = ref(false);

const brushLoading = ref(false);
const brushStatusFilter = ref<number | undefined>(undefined);
const brushPage = ref(1);
const brushPageSize = ref(20);
const brushTotal = ref(0);
const brushCosts = ref<BrushOrderCost[]>([]);

const payDialog = ref(false);
const payFormRef = ref<FormInstance>();
const submittingPay = ref(false);
const refundDialog = ref(false);
const refundFormRef = ref<FormInstance>();
const submittingRefund = ref(false);
const brushDialog = ref(false);
const brushFormRef = ref<FormInstance>();
const submittingBrush = ref(false);

const payForm = reactive({
  order_id: undefined as number | undefined,
  pay_amount: 0,
  pay_method: "BANK",
  third_party_no: "",
  remark: "",
});
const refundForm = reactive({
  order_id: undefined as number | undefined,
  return_id: undefined as number | undefined,
  refund_amount: 0,
  refund_method: "BANK",
  refund_kind: "",
  third_party_no: "",
  remark: "",
});
const brushForm = reactive({
  order_id: undefined as number | undefined,
  principal_amount: 0,
  commission_amount: 0,
  shipping_cost: 0,
  remark: "",
});

const payRules: FormRules = {
  order_id: [{ required: true, message: "请选择关联订单", trigger: "change" }],
  pay_amount: [{ required: true, type: "number", min: 0.01, message: "收款金额必须大于 0", trigger: "change" }],
  pay_method: [{ required: true, message: "请选择支付方式", trigger: "change" }],
};
const refundRules: FormRules = {
  order_id: [{ required: true, message: "请选择关联订单", trigger: "change" }],
  refund_amount: [{ required: true, type: "number", min: 0.01, message: "退款金额必须大于 0", trigger: "change" }],
};
const brushRules: FormRules = {
  order_id: [{ required: true, message: "请选择关联订单", trigger: "change" }],
};

async function searchOrderOptions(keyword: string, includeBrush: boolean) {
  searchingOrders.value = true;
  const { seq, signal } = orderSearchLoader.next();
  try {
    const res = await orderApi.list(
      {
        page: 1,
        page_size: 50,
        keyword: keyword.trim() || undefined,
        include_brush: includeBrush,
      },
      { silent: true, signal },
    );
    if (!orderSearchLoader.isLatest(seq)) return;
    const valid = res.items.filter((o) => o.order_status !== "CANCELLED");
    if (includeBrush) {
      brushOrderOptions.value = valid;
    } else {
      orderOptions.value = valid.filter((o) => o.order_type !== "BRUSH");
    }
  } catch {
    // Aborted or ignored
  } finally {
    if (orderSearchLoader.isLatest(seq)) searchingOrders.value = false;
  }
}

const debouncedOrderSearch = useDebouncedFn((q: string, includeBrush: boolean) => {
  searchOrderOptions(q, includeBrush);
}, 260);

async function loadPayments() {
  if (!canReadFinance.value) return;
  payLoading.value = true;
  const { seq, signal } = payLoader.next();
  try {
    const res = await orderApi.listPayments(
      {
        page: payPage.value,
        page_size: payPageSize.value,
        keyword: payKeyword.value.trim() || undefined,
      },
      { signal },
    );
    if (!payLoader.isLatest(seq)) return;
    payments.value = res.items;
    payTotal.value = res.pagination.total;
    loadedTabs.payments = true;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (payLoader.isLatest(seq)) payLoading.value = false;
  }
}

async function loadRefunds() {
  if (!canReadRefunds.value) return;
  refundLoading.value = true;
  const { seq, signal } = refundLoader.next();
  try {
    const res = await orderApi.listRefunds(
      {
        page: refundPage.value,
        page_size: refundPageSize.value,
        keyword: refundKeyword.value.trim() || undefined,
        status: refundStatusFilter.value || undefined,
        refund_kind: refundKindFilter.value || undefined,
      },
      { signal },
    );
    if (!refundLoader.isLatest(seq)) return;
    refunds.value = res.items;
    refundTotal.value = res.pagination.total;
    loadedTabs.refunds = true;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (refundLoader.isLatest(seq)) refundLoading.value = false;
  }
}

async function loadBrushCosts() {
  if (!canReadFinance.value) return;
  brushLoading.value = true;
  const { seq, signal } = brushLoader.next();
  try {
    const res = await orderApi.listBrushCosts(
      {
        page: brushPage.value,
        page_size: brushPageSize.value,
        pay_status: brushStatusFilter.value,
      },
      { signal },
    );
    if (!brushLoader.isLatest(seq)) return;
    brushCosts.value = res.items;
    brushTotal.value = res.pagination.total;
    loadedTabs.brush = true;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (brushLoader.isLatest(seq)) brushLoading.value = false;
  }
}

function onTabChange(name: string | number) {
  if (name === "payments" && !loadedTabs.payments) loadPayments();
  else if (name === "refunds" && !loadedTabs.refunds) loadRefunds();
  else if (name === "brush" && !loadedTabs.brush) loadBrushCosts();
}

function searchPayments() {
  payPage.value = 1;
  loadPayments();
}
function searchRefunds() {
  refundPage.value = 1;
  loadRefunds();
}
function resetRefundFilters() {
  refundKeyword.value = "";
  refundStatusFilter.value = undefined;
  refundKindFilter.value = undefined;
  searchRefunds();
}
function searchBrushCosts() {
  brushPage.value = 1;
  loadBrushCosts();
}

async function onRefundMutated() {
  await Promise.all([
    loadRefunds(),
    canViewStatements.value ? statementPaneRef.value?.reload() : Promise.resolve(),
  ]);
}

function onStatementSettled() {
  if (loadedTabs.payments) loadPayments();
}

function openPayDialog() {
  payIdem.reset("order_payment");
  payIdem.prefetch();
  payForm.order_id = undefined;
  payForm.pay_amount = 0;
  payForm.pay_method = "BANK";
  payForm.third_party_no = "";
  payForm.remark = "";
  payOrderBalanceHint.value = "";
  payDialog.value = true;
  searchOrderOptions("", false);
}

function onPayDialogClosed() {
  payDetailLoader.cancel();
  payIdem.reset("order_payment");
  payFormRef.value?.clearValidate();
}

async function onPayOrderChange(orderId: number | undefined) {
  payDetailLoader.cancel();
  payOrderBalanceHint.value = "";
  if (!orderId) return;
  const { seq, signal } = payDetailLoader.next();
  try {
    const detail = await orderApi.get(orderId, { silent: true, signal });
    if (!payDetailLoader.isLatest(seq)) return;
    const receivable = Number(detail.receivable_amount ?? detail.pay_amount ?? 0);
    const netPaid = Number(detail.net_paid_amount ?? 0);
    const unpaid = Number(detail.unpaid_amount ?? 0);
    payOrderBalanceHint.value = `订单应收 ${formatMoney(receivable)} · 已净收 ${formatMoney(netPaid)} · 剩余待收 ${formatMoney(unpaid)}`;
    payForm.pay_amount = unpaid > 0 ? unpaid : Number(detail.pay_amount || 0);
  } catch {
    // Handled silently
  }
}

function openRefundDialog() {
  refundIdem.reset("order_refund");
  refundIdem.prefetch();
  refundForm.order_id = undefined;
  refundForm.return_id = undefined;
  refundForm.refund_amount = 0;
  refundForm.refund_method = "BANK";
  refundForm.refund_kind = "";
  refundForm.third_party_no = "";
  refundForm.remark = "";
  orderReturnOptions.value = [];
  refundOrderBalanceHint.value = "";
  refundMaxCash.value = 0;
  refundDialog.value = true;
  searchOrderOptions("", false);
}

function onRefundDialogClosed() {
  refundDetailLoader.cancel();
  refundIdem.reset("order_refund");
  refundFormRef.value?.clearValidate();
}

async function onRefundOrderChange(orderId: number | undefined) {
  refundDetailLoader.cancel();
  refundForm.return_id = undefined;
  orderReturnOptions.value = [];
  refundOrderBalanceHint.value = "";
  refundMaxCash.value = 0;
  if (!orderId) return;
  loadingOrderReturns.value = true;
  const { seq, signal } = refundDetailLoader.next();
  try {
    const [detail, retRes] = await Promise.all([
      orderApi.get(orderId, { silent: true, signal }).catch(() => null),
      fulfillmentApi.listReturns({ order_id: orderId, page: 1, page_size: 100 }, { silent: true, signal }).catch(() => null),
    ]);
    if (!refundDetailLoader.isLatest(seq)) return;
    if (retRes) {
      orderReturnOptions.value = (retRes.items || []).filter(
        (r) => r.status !== "REJECTED" && r.status !== "REFUNDED",
      );
    }
    if (detail) {
      const cashPaid = Number(detail.cash_paid_amount ?? 0);
      const cashRefunded = Number(detail.cash_refunded_amount ?? 0);
      const refundable = Math.max(Number(detail.cash_refundable_amount ?? 0), 0);
      refundMaxCash.value = refundable;
      refundOrderBalanceHint.value = `实收现金 ${formatMoney(cashPaid)} · 已退现金 ${formatMoney(cashRefunded)} · 剩余可退现金 ${formatMoney(refundable)}`;
      refundForm.refund_amount = refundable > 0 ? refundable : 0;
    }
  } finally {
    if (refundDetailLoader.isLatest(seq)) loadingOrderReturns.value = false;
  }
}

function openBrushDialog() {
  brushForm.order_id = undefined;
  brushForm.principal_amount = 0;
  brushForm.commission_amount = 0;
  brushForm.shipping_cost = 0;
  brushForm.remark = "";
  brushDialog.value = true;
  searchOrderOptions("", true);
}

async function submitPayment() {
  const valid = await payFormRef.value?.validate().catch(() => false);
  if (!valid || !payForm.order_id) return;
  submittingPay.value = true;
  try {
    const key = await payIdem.ensure("order_payment").catch(() => "");
    await orderApi.createPayment({
      order_id: payForm.order_id,
      pay_amount: payForm.pay_amount,
      pay_method: payForm.pay_method,
      third_party_no: payForm.third_party_no.trim(),
      idempotency_key: key || undefined,
      remark: payForm.remark.trim(),
    });
    payIdem.reset("order_payment");
    payDialog.value = false;
    ElMessage.success("收款已登记");
    await Promise.all([
      loadPayments(),
      canViewStatements.value ? statementPaneRef.value?.reload() : Promise.resolve(),
    ]);
  } catch (err) {
    payIdem.handleSubmitError(err);
  } finally {
    submittingPay.value = false;
  }
}

async function submitRefund() {
  const valid = await refundFormRef.value?.validate().catch(() => false);
  if (!valid || !refundForm.order_id) return;
  if (refundMaxCash.value <= 0) {
    ElMessage.warning("该订单无可退现金余额，如需冲减未收赊销请使用「应收调整」");
    return;
  }
  if (refundForm.refund_amount > refundMaxCash.value + 0.0001) {
    ElMessage.warning(`现金退款不能超过剩余可退现金 ${formatMoney(refundMaxCash.value)}`);
    return;
  }
  submittingRefund.value = true;
  try {
    const key = await refundIdem.ensure("order_refund").catch(() => "");
    const res = await orderApi.createRefund({
      order_id: refundForm.order_id,
      ...(refundForm.return_id ? { return_id: refundForm.return_id } : {}),
      refund_amount: refundForm.refund_amount,
      refund_method: refundForm.refund_method,
      ...(refundForm.refund_kind ? { refund_kind: refundForm.refund_kind } : {}),
      third_party_no: refundForm.third_party_no.trim(),
      idempotency_key: key || undefined,
      remark: refundForm.remark.trim(),
    });
    refundIdem.reset("order_refund");
    refundDialog.value = false;
    if (res.status === "PENDING") {
      ElMessage.warning("退款金额达到审批阈值，已提交待审批（审批通过后正式入账）");
    } else {
      ElMessage.success("退款已登记并入账");
    }
    await onRefundMutated();
  } catch (err) {
    refundIdem.handleSubmitError(err);
  } finally {
    submittingRefund.value = false;
  }
}

async function submitBrush() {
  const valid = await brushFormRef.value?.validate().catch(() => false);
  if (!valid || !brushForm.order_id) return;
  submittingBrush.value = true;
  try {
    await orderApi.createBrushCost({
      order_id: brushForm.order_id,
      principal_amount: brushForm.principal_amount,
      commission_amount: brushForm.commission_amount,
      shipping_cost: brushForm.shipping_cost,
      remark: brushForm.remark.trim(),
    });
    brushDialog.value = false;
    ElMessage.success("刷单费用已录入");
    await loadBrushCosts();
  } catch {
    // Handled by interceptor
  } finally {
    submittingBrush.value = false;
  }
}

async function settleBrush(id: number) {
  await actionLock.runLocked(`brush-${id}`, async () => {
    if (!(await confirmAction("确认将该笔刷单费用标记为已结算？", "确认结算"))) return;
    try {
      await orderApi.settleBrushCost(id);
      ElMessage.success("已标记结算");
      await loadBrushCosts();
    } catch {
      // Handled by interceptor
    }
  });
}

onMounted(() => {
  // Lazy-load only the active initial tab
  onTabChange(activeTab.value);
});
</script>
