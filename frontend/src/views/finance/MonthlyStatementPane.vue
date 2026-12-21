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
          <el-option label="待对账" value="DRAFT" />
          <el-option label="已确认" value="CONFIRMED" />
          <el-option label="部分回款" value="PARTIAL" />
          <el-option label="已结清" value="SETTLED" />
        </el-select>
        <el-checkbox v-model="overdueOnly" @change="searchStatements">仅看逾期</el-checkbox>
        <el-button @click="searchStatements">查询</el-button>
        <el-button
          v-if="periodFilter || customerFilter !== undefined || statusFilter || overdueOnly"
          link
          type="info"
          @click="periodFilter = ''; customerFilter = undefined; statusFilter = ''; overdueOnly = false; searchStatements()"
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
    <el-table :data="statements" v-loading="loading" stripe size="small" empty-text="暂无月结账单">
      <el-table-column prop="statement_no" label="账单号" min-width="145" class-name="mono" />
      <el-table-column prop="period" label="自然月账期" width="100" class-name="mono" />
      <el-table-column label="月结客户" min-width="150" show-overflow-tooltip>
        <template #default="{ row }">{{ row.customer_name || appStore.customerName(row.customer_id) }}</template>
      </el-table-column>
      <el-table-column prop="order_count" label="订单数" width="70" align="right" class-name="tabular" />
      <el-table-column label="应收总额" width="110" align="right" class-name="tabular">
        <template #default="{ row }">{{ formatMoney(row.receivable_amount) }}</template>
      </el-table-column>
      <el-table-column label="已收金额" width="110" align="right" class-name="tabular">
        <template #default="{ row }">
          <span style="color: var(--xc-positive)">{{ formatMoney(row.paid_amount) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="待收余额" width="115" align="right" class-name="tabular">
        <template #default="{ row }">
          <strong :style="{ color: Number(row.unpaid_amount) > 0 ? 'var(--xc-negative)' : 'var(--xc-positive)' }">
            {{ formatMoney(row.unpaid_amount) }}
          </strong>
        </template>
      </el-table-column>
      <el-table-column label="约定结清日" width="130">
        <template #default="{ row }">
          <span class="mono">{{ row.due_date }}</span>
          <el-tag v-if="row.is_overdue" type="danger" size="small" style="margin-left: 4px">
            逾期{{ row.overdue_days }}天
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="95">
        <template #default="{ row }">
          <el-tag :type="STATEMENT_STATUS_MAP[row.status]?.type || 'info'" size="small">
            {{ STATEMENT_STATUS_MAP[row.status]?.label || row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="235" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="row.status !== 'DRAFT' && row.status !== 'SETTLED' && Number(row.unpaid_amount) > 0"
            v-perm="'finance:write'"
            link
            type="primary"
            size="small"
            @click="openSettleDialog(row)"
          >
            月结收款
          </el-button>
          <el-button
            v-if="row.status === 'DRAFT'"
            v-perm="'finance:write'"
            link
            type="warning"
            size="small"
            @click="confirmStatement(row)"
          >
            确认对账
          </el-button>
          <el-button link type="info" size="small" @click="openDetail(row.id)">明细</el-button>
          <el-button link type="info" size="small" @click="exportExcel(row)">导出</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="page-pagination">
      <el-pagination
        v-model:current-page="page"
        :page-size="20"
        :total="total"
        layout="total, prev, pager, next"
        @current-change="loadStatements"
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
          <el-input v-model="genForm.remark" placeholder="选填，如：12月对账请于次月15日前对公转账" />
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
    >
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
        <el-form-item label="待收余额">
          <strong style="font-size: 16px; color: var(--xc-negative)">
            {{ formatMoney(settleTarget?.unpaid_amount) }}
          </strong>
        </el-form-item>
        <el-form-item label="本次打款" required>
          <el-input-number
            v-model="settleForm.pay_amount"
            :min="0.01"
            :max="Number(settleTarget?.unpaid_amount || 0)"
            :precision="2"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="收款方式">
          <el-select v-model="settleForm.pay_method" style="width: 100%">
            <el-option label="对公银行转账" value="bank_transfer" />
            <el-option label="支付宝" value="alipay" />
            <el-option label="微信支付" value="wechat" />
            <el-option label="现金" value="cash" />
          </el-select>
        </el-form-item>
        <el-form-item label="银行流水号">
          <el-input v-model="settleForm.third_party_no" placeholder="选填，对公回单号 / 流水号" />
        </el-form-item>
        <el-form-item label="核销备注">
          <el-input v-model="settleForm.remark" placeholder="选填，如：12月货款结清" />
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
      size="760px"
    >
      <div v-if="activeStatement">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="账单号">{{ activeStatement.statement_no }}</el-descriptions-item>
          <el-descriptions-item label="自然月账期">{{ activeStatement.period }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ activeStatement.customer_name }}</el-descriptions-item>
          <el-descriptions-item label="约定结清日">
            {{ activeStatement.due_date }}
            <el-tag v-if="activeStatement.is_overdue" type="danger" size="small" style="margin-left: 6px">
              已逾期 {{ activeStatement.overdue_days }} 天
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="订单总额 / 退款">
            {{ formatMoney(activeStatement.total_amount) }} / -{{ formatMoney(activeStatement.refund_amount) }}
          </el-descriptions-item>
          <el-descriptions-item label="应收 / 已收 / 待收">
            {{ formatMoney(activeStatement.receivable_amount) }} /
            <span style="color: var(--xc-positive)">{{ formatMoney(activeStatement.paid_amount) }}</span> /
            <strong style="color: var(--xc-negative)">{{ formatMoney(activeStatement.unpaid_amount) }}</strong>
          </el-descriptions-item>
          <el-descriptions-item label="备注" :span="2">{{ activeStatement.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>纳入本账单的月结订单（共 {{ activeStatement.orders?.length || 0 }} 笔）</h4>
        <el-table :data="activeStatement.orders || []" size="small" stripe border>
          <el-table-column prop="order_no" label="订单号" min-width="150" class-name="mono" />
          <el-table-column prop="order_date" label="下单日期" width="100" class-name="mono" />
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
          <el-table-column label="付款状态" width="85">
            <template #default="{ row }">
              <el-tag :type="row.pay_status === 1 ? 'success' : 'warning'" size="small">
                {{ row.pay_status === 1 ? "已结清" : "挂账中" }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import CustomerPicker from "@/components/CustomerPicker.vue";
import { orderApi } from "@/api/order";
import { useAppStore } from "@/stores/app";
import type { MonthlyStatement } from "@/types/api";
import { formatMoney } from "@/utils/format";
import { authApi } from "@/api/auth";

const emit = defineEmits<{ (e: "settled"): void }>();

const appStore = useAppStore();

const STATEMENT_STATUS_MAP: Record<string, { label: string; type: "info" | "primary" | "warning" | "success" }> = {
  DRAFT: { label: "待对账", type: "info" },
  CONFIRMED: { label: "已确认", type: "primary" },
  PARTIAL: { label: "部分回款", type: "warning" },
  SETTLED: { label: "已结清", type: "success" },
};

function currentMonthStr(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

const loading = ref(false);
const periodFilter = ref<string | undefined>(undefined);
const customerFilter = ref<number | undefined>(undefined);
const statusFilter = ref<string | undefined>(undefined);
const overdueOnly = ref(false);
const page = ref(1);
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
  pay_method: "bank_transfer",
  third_party_no: "",
  idempotency_key: "",
  remark: "",
});

const detailDrawer = ref(false);
const activeStatement = ref<MonthlyStatement | null>(null);

async function loadStatements() {
  loading.value = true;
  try {
    const res = await orderApi.listStatements({
      page: page.value,
      page_size: 20,
      period: periodFilter.value || undefined,
      customer_id: customerFilter.value,
      status: statusFilter.value || undefined,
      overdue_only: overdueOnly.value || undefined,
    });
    statements.value = res.items;
    total.value = res.pagination.total;
    Object.assign(summary, res.summary);
  } finally {
    loading.value = false;
  }
}

function searchStatements() {
  page.value = 1;
  loadStatements();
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
  } finally {
    generating.value = false;
  }
}

async function confirmStatement(row: MonthlyStatement) {
  await orderApi.confirmStatement(row.id);
  ElMessage.success("账单已确认");
  await loadStatements();
}

function openSettleDialog(row: MonthlyStatement) {
  settleTarget.value = row;
  settleForm.pay_amount = Number(row.unpaid_amount || 0);
  settleForm.pay_method = "bank_transfer";
  settleForm.third_party_no = "";
  settleForm.idempotency_key = "";
  settleForm.remark = "";
  settleDialog.value = true;
  authApi
    .issueIdempotencyToken(`monthly_settle_${row.id}`)
    .then((res) => {
      if (settleDialog.value && settleTarget.value?.id === row.id) {
        settleForm.idempotency_key = res.idempotency_key;
      }
    })
    .catch(() => {});
}

async function submitSettle() {
  if (!settleTarget.value) return;
  if (!(settleForm.pay_amount > 0)) {
    ElMessage.warning("请填写本次打款金额");
    return;
  }
  settling.value = true;
  try {
    if (!settleForm.idempotency_key) {
      const tok = await authApi.issueIdempotencyToken(`monthly_settle_${settleTarget.value.id}`);
      settleForm.idempotency_key = tok.idempotency_key;
    }
    await orderApi.settleStatement(settleTarget.value.id, {
      pay_amount: settleForm.pay_amount,
      pay_method: settleForm.pay_method,
      third_party_no: settleForm.third_party_no.trim(),
      idempotency_key: settleForm.idempotency_key,
      remark: settleForm.remark.trim(),
    });
    settleDialog.value = false;
    ElMessage.success("月结收款已按 FIFO 自动核销至各笔订单");
    await loadStatements();
    emit("settled");
  } finally {
    settling.value = false;
  }
}

async function openDetail(id: number) {
  activeStatement.value = await orderApi.getStatement(id);
  detailDrawer.value = true;
}

async function exportExcel(row: MonthlyStatement) {
  await orderApi.exportStatement(row.id, `${row.statement_no}_${row.period}.xlsx`);
  ElMessage.success("月结对账单已导出");
}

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
