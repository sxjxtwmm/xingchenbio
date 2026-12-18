<template>
  <div v-loading="loading" class="dashboard">
    <div class="page-toolbar dashboard-heading">
      <div class="heading-copy">
        <h1 class="page-heading">经营看板</h1>
        <span v-if="dateRange && dateRange.length === 2" class="heading-period mono">
          {{ dateRange[0] }} 至 {{ dateRange[1] }}
        </span>
      </div>
      <div class="page-toolbar-left dashboard-actions">
        <el-select
          v-model="entityFilter"
          placeholder="全部公司主体"
          clearable
          filterable
          style="width: 184px"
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
          style="width: 124px"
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

    <template v-if="summary && !loadError">
      <!-- Tier 1: Core Financial Ledger -->
      <section class="finance-grid" aria-label="核心财务指标">
        <article class="metric-card is-lead">
          <div class="metric-label">净销售额</div>
          <p class="metric-figure is-accent">{{ formatMoney(summary.net_sales) }}</p>
          <p class="metric-meta">
            GMV {{ formatMoney(summary.gmv) }} · 扣退款 {{ formatMoney(summary.refund_amount) }} · 不含刷单
          </p>
        </article>

        <article class="metric-card">
          <div class="metric-label-row">
            <span class="metric-label">商品毛利</span>
            <span class="metric-ratio mono">毛利率 {{ formatPercent(summary.gross_margin) }}</span>
          </div>
          <p class="metric-figure">{{ formatMoney(summary.gross_profit) }}</p>
          <div class="margin-track" aria-hidden="true">
            <div class="margin-fill" :style="{ width: `${grossMarginBarWidth}%` }" />
          </div>
          <p class="metric-meta">
            扣商品成本 {{ formatMoney(summary.cogs) }} · 物流运费 {{ formatMoney(summary.shipping_cost) }}
          </p>
        </article>

        <article class="metric-card">
          <div class="metric-label">预估净利</div>
          <p class="metric-figure" :class="{ 'is-negative': Number(summary.net_profit_est || 0) < 0 }">
            {{ formatMoney(summary.net_profit_est) }}
          </p>
          <p class="metric-meta">
            商品毛利扣刷单费 {{ formatMoney(summary.brush_cost) }}
          </p>
        </article>
      </section>

      <!-- Tier 2: Compact Operational Strip -->
      <section class="ops-grid" aria-label="运营与效期指标">
        <article class="ops-card">
          <div class="ops-top">
            <span class="metric-label">有效订单</span>
            <span class="ops-figure">{{ summary.order_count }} 单</span>
          </div>
          <p class="metric-meta">
            客户复购率 {{ formatPercent(summary.repurchase_rate) }}（{{ summary.repurchase_customers }} / {{ summary.active_customers }}）
          </p>
        </article>

        <article class="ops-card">
          <div class="ops-top">
            <span class="metric-label">打样转化率</span>
            <span class="ops-figure">{{ formatPercent(summary.sample_conversion_rate) }}</span>
          </div>
          <p class="metric-meta">
            已转化 {{ summary.converted_samples }} 单 · 总打样 {{ summary.total_samples }} 单
          </p>
        </article>

        <article class="ops-card">
          <div class="ops-top">
            <span class="metric-label">
              <span
                class="sig-dot"
                :class="alerts.length ? 'is-warning' : 'is-ok'"
                aria-hidden="true"
              />
              效期预警批次
            </span>
            <span class="ops-figure" :class="{ 'is-warning-text': alerts.length > 0 }">
              {{ alerts.length }} 批
            </span>
          </div>
          <p class="metric-meta">
            {{ alerts.length ? "90 天内到期或已过期，建议优先按效期出库" : "90 天内暂无临期或过期批次" }}
          </p>
        </article>
      </section>

      <!-- Moment: Legal Entity Revenue Share Comparison -->
      <section class="page-card entity-moment" aria-label="各经营主体营收占比">
        <div class="section-head">
          <div>
            <h2 class="section-title">各经营主体营收汇总</h2>
            <p class="section-caption">按净销售额排序，主色标示当期领先主体</p>
          </div>
          <span class="section-meta mono">共 {{ entityRows.length }} 个主体</span>
        </div>

        <div v-if="entityRows.length" class="entity-bars">
          <div v-for="(ent, idx) in entityRows" :key="ent.entity_id ?? ent.entity_name" class="entity-row">
            <div class="entity-info">
              <div class="entity-name-line">
                <span class="entity-rank mono">{{ String(idx + 1).padStart(2, "0") }}</span>
                <span class="entity-name" :title="ent.entity_name">{{ ent.entity_name }}</span>
                <span class="entity-tax">
                  {{ ent.taxpayer_type === "GENERAL" ? "一般纳税人" : ent.taxpayer_type === "SMALL_SCALE" ? "小规模" : "未归类" }}
                </span>
              </div>
              <div class="entity-bar-track">
                <div
                  class="entity-bar-fill"
                  :class="{ 'is-top': idx === 0 }"
                  :style="{ width: `${ent.barPercent}%` }"
                />
              </div>
            </div>
            <div class="entity-nums">
              <div class="entity-num-col">
                <span class="num-label">净销售额</span>
                <strong class="num-val">{{ formatMoney(ent.net_sales) }}</strong>
              </div>
              <div class="entity-num-col">
                <span class="num-label">占比</span>
                <span class="num-val mono">{{ ent.shareText }}</span>
              </div>
              <div class="entity-num-col">
                <span class="num-label">毛利</span>
                <span class="num-val">{{ formatMoney(ent.gross_profit) }}</span>
              </div>
              <div class="entity-num-col is-narrow">
                <span class="num-label">订单 / 店</span>
                <span class="num-val mono">{{ ent.order_count }} / {{ ent.shop_count }}</span>
              </div>
            </div>
          </div>
        </div>
        <div v-else class="empty-block">所选范围内暂无主体销售记录</div>
      </section>

      <!-- Ranked Tables -->
      <div class="dashboard-tables">
        <section class="page-card">
          <div class="section-head">
            <h2 class="section-title">销售净业绩排行</h2>
            <span class="section-meta mono">{{ salesPerf.length }} 人</span>
          </div>
          <el-table :data="salesPerf" size="small" stripe empty-text="所选范围内暂无销售业绩">
            <el-table-column prop="employee_name" label="销售员" min-width="84">
              <template #default="{ row }">{{ row.employee_name || "未分配" }}</template>
            </el-table-column>
            <el-table-column prop="order_count" label="订单" width="60" align="right" class-name="tabular" />
            <el-table-column label="净销售额" align="right" min-width="100" class-name="tabular">
              <template #default="{ row }">{{ formatMoney(row.net_sales_amount) }}</template>
            </el-table-column>
            <el-table-column label="毛利" align="right" min-width="96" class-name="tabular">
              <template #default="{ row }">{{ formatMoney(row.gross_profit) }}</template>
            </el-table-column>
          </el-table>
        </section>

        <section class="page-card">
          <div class="section-head">
            <h2 class="section-title">SKU 动销排行 TOP 10</h2>
            <span class="section-meta mono">前 {{ skuVelocity.length }} 项</span>
          </div>
          <el-table :data="skuVelocity" size="small" stripe empty-text="所选范围内暂无 SKU 销售记录">
            <el-table-column prop="sku_code" label="SKU 编码" min-width="92" class-name="mono" />
            <el-table-column prop="product_name" label="原料名称" min-width="104" show-overflow-tooltip />
            <el-table-column label="销量" min-width="86" align="right" class-name="tabular" show-overflow-tooltip>
              <template #default="{ row }">
                {{ Number(row.total_qty || 0).toString() }}{{ row.base_unit ? ` ${row.base_unit}` : "" }}
              </template>
            </el-table-column>
            <el-table-column label="销售额" align="right" min-width="92" class-name="tabular">
              <template #default="{ row }">{{ formatMoney(row.sales_amount) }}</template>
            </el-table-column>
          </el-table>
        </section>
      </div>

      <!-- Expiry Alerts -->
      <section class="page-card">
        <div class="section-head">
          <div>
            <h2 class="section-title">原料效期预警</h2>
            <p class="section-caption">90 天内到期或已过期批次</p>
          </div>
          <span class="section-meta mono">{{ alerts.length }} 批</span>
        </div>
        <el-table :data="alerts" size="small" stripe empty-text="暂无临期或过期批次">
          <el-table-column prop="batch_no" label="批次号" min-width="144" class-name="mono" />
          <el-table-column label="原料 / SKU" min-width="192" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column label="仓库" min-width="116" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
          </el-table-column>
          <el-table-column prop="available_qty" label="可用库存" width="112" align="right" class-name="tabular" />
          <el-table-column prop="expire_date" label="到期日" width="120" class-name="mono" />
          <el-table-column label="剩余天数" width="128">
            <template #default="{ row }">
              <span class="expiry-status" :class="row.is_expired ? 'is-expired' : 'is-near'">
                <span class="sig-dot" :class="row.is_expired ? 'is-danger' : 'is-warning'" aria-hidden="true" />
                {{ row.is_expired ? `已过期 ${Math.abs(row.days_remaining)} 天` : `剩 ${row.days_remaining} 天` }}
              </span>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </template>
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

const grossMarginBarWidth = computed(() => {
  const raw = Number(summary.value?.gross_margin ?? 0);
  if (!Number.isFinite(raw) || raw <= 0) return 0;
  // gross_margin may be ratio (0..1) or percentage (0..100)
  const pct = raw <= 1 ? raw * 100 : raw;
  return Math.max(0, Math.min(100, Number(pct.toFixed(1))));
});

const entityRows = computed(() => {
  const list = [...(summary.value?.entity_breakdown || [])];
  list.sort((a, b) => Number(b.net_sales || 0) - Number(a.net_sales || 0));
  const totalNet = list.reduce((sum, item) => sum + Math.max(Number(item.net_sales || 0), 0), 0);
  const maxNet = list.reduce((m, item) => Math.max(m, Math.max(Number(item.net_sales || 0), 0)), 0);
  return list.map((item) => {
    const val = Math.max(Number(item.net_sales || 0), 0);
    const barPercent = maxNet > 0 ? Math.max(val > 0 ? 4 : 0, Math.round((val / maxNet) * 100)) : 0;
    const share = totalNet > 0 ? ((val / totalNet) * 100).toFixed(1) : "0.0";
    return {
      ...item,
      barPercent,
      shareText: `${share}%`,
    };
  });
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
  margin-bottom: 20px;
}

.heading-copy {
  display: flex;
  align-items: baseline;
  gap: 12px;
}

.dashboard-heading .page-heading {
  margin: 0;
}

.heading-period {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.dashboard-error {
  margin-bottom: 16px;
}

.dashboard-actions .el-date-editor.el-range-editor {
  width: min(244px, 100%);
}

/* Tier 1: Financial Ledger */
.finance-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin-bottom: 12px;
}

.metric-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 20px;
  border: 1px solid var(--xc-border);
  border-radius: 12px;
  background: var(--xc-card-bg);
}

.metric-card.is-lead {
  border-top: 2px solid var(--xc-primary);
}

.metric-label-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.metric-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 500;
  color: var(--xc-text-secondary);
}

.metric-ratio {
  font-size: 12px;
  color: var(--xc-text-muted);
  font-variant-numeric: tabular-nums;
}

.metric-figure {
  margin: 8px 0 8px;
  font-size: clamp(24px, 2.2vw, 32px);
  font-weight: 600;
  line-height: 1.15;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  color: var(--xc-text);
  overflow-wrap: anywhere;
}

.metric-figure.is-accent {
  color: var(--xc-primary);
}

.metric-figure.is-negative {
  color: var(--xc-negative);
}

.margin-track {
  height: 4px;
  border-radius: 2px;
  background: var(--xc-surface-muted);
  overflow: hidden;
  margin-bottom: 8px;
}

.margin-fill {
  height: 100%;
  border-radius: 2px;
  background: var(--xc-primary);
  transition: width 320ms var(--xc-ease);
}

.metric-meta {
  margin: auto 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--xc-text-muted);
  font-variant-numeric: tabular-nums;
}

/* Tier 2: Compact Operational Strip */
.ops-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin-bottom: 20px;
}

.ops-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 16px 20px;
  border: 1px solid var(--xc-border);
  border-radius: 12px;
  background: var(--xc-card-bg);
}

.ops-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}

.ops-figure {
  font-size: 20px;
  font-weight: 600;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  color: var(--xc-text);
}

.ops-figure.is-warning-text {
  color: var(--xc-warning);
}

.sig-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
}

.sig-dot.is-ok {
  background: var(--xc-positive);
}

.sig-dot.is-warning {
  background: var(--xc-warning);
}

.sig-dot.is-danger {
  background: var(--xc-negative);
}

/* Moment: Entity Revenue Share Comparison */
.entity-moment {
  margin-bottom: 16px;
}

.section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.section-title {
  margin: 0;
  font-size: 15px;
  line-height: 1.4;
  font-weight: 600;
  color: var(--xc-text);
}

.section-caption {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--xc-text-muted);
}

.section-meta {
  font-size: 12px;
  color: var(--xc-text-muted);
  white-space: nowrap;
}

.entity-bars {
  display: flex;
  flex-direction: column;
}

.entity-row {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  align-items: center;
  gap: 20px;
  padding: 12px 0;
  border-top: 1px solid var(--xc-border);
}

.entity-row:first-child {
  padding-top: 4px;
  border-top: 0;
}

.entity-row:last-child {
  padding-bottom: 0;
}

.entity-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.entity-name-line {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

.entity-rank {
  font-size: 12px;
  color: var(--xc-text-muted);
  flex: none;
}

.entity-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--xc-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.entity-tax {
  font-size: 12px;
  color: var(--xc-text-muted);
  flex: none;
}

.entity-bar-track {
  height: 6px;
  border-radius: 3px;
  background: var(--xc-surface-muted);
  overflow: hidden;
}

.entity-bar-fill {
  height: 100%;
  border-radius: 3px;
  background: color-mix(in srgb, var(--xc-text) 24%, transparent);
  transition: width 360ms var(--xc-ease);
}

.entity-bar-fill.is-top {
  background: var(--xc-primary);
}

.entity-nums {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)) 76px;
  gap: 12px;
  text-align: right;
}

.entity-num-col {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.num-label {
  font-size: 11px;
  color: var(--xc-text-muted);
}

.num-val {
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  color: var(--xc-text);
}

.empty-block {
  padding: 24px 0;
  text-align: center;
  font-size: 13px;
  color: var(--xc-text-muted);
}

/* Ranked Tables */
.dashboard-tables {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  margin-bottom: 16px;
}

.dashboard :deep(.tabular .cell) {
  font-variant-numeric: tabular-nums;
}

.expiry-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.expiry-status.is-expired {
  color: var(--xc-negative);
  font-weight: 500;
}

.expiry-status.is-near {
  color: var(--xc-warning);
  font-weight: 500;
}

@container (max-width: 900px) {
  .entity-row {
    grid-template-columns: 1fr;
    gap: 10px;
  }

  .dashboard-tables {
    grid-template-columns: 1fr;
  }
}

@container (max-width: 720px) {
  .finance-grid,
  .ops-grid {
    grid-template-columns: 1fr;
    gap: 12px;
  }

  .entity-nums {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    text-align: left;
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
