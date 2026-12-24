<template>
  <div>
    <!-- KPI Strip -->
    <div class="stmt-kpi-strip">
      <div class="stmt-kpi-card">
        <span class="stmt-kpi-label">月结应收挂账总额</span>
        <strong class="stmt-kpi-value">{{ formatMoney(summary.total_unpaid) }}</strong>
      </div>
      <div class="stmt-kpi-card" :class="{ 'is-danger': Number(summary.total_overdue) > 0 }">
        <span class="stmt-kpi-label">已逾期应收金额</span>
        <strong class="stmt-kpi-value">{{ formatMoney(summary.total_overdue) }}</strong>
      </div>
      <div class="stmt-kpi-card">
        <span class="stmt-kpi-label">待结清账单 / 逾期账单</span>
        <strong class="stmt-kpi-value">
          {{ summary.open_count }} 张
          <span v-if="summary.overdue_count > 0" style="color: var(--xc-negative); font-size: 14px">
            （{{ summary.overdue_count }} 逾期）
          </span>
        </strong>
      </div>
    </div>

    <!-- Toolbar -->
    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input
          v-model="keywordFilter"
          placeholder="搜索账单号 / 备注"
          clearable
          style="width: 170px"
          @keyup.enter="searchStatements"
        />
        <el-date-picker
          v-model="periodFilter"
          type="month"
          value-format="YYYY-MM"
          placeholder="全部账期"
          clearable
          style="width: 145px"
          @change="searchStatements"
        />
        <div style="width: 220px">
          <CustomerPicker
            v-model="customerFilter"
            placeholder="筛选月结客户"
            settlement-filter="MONTHLY"
            @change="searchStatements"
          />
        </div>
        <el-select
          v-model="statusFilter"
          placeholder="全部状态"
          clearable
          style="width: 125px"
          @change="searchStatements"
        >
          <el-option v-for="(cfg, key) in STATEMENT_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
        </el-select>
        <el-checkbox v-model="overdueOnly" @change="searchStatements">仅看逾期</el-checkbox>
        <el-button @click="searchStatements">查询</el-button>
        <el-button
          v-if="keywordFilter || periodFilter || customerFilter !== undefined || statusFilter || overdueOnly"
          link
          type="info"
          @click="resetFilters"
        >
          重置
        </el-button>
      </div>
      <div class="page-toolbar-actions">
        <el-button v-perm="'finance:write'" type="primary" icon="Plus" @click="openGenerateDialog">
          一键生成月结账单
        </el-button>
      </div>
    </div>

    <!-- Statement Table -->
    <ConfigurableTable
      table-key="finance.statement"
      :data="statements"
      v-loading="loading"
      stripe
      size="small"
      :action-default-width="235"
      empty-text="暂无月结账单"
    >
      <el-table-column prop="statement_no" label="账单号" min-width="145" class-name="mono" />
      <el-table-column prop="period" label="自然月账期" width="100" class-name="mono" align="center" />
      <el-table-column label="月结客户" min-width="150" show-overflow-tooltip>
        <template #default="{ row }">{{ row.customer_name || appStore.customerName(row.customer_id) }}</template>
      </el-table-column>
      <el-table-column prop="order_count" label="订单数" width="75" align="right" class-name="tabular" />
      <el-table-column label="应收总额" width="110" align="right" class-name="tabular">
        <template #default="{ row }">{{ formatMoney(row.receivable_amount) }}</template>
      </el-table-column>
      <el-table-column label="已收金额" width="110" align="right" class-name="tabular">
        <template #default="{ row }">
          <span style="color: var(--xc-positive)">{{ formatMoney(row.paid_amount) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="待收余额" width="125" align="right" class-name="tabular">
        <template #default="{ row }">
          <strong :style="{ color: liveUnpaid(row) > 0 ? 'var(--xc-negative)' : 'var(--xc-positive)' }">
            {{ formatMoney(row.live_unpaid_amount ?? row.unpaid_amount) }}
          </strong>
          <div
            v-if="row.live_unpaid_amount != null && Math.abs(Number(row.live_unpaid_amount) - Number(row.unpaid_amount)) > 0.005"
            style="font-size: 11px; color: var(--xc-text-muted)"
          >
            账单快照 {{ formatMoney(row.unpaid_amount) }}
          </div>
        </template>
      </el-table-column>
      <el-table-column label="约定结清日" width="135">
        <template #default="{ row }">
          <span class="mono">{{ row.due_date }}</span>
          <el-tag v-if="row.is_overdue" type="danger" size="small" style="margin-left: 4px">
            逾期{{ row.overdue_days }}天
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="100" align="center">
        <template #default="{ row }">
          <el-tag :type="STATEMENT_STATUS_MAP[row.status]?.type || 'info'" size="small">
            {{ STATEMENT_STATUS_MAP[row.status]?.label || row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="235" fixed="right" align="center">
        <template #default="{ row }">
          <el-button
            v-if="Boolean(row.confirmed_at) && row.status !== 'SETTLED' && liveUnpaid(row) > 0 && authStore.hasPerm('finance:write')"
            link
            type="primary"
            size="small"
            @click="openSettleDialog(row)"
          >
            月结收款
          </el-button>
          <el-button
            v-if="(row.status === 'DRAFT' || (row.status === 'PARTIAL' && !row.confirmed_at)) && authStore.hasPerm('finance:write')"
            link
            type="warning"
            size="small"
            :loading="actionLock.isBusy(`confirm-${row.id}`)"
            @click="confirmStatement(row)"
          >
            确认对账
          </el-button>
          <el-button link type="info" size="small" @click="openDetail(row.id)">明细</el-button>
          <el-button
            link
            type="info"
            size="small"
            :loading="actionLock.isBusy(`export-${row.id}`)"
            @click="exportExcel(row)"
          >
            导出
          </el-button>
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
        @current-change="loadStatements"
        @size-change="searchStatements"
      />
    </div>

    <!-- Generate Dialog -->
    <el-dialog v-model="genDialog" title="一键生成自然月对账单" width="480px">
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
        title="系统将按自然月汇总该月所有未入账单的月结有效订单（自动扣减退款），并按客户设置的「次月结清日」计算到期日。"
      />
      <el-form :model="genForm" label-width="95px">
        <el-form-item label="账期月份" required>
          <el-date-picker
            v-model="genForm.period"
            type="month"
            value-format="YYYY-MM"
            placeholder="选择账期月份"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="指定客户">
          <CustomerPicker
            v-model="genForm.customer_id"
            placeholder="留空则为全部当月有月结订单的客户批量生成"
            settlement-filter="MONTHLY"
          />
        </el-form-item>
        <el-form-item label="账单备注">
          <el-input v-model="genForm.remark" maxlength="500" placeholder="选填，如：12月对账请于次月15日前对公转账" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="genDialog = false">取消</el-button>
        <el-button type="primary" :loading="generating" @click="submitGenerate">立即生成</el-button>
      </template>
    </el-dialog>

    <!-- FIFO Batch Settle Dialog -->
    <el-dialog
      v-model="settleDialog"
      :title="`登记月结收款（FIFO 自动核销） - ${settleTarget?.statement_no || ''}`"
      width="500px"
      @closed="onSettleClosed"
    >
      <el-alert
        v-if="settleIdem.conflictNotice.value"
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
        :title="settleIdem.conflictNotice.value"
      />
      <el-alert
        type="success"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
        title="一笔打款将按订单时间从早到晚（FIFO）自动拆分生成各笔订单的收款流水，满额订单自动标为已收款。"
      />
      <el-form :model="settleForm" label-width="95px">
        <el-form-item label="客户 / 账期">
          <strong>{{ settleTarget?.customer_name }}</strong>
          <span class="mono" style="margin-left: 8px; color: var(--xc-text-muted)">
            {{ settleTarget?.period }} · 到期 {{ settleTarget?.due_date }}
          </span>
        </el-form-item>
        <el-form-item label="实时待收余额">
          <strong style="font-size: 16px; color: var(--xc-negative)">
            {{ formatMoney(settleMaxAmount) }}
          </strong>
        </el-form-item>
        <el-form-item label="本次打款" required>
          <el-input-number
            v-model="settleForm.pay_amount"
            :min="0.01"
            :max="settleMaxAmount"
            :precision="2"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="收款方式">
          <el-select v-model="settleForm.pay_method" style="width: 100%">
            <el-option v-for="m in PAY_METHOD_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="银行流水号">
          <el-input v-model="settleForm.third_party_no" maxlength="60" placeholder="选填，对公回单号 / 流水号（最长60位）" />
        </el-form-item>
        <el-form-item label="核销备注">
          <el-input v-model="settleForm.remark" maxlength="255" placeholder="选填，如：12月货款结清" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="settleDialog = false">取消</el-button>
        <el-button type="primary" :loading="settling" @click="submitSettle">确认核销收款</el-button>
      </template>
    </el-dialog>

    <!-- Statement Detail Drawer -->
    <el-drawer
      v-model="detailDrawer"
      :title="`月结账单明细 - ${activeStatement?.statement_no || ''}`"
      size="820px"
    >
      <div v-loading="detailLoading">
        <template v-if="activeStatement">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
            <el-descriptions-item label="账单号">{{ activeStatement.statement_no }}</el-descriptions-item>
            <el-descriptions-item label="账单状态">
              <el-tag :type="STATEMENT_STATUS_MAP[activeStatement.status]?.type || 'info'" size="small">
                {{ STATEMENT_STATUS_MAP[activeStatement.status]?.label || activeStatement.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="自然月账期">{{ activeStatement.period }}</el-descriptions-item>
            <el-descriptions-item label="客户">{{ activeStatement.customer_name }}</el-descriptions-item>
            <el-descriptions-item label="约定结清日">
              {{ activeStatement.due_date }}
              <el-tag v-if="activeStatement.is_overdue" type="danger" size="small" style="margin-left: 6px">
                已逾期 {{ activeStatement.overdue_days }} 天
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="确认 / 结清时间">
              <span>确认：{{ formatDateTime(activeStatement.confirmed_at) }}</span>
              <span v-if="activeStatement.settled_at" style="margin-left: 8px">
                · 结清：{{ formatDateTime(activeStatement.settled_at) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="订单总额 / 退款">
              {{ formatMoney(activeStatement.total_amount) }} / -{{ formatMoney(activeStatement.refund_amount) }}
            </el-descriptions-item>
            <el-descriptions-item label="应收 / 已收 / 实时待收">
              {{ formatMoney(activeStatement.receivable_amount) }} /
              <span style="color: var(--xc-positive)">{{ formatMoney(activeStatement.paid_amount) }}</span> /
              <strong style="color: var(--xc-negative)">
                {{ formatMoney(activeStatement.live_unpaid_amount ?? activeStatement.unpaid_amount) }}
              </strong>
            </el-descriptions-item>
            <el-descriptions-item label="备注" :span="2">{{ activeStatement.remark || "-" }}</el-descriptions-item>
          </el-descriptions>

          <el-alert
            v-if="activeStatement.confirmed_at && statementLiveUnpaidDiff > 0.005"
            type="info"
            :closable="false"
            show-icon
            style="margin-bottom: 12px"
            :title="`该账单已锁定对账快照（${formatMoney(activeStatement.unpaid_amount)}），事后发生退款/调整后实时待收为 ${formatMoney(statementLiveUnpaidTotal)}，核销时按实时待收上限控制。`"
          />

          <h4>纳入本账单的月结订单（共 {{ activeStatement.orders?.length || 0 }} 笔）</h4>
          <el-table :data="activeStatement.orders || []" size="small" stripe border>
            <el-table-column prop="order_no" label="订单号" min-width="150" class-name="mono" />
            <el-table-column prop="order_date" label="下单日期" width="100" class-name="mono" />
            <el-table-column label="订单额" width="95" align="right">
              <template #default="{ row }">{{ formatMoney(row.pay_amount) }}</template>
            </el-table-column>
            <el-table-column label="退款/冲减" width="105" align="right">
              <template #default="{ row }">
                <span>{{ formatMoney(row.refund_amount) }}</span>
                <div v-if="Number(row.credit_memo_amount || 0) > 0" style="font-size: 11px; color: var(--xc-warning)">
                  含冲减 {{ formatMoney(row.credit_memo_amount) }}
                </div>
              </template>
            </el-table-column>
            <el-table-column label="应收" width="95" align="right">
              <template #default="{ row }">{{ formatMoney(row.receivable_amount) }}</template>
            </el-table-column>
            <el-table-column label="已收" width="95" align="right">
              <template #default="{ row }">{{ formatMoney(row.paid_amount) }}</template>
            </el-table-column>
            <el-table-column label="未收" width="95" align="right">
              <template #default="{ row }">
                <strong :style="{ color: Number(row.unpaid_amount) > 0 ? 'var(--xc-negative)' : 'var(--xc-positive)' }">
                  {{ formatMoney(row.unpaid_amount) }}
                </strong>
              </template>
            </el-table-column>
            <el-table-column label="结算状态" width="95" align="center">
              <template #default="{ row }">
                <el-tag :type="Number(row.unpaid_amount) <= 0 ? 'success' : 'warning'" size="small">
                  {{
                    Number(row.unpaid_amount) <= 0
                      ? Number(row.receivable_amount) <= 0
                        ? "已冲减/退清"
                        : "已结清"
                      : "挂账中"
                  }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { orderApi } from "@/api/order";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { MonthlyStatement } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import { formatDateTime, formatMoney, PAY_METHOD_OPTIONS, STATEMENT_STATUS_MAP } from "@/utils/format";

const emit = defineEmits<{ (e: "settled"): void }>();

const appStore = useAppStore();
const authStore = useAuthStore();
const listLoader = useLatestAsync();
const detailLoader = useLatestAsync();
const actionLock = useActionLock();
const settleIdem = useIdempotencyToken("monthly_settle");

function currentMonthStr(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

function liveUnpaid(row?: MonthlyStatement | null): number {
  if (!row) return 0;
  return Math.max(Number(row.live_unpaid_amount ?? row.unpaid_amount ?? 0), 0);
}

const loading = ref(false);
const keywordFilter = ref("");
const periodFilter = ref<string | undefined>(undefined);
const customerFilter = ref<number | undefined>(undefined);
const statusFilter = ref<string | undefined>(undefined);
const overdueOnly = ref(false);
const page = ref(1);
const pageSize = ref(20);
const total = ref(0);
const statements = ref<MonthlyStatement[]>([]);
const summary = reactive({
  total_unpaid: "0.00",
  total_overdue: "0.00",
  open_count: 0,
  overdue_count: 0,
});

const genDialog = ref(false);
const generating = ref(false);
const genForm = reactive({
  period: currentMonthStr(),
  customer_id: undefined as number | undefined,
  remark: "",
});

const settleDialog = ref(false);
const settling = ref(false);
const settleTarget = ref<MonthlyStatement | null>(null);
const settleForm = reactive({
  pay_amount: 0,
  pay_method: "BANK",
  third_party_no: "",
  remark: "",
});
const settleMaxAmount = computed(() => liveUnpaid(settleTarget.value));

const detailDrawer = ref(false);
const detailLoading = ref(false);
const activeStatement = ref<MonthlyStatement | null>(null);
const statementLiveUnpaidTotal = computed(() =>
  activeStatement.value?.live_unpaid_amount != null
    ? Number(activeStatement.value.live_unpaid_amount)
    : (activeStatement.value?.orders || []).reduce((acc, r) => acc + Number(r.unpaid_amount || 0), 0),
);
const statementLiveUnpaidDiff = computed(() =>
  Math.abs(statementLiveUnpaidTotal.value - Number(activeStatement.value?.unpaid_amount || 0)),
);

async function loadStatements() {
  loading.value = true;
  const { seq, signal } = listLoader.next();
  try {
    const res = await orderApi.listStatements(
      {
        page: page.value,
        page_size: pageSize.value,
        keyword: keywordFilter.value.trim() || undefined,
        period: periodFilter.value || undefined,
        customer_id: customerFilter.value,
        status: statusFilter.value || undefined,
        overdue_only: overdueOnly.value || undefined,
      },
      { signal },
    );
    if (!listLoader.isLatest(seq)) return;
    statements.value = res.items;
    total.value = res.pagination.total;
    Object.assign(summary, res.summary);
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (listLoader.isLatest(seq)) loading.value = false;
  }
}

function searchStatements() {
  page.value = 1;
  loadStatements();
}

function resetFilters() {
  keywordFilter.value = "";
  periodFilter.value = undefined;
  customerFilter.value = undefined;
  statusFilter.value = undefined;
  overdueOnly.value = false;
  searchStatements();
}

function openGenerateDialog() {
  genForm.period = currentMonthStr();
  genForm.customer_id = undefined;
  genForm.remark = "";
  genDialog.value = true;
}

async function submitGenerate() {
  if (!genForm.period) {
    ElMessage.warning("请选择账期月份");
    return;
  }
  generating.value = true;
  try {
    const res = await orderApi.generateStatements({
      period: genForm.period,
      customer_id: genForm.customer_id,
      remark: genForm.remark.trim(),
    });
    genDialog.value = false;
    ElMessage.success(`已成功生成 ${res.count} 张月结对账单`);
    await loadStatements();
  } catch {
    // Handled by interceptor
  } finally {
    generating.value = false;
  }
}

async function confirmStatement(row: MonthlyStatement) {
  await actionLock.runLocked(`confirm-${row.id}`, async () => {
    if (
      !(await confirmAction(
        `确认对账单【${row.statement_no}】？确认后将锁定应收快照并允许月结收款核销。`,
        "确认月结对账",
      ))
    ) {
      return;
    }
    try {
      await orderApi.confirmStatement(row.id);
      ElMessage.success("账单已确认");
      await loadStatements();
    } catch {
      // Handled by interceptor
    }
  });
}

function openSettleDialog(row: MonthlyStatement) {
  settleTarget.value = row;
  settleForm.pay_amount = liveUnpaid(row);
  settleForm.pay_method = "BANK";
  settleForm.third_party_no = "";
  settleForm.remark = "";
  const bizKey = `monthly_settle_${row.id}`;
  settleIdem.reset(bizKey);
  settleIdem.prefetch(bizKey);
  settleDialog.value = true;
}

function onSettleClosed() {
  settleIdem.reset("monthly_settle");
}

async function submitSettle() {
  if (!settleTarget.value) return;
  if (!(settleForm.pay_amount > 0)) {
    ElMessage.warning("请填写本次打款金额");
    return;
  }
  settling.value = true;
  try {
    const bizKey = `monthly_settle_${settleTarget.value.id}`;
    const key = await settleIdem.ensure(bizKey).catch(() => "");
    await orderApi.settleStatement(settleTarget.value.id, {
      pay_amount: settleForm.pay_amount,
      pay_method: settleForm.pay_method,
      third_party_no: settleForm.third_party_no.trim(),
      idempotency_key: key || undefined,
      remark: settleForm.remark.trim(),
    });
    settleIdem.reset("monthly_settle");
    settleDialog.value = false;
    ElMessage.success("月结收款已按 FIFO 自动核销至各笔订单");
    await loadStatements();
    emit("settled");
  } catch (err) {
    settleIdem.handleSubmitError(err);
  } finally {
    settling.value = false;
  }
}

async function openDetail(id: number) {
  detailDrawer.value = true;
  detailLoading.value = true;
  activeStatement.value = null;
  const { seq, signal } = detailLoader.next();
  try {
    const res = await orderApi.getStatement(id, { signal });
    if (!detailLoader.isLatest(seq)) return;
    activeStatement.value = res;
  } catch {
    if (detailLoader.isLatest(seq)) detailDrawer.value = false;
  } finally {
    if (detailLoader.isLatest(seq)) detailLoading.value = false;
  }
}

async function exportExcel(row: MonthlyStatement) {
  await actionLock.runLocked(`export-${row.id}`, async () => {
    try {
      await orderApi.exportStatement(row.id, `${row.statement_no}_${row.period}.xlsx`);
      ElMessage.success("月结对账单已导出");
    } catch {
      // Handled by interceptor
    }
  });
}

defineExpose({ reload: loadStatements });

onMounted(loadStatements);
</script>

<style scoped>
.stmt-kpi-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.stmt-kpi-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 14px 16px;
  border: 1px solid var(--xc-border);
  border-radius: var(--xc-radius-md);
  background: var(--xc-card-bg);
}
.stmt-kpi-card.is-danger {
  border-color: color-mix(in srgb, var(--xc-negative) 38%, var(--xc-border));
  background: color-mix(in srgb, var(--xc-negative) 4%, var(--xc-card-bg));
}
.stmt-kpi-card.is-danger .stmt-kpi-value {
  color: var(--xc-negative);
}
.stmt-kpi-label {
  font-size: 12px;
  font-weight: 500;
  color: var(--xc-text-muted);
}
.stmt-kpi-value {
  font-size: 20px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
  color: var(--xc-text);
}
@media (max-width: 720px) {
  .stmt-kpi-strip {
    grid-template-columns: 1fr;
  }
}
</style>
