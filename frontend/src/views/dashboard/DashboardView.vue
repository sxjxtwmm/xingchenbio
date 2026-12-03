<template>
  <div v-loading="loading" class="dashboard">
    <div class="page-toolbar dashboard-heading">
      <h1 class="page-heading">经营看板</h1>
      <div class="page-toolbar-left dashboard-actions">
        <el-select
          v-model="entityFilter"
          placeholder="全部公司主体"
          clearable
          filterable
          style="width: 180px"
          @change="loadAll"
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
          placeholder="纳税人资质"
          clearable
          style="width: 125px"
          @change="loadAll"
        >
          <el-option label="一般纳税人" value="GENERAL" />
          <el-option label="小规模" value="SMALL_SCALE" />
        </el-select>
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          aria-label="经营数据日期范围"
          popper-class="dashboard-date-popper"
          @change="loadAll"
        />
        <el-button icon="Refresh" @click="loadAll">刷新</el-button>
        <el-button v-perm="['report:read', 'finance:read']" type="primary" icon="Download" @click="exportSalesPerf">
          导出净业绩 Excel
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="loadError"
      class="dashboard-error"
      title="经营数据暂时无法加载，请刷新重试。"
      type="error"
      show-icon
      :closable="false"
    />

    <section v-if="summary && !loadError" class="kpi-grid" aria-label="关键经营指标">
      <article v-for="metric in metrics" :key="metric.label" class="kpi-card" :class="metric.tone">
        <div class="kpi-heading">
          <h2>{{ metric.label }}</h2>
          <span class="kpi-icon" aria-hidden="true">
            <el-icon :size="17"><component :is="metric.icon" /></el-icon>
          </span>
        </div>
        <p class="kpi-value">{{ metric.value }}</p>
        <p class="kpi-sub">{{ metric.detail }}</p>
      </article>
    </section>

    <div v-if="summary && !loadError" class="dashboard-tables">
      <section class="page-card">
        <h2 class="section-title">
          <el-icon aria-hidden="true"><TrendCharts /></el-icon>
          销售净业绩排行
        </h2>
        <el-table :data="salesPerf" size="small" stripe empty-text="所选范围内暂无销售业绩">
          <el-table-column prop="employee_name" label="销售员" min-width="78">
            <template #default="{ row }">{{ row.employee_name || "未分配" }}</template>
          </el-table-column>
          <el-table-column prop="order_count" label="订单" width="54" align="right" />
          <el-table-column label="净销售额" align="right" min-width="95">
            <template #default="{ row }">{{ formatMoney(row.net_sales_amount) }}</template>
          </el-table-column>
          <el-table-column label="毛利" align="right" min-width="90">
            <template #default="{ row }">{{ formatMoney(row.gross_profit) }}</template>
          </el-table-column>
        </el-table>
      </section>

      <section class="page-card">
        <h2 class="section-title">
          <el-icon aria-hidden="true"><Goods /></el-icon>
          SKU 动销排行 TOP 10
        </h2>
        <el-table :data="skuVelocity" size="small" stripe empty-text="所选范围内暂无 SKU 销售记录">
          <el-table-column prop="sku_code" label="SKU 编码" min-width="90" class-name="mono" />
          <el-table-column prop="product_name" label="原料名称" min-width="98" show-overflow-tooltip />
          <el-table-column prop="total_qty" label="销量" min-width="74" align="right" show-overflow-tooltip />
          <el-table-column label="销售额" align="right" min-width="85">
            <template #default="{ row }">{{ formatMoney(row.sales_amount) }}</template>
          </el-table-column>
        </el-table>
      </section>
    </div>

    <section v-if="summary && !loadError" class="page-card" style="margin-bottom: 16px">
      <h2 class="section-title">
        <el-icon aria-hidden="true"><OfficeBuilding /></el-icon>
        各经营主体（公司）营收汇总
      </h2>
      <el-table :data="summary.entity_breakdown || []" size="small" stripe empty-text="所选范围内暂无主体销售记录">
        <el-table-column prop="entity_name" label="经营主体（公司）" min-width="190" show-overflow-tooltip />
        <el-table-column label="纳税人资质" width="115">
          <template #default="{ row }">
            <el-tag v-if="row.taxpayer_type === 'GENERAL'" type="primary" size="small">一般纳税人</el-tag>
            <el-tag v-else-if="row.taxpayer_type === 'SMALL_SCALE'" type="warning" size="small">小规模</el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column prop="shop_count" label="出单店铺数" width="95" align="right" />
        <el-table-column prop="order_count" label="订单数" width="80" align="right" />
        <el-table-column label="GMV" width="115" align="right">
          <template #default="{ row }">{{ formatMoney(row.gmv) }}</template>
        </el-table-column>
        <el-table-column label="净销售额" width="115" align="right">
          <template #default="{ row }">{{ formatMoney(row.net_sales) }}</template>
        </el-table-column>
        <el-table-column label="毛利" width="115" align="right">
          <template #default="{ row }">{{ formatMoney(row.gross_profit) }}</template>
        </el-table-column>
      </el-table>
    </section>

    <section v-if="summary && !loadError" class="page-card">
      <h2 class="section-title">
        <el-icon aria-hidden="true"><Warning /></el-icon>
        原料效期预警
        <span class="section-caption">90 天内到期或已过期</span>
      </h2>
      <el-table :data="alerts" size="small" stripe empty-text="暂无临期或过期批次">
        <el-table-column prop="batch_no" label="批次号" min-width="140" class-name="mono" />
        <el-table-column label="原料 / SKU" min-width="190" show-overflow-tooltip>
          <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
        </el-table-column>
        <el-table-column label="仓库" min-width="115" show-overflow-tooltip>
          <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
        </el-table-column>
        <el-table-column prop="available_qty" label="可用库存" width="110" align="right" />
        <el-table-column prop="expire_date" label="到期日" width="120" />
        <el-table-column label="剩余天数" width="120">
          <template #default="{ row }">
            <el-tag :type="row.is_expired ? 'danger' : 'warning'" size="small">
              {{ row.is_expired ? `已过期 ${Math.abs(row.days_remaining)} 天` : `剩 ${row.days_remaining} 天` }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { reportApi } from "@/api/report";
import { orderApi } from "@/api/order";
import { inventoryApi } from "@/api/inventory";
import { useAppStore } from "@/stores/app";
import type {
  DashboardSummary,
  InventoryBatch,
  SalesPerformanceRow,
  SkuVelocityRow,
} from "@/types/api";
import { formatMoney, formatPercent } from "@/utils/format";

const appStore = useAppStore();
const loading = ref(false);
const loadError = ref(false);
const entityFilter = ref<number | undefined>(undefined);
const taxpayerFilter = ref<string | undefined>(undefined);
const dateRange = ref<[string, string] | null>(null);
const summary = ref<DashboardSummary | null>(null);
const salesPerf = ref<SalesPerformanceRow[]>([]);
const skuVelocity = ref<SkuVelocityRow[]>([]);
const alerts = ref<InventoryBatch[]>([]);

const metrics = computed(() => {
  const data = summary.value;
  if (!data) return [];

  return [
    {
      label: "净销售额",
      icon: "Wallet",
      tone: "kpi-primary",
      value: formatMoney(data.net_sales),
      detail: `GMV ${formatMoney(data.gmv)} · 扣退款 ${formatMoney(data.refund_amount)} · 不含刷单`,
    },
    {
      label: "商品毛利",
      icon: "TrendCharts",
      tone: "kpi-profit",
      value: formatMoney(data.gross_profit),
      detail: `毛利率 ${formatPercent(data.gross_margin)} · 成本 ${formatMoney(data.cogs)}`,
    },
    {
      label: "预估净利",
      icon: "Coin",
      value: formatMoney(data.net_profit_est),
      detail: `扣运费 ${formatMoney(data.shipping_cost)} · 刷单费 ${formatMoney(data.brush_cost)}`,
    },
    {
      label: "有效订单",
      icon: "Tickets",
      value: `${data.order_count} 单`,
      detail: `客户复购率 ${formatPercent(data.repurchase_rate)}（${data.repurchase_customers}/${data.active_customers}）`,
    },
    {
      label: "打样转化率",
      icon: "DataLine",
      tone: "kpi-samples",
      value: formatPercent(data.sample_conversion_rate),
      detail: `已转化 ${data.converted_samples} 单 · 总打样 ${data.total_samples} 单`,
    },
    {
      label: "临期 / 过期批次",
      icon: "Warning",
      tone: alerts.value.length ? "kpi-warning" : undefined,
      value: `${alerts.value.length} 批`,
      detail: alerts.value.length ? "90 天内到期或已过期 · 建议优先按效期处理" : "90 天内暂无临期或过期批次",
    },
  ];
});

function buildFilterParams(): Record<string, unknown> | undefined {
  const params: Record<string, unknown> = {};
  if (dateRange.value) {
    params.start_date = dateRange.value[0];
    params.end_date = dateRange.value[1];
  }
  if (entityFilter.value !== undefined) {
    params.entity_id = entityFilter.value;
  }
  if (taxpayerFilter.value) {
    params.taxpayer_type = taxpayerFilter.value;
  }
  return Object.keys(params).length ? params : undefined;
}

async function loadAll() {
  loading.value = true;
  loadError.value = false;
  const params = buildFilterParams();
  try {
    const [dash, perf, vel, exp] = await Promise.all([
      reportApi.dashboard(params),
      orderApi.salesPerformance(params),
      reportApi.skuVelocity({ ...(params || {}), limit: 10 }),
      inventoryApi.expiryAlerts({ warning_days: 90 }),
    ]);
    summary.value = dash;
    salesPerf.value = perf;
    skuVelocity.value = vel;
    alerts.value = exp;
  } catch {
    loadError.value = true;
  } finally {
    loading.value = false;
  }
}

async function exportSalesPerf() {
  await reportApi.exportSalesPerformance(buildFilterParams());
}

onMounted(loadAll);
</script>

<style scoped>
.dashboard {
  container-type: inline-size;
}

.dashboard-heading {
  margin-bottom: 24px;
}

.dashboard-error {
  margin-bottom: 17px;
}

.dashboard-heading .page-heading {
  margin: 0;
}

.dashboard-actions .el-date-editor.el-range-editor {
  width: min(242px, 100%);
}

.kpi-grid,
.dashboard-tables {
  display: grid;
  gap: 16px;
  margin-bottom: 18px;
}

.kpi-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.kpi-card {
  --metric-icon-bg: var(--xc-primary-soft);
  --metric-icon-fg: var(--xc-primary);
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 135px;
  padding: clamp(15px, 1.5vw, 22px);
  border: 1px solid var(--xc-border);
  border-radius: var(--xc-card-radius);
  background: var(--xc-card-bg);
  box-shadow: var(--xc-card-shadow);
}

.kpi-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 5px;
}

.kpi-heading h2 {
  margin: 0;
  color: var(--xc-text-secondary);
  font-size: 14px;
  font-weight: 650;
}

.kpi-icon {
  display: grid;
  place-items: center;
  flex: none;
  width: 33px;
  height: 33px;
  border-radius: 10px;
  background: var(--metric-icon-bg);
  color: var(--metric-icon-fg);
}

.kpi-value {
  margin: 0 0 6px;
  overflow-wrap: anywhere;
  font-size: clamp(24px, 2.6vw, 37px);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.035em;
  line-height: 1.15;
}

.kpi-sub {
  margin: auto 0 0;
  color: var(--xc-text-muted);
  font-size: 12px;
  line-height: 1.5;
}

.kpi-primary {
  --metric-icon-bg: #d9e8ff;
  --metric-icon-fg: #154fa8;
  border-color: #cfdef9;
  background:
    radial-gradient(ellipse at 100% 0%, #d8e6ff, transparent 72%),
    linear-gradient(135deg, #f2f7ff, #eaf0ff);
}

.kpi-primary .kpi-value {
  color: #173c77;
}

.kpi-profit {
  --metric-icon-bg: #e5f4ee;
  --metric-icon-fg: #257252;
}

.kpi-samples {
  --metric-icon-bg: #efebff;
  --metric-icon-fg: #654cba;
}

.kpi-warning {
  --metric-icon-bg: #fff0de;
  --metric-icon-fg: #9b4b19;
}

.kpi-warning .kpi-value {
  color: #9b4b19;
}

:global(html.dark) .kpi-primary {
  --metric-icon-bg: rgb(76 142 247 / 22%);
  --metric-icon-fg: #8cb8ff;
  border-color: rgb(76 142 247 / 34%);
  background:
    radial-gradient(ellipse at 100% 0%, rgb(76 142 247 / 22%), transparent 72%),
    linear-gradient(135deg, #162338, #141c2c);
}

:global(html.dark) .kpi-primary .kpi-value {
  color: #9ec5ff;
}

:global(html.dark) .kpi-profit {
  --metric-icon-bg: rgb(52 211 153 / 16%);
  --metric-icon-fg: #6ee7b7;
}

:global(html.dark) .kpi-samples {
  --metric-icon-bg: rgb(167 139 250 / 18%);
  --metric-icon-fg: #c4b5fd;
}

:global(html.dark) .kpi-warning {
  --metric-icon-bg: rgb(251 191 36 / 16%);
  --metric-icon-fg: #fcd34d;
}

:global(html.dark) .kpi-warning .kpi-value {
  color: #fcd34d;
}

.dashboard-tables {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.section-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 0 0 15px;
  font-size: 16px;
  line-height: 1.5;
  font-weight: 700;
}

.section-title .el-icon {
  color: var(--xc-text-muted);
}

.section-caption {
  color: var(--xc-text-muted);
  font-size: 12px;
  font-weight: 500;
}

@container (max-width: 830px) {
  .dashboard-tables {
    grid-template-columns: 1fr;
  }
}

@container (max-width: 680px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
}

@container (max-width: 315px) {
  .kpi-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 680px) {
  :global(.dashboard-date-popper .el-date-range-picker) {
    width: min(322px, calc(100vw - 24px));
    max-height: 65dvh;
    overflow-y: auto;
  }

  :global(.dashboard-date-popper .el-picker-panel__body) {
    min-width: 0;
  }

  :global(.dashboard-date-popper .el-date-range-picker__content) {
    display: block;
    width: 100%;
  }

  :global(.dashboard-date-popper .el-date-range-picker__content.is-left) {
    border-right: 0;
    border-bottom: 1px solid var(--xc-border);
  }
}
</style>
