<template>
  <div class="dashboard" :style="dashboardCssVars">
    <div class="page-toolbar dashboard-heading">
      <div class="heading-copy">
        <h1 class="page-heading">经营看板</h1>
        <el-tag size="small" type="info" effect="plain">
          数据范围：{{ DATA_SCOPE_MAP[authStore.dataScope] || authStore.dataScope }}
        </el-tag>
        <span v-if="dateRange && dateRange.length === 2" class="heading-period mono">
          {{ dateRange[0] }} 至 {{ dateRange[1] }}
        </span>
      </div>
      <div class="page-toolbar-left dashboard-actions">
        <el-select
          v-if="!authStore.isSelfScope"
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
          v-if="!authStore.isSelfScope"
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
        <el-button icon="Refresh" :loading="loading" @click="loadAll">刷新</el-button>
        <el-button icon="Setting" @click="designerVisible = true">布局</el-button>
        <el-button
          v-perm="['report:read', 'finance:read']"
          type="primary"
          icon="Download"
          :loading="exporting"
          @click="exportSalesPerf"
        >
          导出净业绩 Excel
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="loadError"
      class="dashboard-error"
      title="核心经营数据暂时无法加载，请刷新重试。"
      type="error"
      show-icon
      :closable="false"
    />
    <el-alert
      v-else-if="partialErrors.length"
      class="dashboard-error"
      :title="`部分辅助模块加载失败（${partialErrors.join('、')}），已展示其余数据。`"
      type="warning"
      show-icon
      closable
    />

    <div v-loading="loading" class="dashboard-body">
      <template v-if="summary && !loadError">
        <div class="dashboard-canvas" :class="{ 'center-metric-text': layoutSettings.centerMetricText }">
          <div
            v-for="widget in visibleWidgets"
            :key="widget.key"
            class="dashboard-widget"
            :class="[`span-${widget.span}`, { 'is-editing': editMode }]"
            :data-widget-key="widget.key"
            :draggable="editMode"
            @dragstart="handleCanvasDragStart(widget.key, $event)"
            @dragover.prevent="handleCanvasDragOver(widget.key)"
            @dragend="handleDragEnd"
          >
            <div v-if="editMode" class="widget-edit-bar">
              <el-icon><Rank /></el-icon>
              <span>{{ widget.label }}</span>
              <span class="widget-edit-hint">拖动排序</span>
            </div>

            <article v-if="widget.key === 'net_sales'" class="metric-card is-lead dashboard-surface">
              <div class="metric-label">净销售额</div>
              <p class="metric-figure is-accent">{{ formatMoney(summary.net_sales) }}</p>
              <p class="metric-meta">
                GMV {{ formatMoney(summary.gmv) }} · 扣退款 {{ formatMoney(summary.refund_amount) }} · 不含刷单
              </p>
            </article>

            <article v-else-if="widget.key === 'gross_profit'" class="metric-card dashboard-surface">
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

            <article v-else-if="widget.key === 'net_profit'" class="metric-card dashboard-surface">
              <div class="metric-label-row">
                <span class="metric-label">预估净利</span>
                <el-tooltip
                  content="口径：预估净利 = 商品毛利 - 刷单费；退货报废损耗单独列示，不扣减商品毛利与预估净利。"
                  placement="top"
                >
                  <span class="metric-ratio" style="cursor: help">口径说明</span>
                </el-tooltip>
              </div>
              <p class="metric-figure" :class="{ 'is-negative': Number(summary.net_profit_est || 0) < 0 }">
                {{ formatMoney(summary.net_profit_est) }}
              </p>
              <p class="metric-meta">
                商品毛利扣刷单费 {{ formatMoney(summary.brush_cost) }}
                <template v-if="Number(summary.scrap_loss_cost || 0) > 0">
                  · 另计报废损耗 {{ formatMoney(summary.scrap_loss_cost) }}（未扣入净利）
                </template>
              </p>
            </article>

            <article v-else-if="widget.key === 'order_stats'" class="ops-card dashboard-surface">
              <div class="ops-top">
                <span class="metric-label">有效订单</span>
                <span class="ops-figure">{{ summary.order_count }} 单</span>
              </div>
              <p class="metric-meta">
                客户复购率 {{ formatPercent(summary.repurchase_rate) }}（{{ summary.repurchase_customers }} / {{ summary.active_customers }}）
              </p>
            </article>

            <article v-else-if="widget.key === 'sample_stats'" class="ops-card dashboard-surface">
              <div class="ops-top">
                <span class="metric-label">打样转化率</span>
                <span class="ops-figure">{{ formatPercent(summary.sample_conversion_rate) }}</span>
              </div>
              <p class="metric-meta">
                已转化 {{ summary.converted_samples }} 单 · 总打样 {{ summary.total_samples }} 单
                <template
                  v-if="Number(summary.sample_fee_income || 0) > 0 || Number(summary.sample_shipping_cost || 0) > 0"
                >
                  · 样品费 {{ formatMoney(summary.sample_fee_income) }} / 运费 {{ formatMoney(summary.sample_shipping_cost) }}
                </template>
              </p>
            </article>

            <article v-else-if="widget.key === 'expiry_stats'" class="ops-card dashboard-surface">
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

            <section v-else-if="widget.key === 'entity_revenue'" class="page-card entity-moment dashboard-surface">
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

            <section v-else-if="widget.key === 'sales_rank'" class="page-card dashboard-surface">
              <div class="section-head">
                <h2 class="section-title">销售净业绩排行</h2>
                <div class="section-actions">
                  <span class="section-meta mono">{{ salesPerf.length }} 人</span>
                  <TableColumnSettings v-model="tableColumns.salesRank" @reset="resetColumns('salesRank')" />
                </div>
              </div>
              <el-table
                :key="salesColumnsKey"
                :data="salesPerf"
                size="small"
                border
                stripe
                class="dashboard-table"
                empty-text="所选范围内暂无销售业绩"
              >
                <el-table-column
                  v-for="column in visibleSalesColumns"
                  :key="column.key"
                  :prop="column.prop"
                  :label="column.label"
                  :min-width="column.width"
                  :align="column.align"
                  :header-align="column.align"
                  :class-name="column.className"
                  :show-overflow-tooltip="column.tooltip"
                >
                  <template v-if="column.key === 'employee_name'" #default="{ row }">
                    {{ row.employee_name || "未分配" }}
                  </template>
                  <template v-else-if="column.key === 'net_sales_amount'" #default="{ row }">
                    {{ formatMoney(row.net_sales_amount) }}
                  </template>
                  <template v-else-if="column.key === 'gross_profit'" #default="{ row }">
                    {{ formatMoney(row.gross_profit) }}
                  </template>
                </el-table-column>
              </el-table>
            </section>

            <section v-else-if="widget.key === 'sku_rank'" class="page-card dashboard-surface">
              <div class="section-head">
                <h2 class="section-title">SKU 动销排行 TOP 10</h2>
                <div class="section-actions">
                  <span class="section-meta mono">前 {{ skuVelocity.length }} 项</span>
                  <TableColumnSettings v-model="tableColumns.skuRank" @reset="resetColumns('skuRank')" />
                </div>
              </div>
              <el-table
                :key="skuColumnsKey"
                :data="skuVelocity"
                size="small"
                border
                stripe
                class="dashboard-table"
                empty-text="所选范围内暂无 SKU 销售记录"
              >
                <el-table-column
                  v-for="column in visibleSkuColumns"
                  :key="column.key"
                  :prop="column.prop"
                  :label="column.label"
                  :min-width="column.width"
                  :align="column.align"
                  :header-align="column.align"
                  :class-name="column.className"
                  :show-overflow-tooltip="column.tooltip"
                >
                  <template v-if="column.key === 'total_qty'" #default="{ row }">
                    {{ Number(row.total_qty || 0).toString() }}{{ row.base_unit ? ` ${row.base_unit}` : "" }}
                  </template>
                  <template v-else-if="column.key === 'sales_amount'" #default="{ row }">
                    {{ formatMoney(row.sales_amount) }}
                  </template>
                </el-table-column>
              </el-table>
            </section>

            <section v-else-if="widget.key === 'expiry_table'" class="page-card dashboard-surface">
              <div class="section-head">
                <div>
                  <h2 class="section-title">原料效期预警</h2>
                  <p class="section-caption">90 天内到期或已过期批次（看板默认展示最紧急前 20 批）</p>
                </div>
                <div class="section-actions">
                  <span class="section-meta mono">{{ alerts.length }} 批</span>
                  <el-button
                    v-if="alerts.length > 20 && authStore.hasAnyPerm(['inventory:read', 'inventory:write'])"
                    link
                    type="primary"
                    size="small"
                    @click="router.push('/inventory')"
                  >
                    查看全部 {{ alerts.length }} 批 →
                  </el-button>
                  <TableColumnSettings v-model="tableColumns.expiryAlerts" @reset="resetColumns('expiryAlerts')" />
                </div>
              </div>
              <el-table
                :key="expiryColumnsKey"
                :data="topAlerts"
                size="small"
                border
                stripe
                class="dashboard-table"
                empty-text="暂无临期或过期批次"
              >
                <el-table-column
                  v-for="column in visibleExpiryColumns"
                  :key="column.key"
                  :prop="column.prop"
                  :label="column.label"
                  :min-width="column.width"
                  :align="column.align"
                  :header-align="column.align"
                  :class-name="column.className"
                  :show-overflow-tooltip="column.tooltip"
                >
                  <template v-if="column.key === 'sku_label'" #default="{ row }">
                    {{ appStore.skuLabel(row.sku_id) }}
                  </template>
                  <template v-else-if="column.key === 'warehouse_name'" #default="{ row }">
                    {{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}
                  </template>
                  <template v-else-if="column.key === 'days_remaining'" #default="{ row }">
                    <span class="expiry-status" :class="row.is_expired ? 'is-expired' : 'is-near'">
                      <span class="sig-dot" :class="row.is_expired ? 'is-danger' : 'is-warning'" aria-hidden="true" />
                      {{ row.is_expired ? `已过期 ${Math.abs(row.days_remaining ?? 0)} 天` : `剩 ${row.days_remaining ?? 0} 天` }}
                    </span>
                  </template>
                </el-table-column>
              </el-table>
            </section>
          </div>

          <div v-if="!visibleWidgets.length" class="page-card dashboard-empty">
            所有看板模块均已隐藏，点击右上角“布局”恢复显示。
          </div>
        </div>
      </template>
    </div>

    <el-drawer v-model="designerVisible" title="经营看板布局" direction="rtl" size="min(380px, 92vw)">
      <div class="designer-panel">
        <section class="designer-block">
          <div class="designer-block-head">
            <h3>模块顺序与宽度</h3>
            <p>拖动左侧手柄排序，也可以使用上下移动按钮。</p>
          </div>

          <div class="designer-list">
            <div
              v-for="(widget, index) in widgets"
              :key="widget.key"
              class="designer-item"
              :class="{ 'is-dragging': draggingKey === widget.key }"
              draggable="true"
              @dragstart="handleListDragStart(widget.key, $event)"
              @dragover.prevent="handleListDragOver(widget.key)"
              @dragend="handleDragEnd"
            >
              <div class="designer-item-main">
                <el-icon class="designer-drag-handle"><Rank /></el-icon>
                <span class="designer-item-label">{{ widget.label }}</span>
                <el-switch v-model="widget.visible" size="small" :aria-label="`显示${widget.label}`" />
              </div>
              <div class="designer-item-controls">
                <el-button text size="small" :disabled="index === 0" aria-label="上移" @click="moveWidget(index, -1)">
                  <el-icon><ArrowUp /></el-icon>
                </el-button>
                <el-button
                  text
                  size="small"
                  :disabled="index === widgets.length - 1"
                  aria-label="下移"
                  @click="moveWidget(index, 1)"
                >
                  <el-icon><ArrowDown /></el-icon>
                </el-button>
                <el-select v-model="widget.span" size="small" class="designer-span-select" aria-label="模块宽度">
                  <el-option label="1/3 宽" :value="4" />
                  <el-option label="1/2 宽" :value="6" />
                  <el-option label="整行" :value="12" />
                </el-select>
              </div>
            </div>
          </div>
        </section>

        <section class="designer-block">
          <div class="designer-block-head">
            <h3>间距与圆角</h3>
            <p>调整模块之间、卡片内部和圆角大小，自动保存在当前浏览器。</p>
          </div>

          <div class="designer-field">
            <div class="designer-field-head">
              <span>模块间距</span>
              <b>{{ layoutSettings.gap }}px</b>
            </div>
            <el-slider v-model="layoutSettings.gap" :min="8" :max="32" :step="2" />
          </div>

          <div class="designer-field">
            <div class="designer-field-head">
              <span>卡片内边距</span>
              <b>{{ layoutSettings.padding }}px</b>
            </div>
            <el-slider v-model="layoutSettings.padding" :min="12" :max="28" :step="2" />
          </div>

          <div class="designer-field">
            <div class="designer-field-head">
              <span>表格列间距</span>
              <b>{{ layoutSettings.cellPadding }}px</b>
            </div>
            <el-slider v-model="layoutSettings.cellPadding" :min="4" :max="24" :step="2" />
          </div>

          <div class="designer-field">
            <div class="designer-field-head">
              <span>卡片圆角</span>
              <b>{{ layoutSettings.radius }}px</b>
            </div>
            <el-slider v-model="layoutSettings.radius" :min="6" :max="18" :step="1" />
          </div>

          <div class="designer-switch-row">
            <span>指标卡文字居中</span>
            <el-switch v-model="layoutSettings.centerMetricText" />
          </div>
        </section>
      </div>

      <template #footer>
        <div class="designer-footer">
          <el-button @click="resetLayout">恢复默认</el-button>
          <el-button type="primary" @click="designerVisible = false">完成</el-button>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { reportApi, type DashboardQuery } from "@/api/report";
import { orderApi } from "@/api/order";
import { inventoryApi } from "@/api/inventory";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type {
  DashboardSummary,
  InventoryBatch,
  SalesPerformanceRow,
  SkuVelocityRow,
} from "@/types/api";
import {
  DATA_SCOPE_MAP,
  defaultRecentDateRange,
  formatMoney,
  formatPercent,
  isDateSpanExceedingDays,
} from "@/utils/format";
import TableColumnSettings from "@/components/TableColumnSettings.vue";
import type { TableColumnAlign, TableColumnPreference } from "@/composables/useTableColumnPreferences";
import { isAbortError, useLatestAsync } from "@/composables/useLatestAsync";

type WidgetKey =
  | "net_sales"
  | "gross_profit"
  | "net_profit"
  | "order_stats"
  | "sample_stats"
  | "expiry_stats"
  | "entity_revenue"
  | "sales_rank"
  | "sku_rank"
  | "expiry_table";

type WidgetSpan = 4 | 6 | 12;

interface WidgetDefinition {
  key: WidgetKey;
  label: string;
  span: WidgetSpan;
  visible: boolean;
}

interface WidgetConfig extends WidgetDefinition {}

interface DashboardLayoutSettings {
  gap: number;
  padding: number;
  cellPadding: number;
  radius: number;
  centerMetricText: boolean;
}

type DashboardTableKey = "salesRank" | "skuRank" | "expiryAlerts";

interface TableColumnDefinition {
  key: string;
  label: string;
  width: number;
  prop?: string;
  align?: TableColumnAlign;
  className?: string;
  tooltip?: boolean;
}

interface TableColumnConfig extends TableColumnPreference, TableColumnDefinition {}

type TableColumnConfigMap = Record<DashboardTableKey, TableColumnConfig[]>;

const LAYOUT_STORAGE_KEY = "xingchen:dashboard-layout:v1";

const WIDGET_DEFINITIONS: WidgetDefinition[] = [
  { key: "net_sales", label: "净销售额", span: 4, visible: true },
  { key: "gross_profit", label: "商品毛利", span: 4, visible: true },
  { key: "net_profit", label: "预估净利", span: 4, visible: true },
  { key: "order_stats", label: "有效订单", span: 4, visible: true },
  { key: "sample_stats", label: "打样转化率", span: 4, visible: true },
  { key: "expiry_stats", label: "效期预警概览", span: 4, visible: true },
  { key: "entity_revenue", label: "各经营主体营收汇总", span: 12, visible: true },
  { key: "sales_rank", label: "销售净业绩排行", span: 6, visible: true },
  { key: "sku_rank", label: "SKU 动销排行", span: 6, visible: true },
  { key: "expiry_table", label: "原料效期预警明细", span: 12, visible: true },
];

const DEFAULT_LAYOUT_SETTINGS: DashboardLayoutSettings = {
  gap: 16,
  padding: 20,
  cellPadding: 12,
  radius: 12,
  centerMetricText: true,
};

const DEFAULT_TABLE_COLUMNS: Record<DashboardTableKey, TableColumnDefinition[]> = {
  salesRank: [
    { key: "employee_name", label: "销售员", width: 88, prop: "employee_name", align: "left" },
    { key: "order_count", label: "订单", width: 64, prop: "order_count", align: "right", className: "tabular" },
    { key: "net_sales_amount", label: "净销售额", width: 108, align: "right", className: "tabular" },
    { key: "gross_profit", label: "毛利", width: 100, align: "right", className: "tabular" },
  ],
  skuRank: [
    { key: "sku_code", label: "SKU 编码", width: 96, prop: "sku_code", align: "left", className: "mono" },
    { key: "product_name", label: "原料名称", width: 112, prop: "product_name", align: "left", tooltip: true },
    { key: "total_qty", label: "销量", width: 88, align: "right", className: "tabular", tooltip: true },
    { key: "sales_amount", label: "销售额", width: 96, align: "right", className: "tabular" },
  ],
  expiryAlerts: [
    { key: "batch_no", label: "批次号", width: 144, prop: "batch_no", align: "left", className: "mono" },
    { key: "sku_label", label: "原料 / SKU", width: 192, align: "left", tooltip: true },
    { key: "warehouse_name", label: "仓库", width: 116, align: "left", tooltip: true },
    { key: "available_qty", label: "可用库存", width: 112, prop: "available_qty", align: "right", className: "tabular" },
    { key: "expire_date", label: "到期日", width: 120, prop: "expire_date", align: "left", className: "mono" },
    { key: "days_remaining", label: "剩余天数", width: 128, align: "left" },
  ],
};

function isWidgetSpan(value: unknown): value is WidgetSpan {
  return value === 4 || value === 6 || value === 12;
}

function isColumnAlign(value: unknown): value is TableColumnAlign {
  return value === "left" || value === "center" || value === "right";
}

function clampNumber(value: unknown, min: number, max: number, fallback: number): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.min(max, Math.max(min, Math.round(num)));
}

function createDefaultWidgets(): WidgetConfig[] {
  return WIDGET_DEFINITIONS.map((item) => ({ ...item }));
}

function loadWidgets(): WidgetConfig[] {
  const fallback = createDefaultWidgets();
  try {
    const raw = localStorage.getItem(LAYOUT_STORAGE_KEY);
    if (!raw) return fallback;

    const parsed = JSON.parse(raw) as { widgets?: unknown };
    const storedWidgets = parsed.widgets;
    if (!Array.isArray(storedWidgets)) return fallback;

    const remaining = new Map(WIDGET_DEFINITIONS.map((def) => [def.key, def]));
    const ordered: WidgetConfig[] = [];

    // Preserve user's saved drag-and-drop order first
    for (const item of storedWidgets) {
      if (!item || typeof item !== "object") continue;
      const saved = item as Partial<WidgetConfig>;
      if (typeof saved.key !== "string") continue;
      const definition = remaining.get(saved.key as WidgetKey);
      if (!definition) continue;
      ordered.push({
        ...definition,
        span: isWidgetSpan(saved.span) ? saved.span : definition.span,
        visible: typeof saved.visible === "boolean" ? saved.visible : definition.visible,
      });
      remaining.delete(definition.key);
    }

    // Append any newly added widget definitions at the end
    remaining.forEach((definition) => {
      ordered.push({ ...definition });
    });

    return ordered;
  } catch {
    return fallback;
  }
}

function loadLayoutSettings(): DashboardLayoutSettings {
  try {
    const raw = localStorage.getItem(LAYOUT_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_LAYOUT_SETTINGS };

    const parsed = JSON.parse(raw) as { settings?: unknown };
    const settings =
      parsed.settings && typeof parsed.settings === "object"
        ? (parsed.settings as Record<string, unknown>)
        : {};

    return {
      gap: clampNumber(settings.gap, 8, 32, DEFAULT_LAYOUT_SETTINGS.gap),
      padding: clampNumber(settings.padding, 12, 28, DEFAULT_LAYOUT_SETTINGS.padding),
      cellPadding: clampNumber(settings.cellPadding, 4, 24, DEFAULT_LAYOUT_SETTINGS.cellPadding),
      radius: clampNumber(settings.radius, 6, 18, DEFAULT_LAYOUT_SETTINGS.radius),
      centerMetricText:
        typeof settings.centerMetricText === "boolean"
          ? settings.centerMetricText
          : DEFAULT_LAYOUT_SETTINGS.centerMetricText,
    };
  } catch {
    return { ...DEFAULT_LAYOUT_SETTINGS };
  }
}

function createDefaultColumns(tableKey: DashboardTableKey): TableColumnConfig[] {
  return DEFAULT_TABLE_COLUMNS[tableKey].map((column) => ({
    ...column,
    align: column.align ?? "left",
    visible: true,
  }));
}

function createDefaultTableColumns(): TableColumnConfigMap {
  return {
    salesRank: createDefaultColumns("salesRank"),
    skuRank: createDefaultColumns("skuRank"),
    expiryAlerts: createDefaultColumns("expiryAlerts"),
  };
}

function loadTableColumns(): TableColumnConfigMap {
  const fallback = createDefaultTableColumns();
  try {
    const raw = localStorage.getItem(LAYOUT_STORAGE_KEY);
    if (!raw) return fallback;

    const parsed = JSON.parse(raw) as { columns?: unknown };
    const storedByTable =
      parsed.columns && typeof parsed.columns === "object"
        ? (parsed.columns as Record<string, unknown>)
        : {};

    (Object.keys(DEFAULT_TABLE_COLUMNS) as DashboardTableKey[]).forEach((tableKey) => {
      const definitions = DEFAULT_TABLE_COLUMNS[tableKey];
      const definitionMap = new Map(definitions.map((column) => [column.key, column]));
      const storedColumns = storedByTable[tableKey];

      if (!Array.isArray(storedColumns)) return;

      const merged: TableColumnConfig[] = [];
      storedColumns.forEach((item) => {
        if (!item || typeof item !== "object") return;
        const stored = item as Partial<TableColumnConfig>;
        if (typeof stored.key !== "string") return;
        const definition = definitionMap.get(stored.key);
        if (!definition) return;

        merged.push({
          ...definition,
          width: clampNumber(stored.width, 56, 460, definition.width),
          visible: typeof stored.visible === "boolean" ? stored.visible : true,
          align: isColumnAlign(stored.align) ? stored.align : definition.align ?? "left",
        });
        definitionMap.delete(stored.key);
      });

      definitions.forEach((definition) => {
        if (definitionMap.has(definition.key)) {
          merged.push({ ...definition, align: definition.align ?? "left", visible: true });
        }
      });

      fallback[tableKey] = merged;
    });

    return fallback;
  } catch {
    return createDefaultTableColumns();
  }
}

const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();
const { run: runLatest } = useLatestAsync();

const loading = ref(false);
const exporting = ref(false);
const loadError = ref(false);
const partialErrors = ref<string[]>([]);
const entityFilter = ref<number | undefined>(undefined);
const taxpayerFilter = ref<string | undefined>(undefined);
const dateRange = ref<[string, string] | null>(defaultRecentDateRange(30));
const summary = ref<DashboardSummary | null>(null);
const salesPerf = ref<SalesPerformanceRow[]>([]);
const skuVelocity = ref<SkuVelocityRow[]>([]);
const alerts = ref<InventoryBatch[]>([]);

const designerVisible = ref(false);
const editMode = computed(() => designerVisible.value);
const widgets = ref<WidgetConfig[]>(loadWidgets());
const layoutSettings = ref<DashboardLayoutSettings>(loadLayoutSettings());
const tableColumns = ref<TableColumnConfigMap>(loadTableColumns());
const draggingKey = ref<WidgetKey | null>(null);

const visibleWidgets = computed(() => widgets.value.filter((widget) => widget.visible));
const visibleSalesColumns = computed(() => tableColumns.value.salesRank.filter((column) => column.visible));
const visibleSkuColumns = computed(() => tableColumns.value.skuRank.filter((column) => column.visible));
const visibleExpiryColumns = computed(() => tableColumns.value.expiryAlerts.filter((column) => column.visible));
const salesColumnsKey = computed(() => visibleSalesColumns.value.map((c) => c.key).join("|"));
const skuColumnsKey = computed(() => visibleSkuColumns.value.map((c) => c.key).join("|"));
const expiryColumnsKey = computed(() => visibleExpiryColumns.value.map((c) => c.key).join("|"));
const topAlerts = computed(() => alerts.value.slice(0, 20));

const dashboardCssVars = computed(() => ({
  "--dashboard-gap": `${layoutSettings.value.gap}px`,
  "--dashboard-padding": `${layoutSettings.value.padding}px`,
  "--dashboard-cell-padding": `${layoutSettings.value.cellPadding}px`,
  "--dashboard-radius": `${layoutSettings.value.radius}px`,
}));

watch(
  [widgets, layoutSettings, tableColumns],
  () => {
    try {
      localStorage.setItem(
        LAYOUT_STORAGE_KEY,
        JSON.stringify({
          version: 1,
          widgets: widgets.value,
          settings: layoutSettings.value,
          columns: tableColumns.value,
        }),
      );
    } catch {
      // Ignore storage write errors in restricted environments.
    }
  },
  { deep: true },
);

const grossMarginBarWidth = computed(() => {
  const raw = Number(summary.value?.gross_margin ?? 0);
  if (!Number.isFinite(raw) || raw <= 0) return 0;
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

function moveWidget(index: number, direction: -1 | 1) {
  const targetIndex = index + direction;
  if (targetIndex < 0 || targetIndex >= widgets.value.length) return;
  const next = [...widgets.value];
  const [moved] = next.splice(index, 1);
  next.splice(targetIndex, 0, moved);
  widgets.value = next;
}

function reorderWidget(sourceKey: WidgetKey, targetKey: WidgetKey) {
  if (sourceKey === targetKey) return;
  const fromIndex = widgets.value.findIndex((item) => item.key === sourceKey);
  const toIndex = widgets.value.findIndex((item) => item.key === targetKey);
  if (fromIndex < 0 || toIndex < 0) return;

  const next = [...widgets.value];
  const [moved] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  widgets.value = next;
}

function handleListDragStart(key: WidgetKey, event: DragEvent) {
  draggingKey.value = key;
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", key);
  }
}

function handleListDragOver(targetKey: WidgetKey) {
  if (!draggingKey.value) return;
  reorderWidget(draggingKey.value, targetKey);
}

function handleCanvasDragStart(key: WidgetKey, event: DragEvent) {
  if (!editMode.value) return;
  handleListDragStart(key, event);
}

function handleCanvasDragOver(targetKey: WidgetKey) {
  if (!editMode.value) return;
  handleListDragOver(targetKey);
}

function handleDragEnd() {
  draggingKey.value = null;
}

function resetColumns(tableKey: DashboardTableKey) {
  tableColumns.value[tableKey] = createDefaultColumns(tableKey);
}

async function resetLayout() {
  try {
    await ElMessageBox.confirm(
      "将恢复模块和表格列的顺序、宽度、显隐状态、间距和圆角，确定继续吗？",
      "恢复默认布局",
      { type: "warning", confirmButtonText: "恢复", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }

  widgets.value = createDefaultWidgets();
  layoutSettings.value = { ...DEFAULT_LAYOUT_SETTINGS };
  tableColumns.value = createDefaultTableColumns();
}

function buildFilterParams(): DashboardQuery | undefined {
  const params: DashboardQuery = {};
  if (dateRange.value && dateRange.value.length === 2) {
    params.start_date = dateRange.value[0];
    params.end_date = dateRange.value[1];
  }
  if (!authStore.isSelfScope) {
    if (entityFilter.value !== undefined) params.entity_id = entityFilter.value;
    if (taxpayerFilter.value) params.taxpayer_type = taxpayerFilter.value;
  }
  return Object.keys(params).length ? params : undefined;
}

function isDateRangeValid(): boolean {
  if (dateRange.value && dateRange.value.length === 2) {
    if (isDateSpanExceedingDays(dateRange.value[0], dateRange.value[1], 366)) {
      ElMessage.warning("经营看板日期跨度不能超过 366 天（含首尾），请缩小时间范围");
      return false;
    }
  }
  return true;
}

async function loadAll() {
  if (!isDateRangeValid()) return;
  loading.value = true;
  loadError.value = false;
  partialErrors.value = [];
  const params = buildFilterParams();
  try {
    const res = await runLatest(async (signal) => {
      const cfg = { signal, silent: true };
      const [dashRes, perfRes, velRes, expRes] = await Promise.allSettled([
        reportApi.dashboard(params, cfg),
        orderApi.salesPerformance(params, cfg),
        reportApi.skuVelocity({ ...(params || {}), limit: 10 }, cfg),
        inventoryApi.expiryAlerts({ warning_days: 90 }, cfg),
      ]);
      return { dashRes, perfRes, velRes, expRes };
    });
    if (!res.latest || !res.data) return;
    const { dashRes, perfRes, velRes, expRes } = res.data;

    const failed: string[] = [];
    if (dashRes.status === "fulfilled") {
      summary.value = dashRes.value;
    } else if (!isAbortError(dashRes.reason)) {
      loadError.value = true;
    }

    if (perfRes.status === "fulfilled") {
      salesPerf.value = perfRes.value;
    } else if (!isAbortError(perfRes.reason)) {
      failed.push("销售净业绩排行");
    }

    if (velRes.status === "fulfilled") {
      skuVelocity.value = velRes.value;
    } else if (!isAbortError(velRes.reason)) {
      failed.push("SKU 动销排行");
    }

    if (expRes.status === "fulfilled") {
      alerts.value = expRes.value;
    } else if (!isAbortError(expRes.reason)) {
      failed.push("效期预警");
    }

    partialErrors.value = failed;
  } catch (err) {
    if (!isAbortError(err)) {
      loadError.value = true;
    }
  } finally {
    loading.value = false;
  }
}

async function exportSalesPerf() {
  if (!isDateRangeValid() || exporting.value) return;
  exporting.value = true;
  try {
    await reportApi.exportSalesPerformance(buildFilterParams());
  } catch {
    // Error toast handled by interceptor
  } finally {
    exporting.value = false;
  }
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
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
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

.dashboard-body {
  min-height: 240px;
}

.dashboard-actions .el-date-editor.el-range-editor {
  width: min(244px, 100%);
}

.dashboard-canvas {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: var(--dashboard-gap, 16px);
  align-items: stretch;
}

.dashboard-widget {
  min-width: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
}

.dashboard-widget.span-4 {
  grid-column: span 4;
}

.dashboard-widget.span-6 {
  grid-column: span 6;
}

.dashboard-widget.span-12 {
  grid-column: span 12;
}

.dashboard-widget > .dashboard-surface {
  flex: 1;
  height: 100%;
}

.dashboard-widget .page-card {
  padding: var(--dashboard-padding, 20px);
  border-radius: var(--dashboard-radius, 12px);
}

.dashboard-widget.is-editing {
  padding: 8px;
  border: 1px dashed color-mix(in srgb, var(--xc-primary) 55%, var(--xc-border));
  border-radius: calc(var(--dashboard-radius, 12px) + 4px);
  background: color-mix(in srgb, var(--xc-primary) 5%, transparent);
}

.widget-edit-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
  color: var(--xc-primary);
  font-size: 12px;
  font-weight: 600;
  cursor: move;
  user-select: none;
}

.widget-edit-hint {
  margin-left: auto;
  color: var(--xc-text-muted);
  font-weight: 400;
}

.dashboard-empty {
  grid-column: 1 / -1;
  text-align: center;
  color: var(--xc-text-muted);
}

.metric-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: var(--dashboard-padding, 20px);
  border: 1px solid var(--xc-border);
  border-radius: var(--dashboard-radius, 12px);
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

.ops-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: var(--dashboard-padding, 20px);
  border: 1px solid var(--xc-border);
  border-radius: var(--dashboard-radius, 12px);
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

.entity-moment {
  margin: 0;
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

.section-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex: none;
}

.dashboard-table :deep(.cell) {
  padding-left: var(--dashboard-cell-padding, 12px);
  padding-right: var(--dashboard-cell-padding, 12px);
}

.dashboard-table :deep(th),
.dashboard-table :deep(td) {
  vertical-align: middle;
}

.center-metric-text .metric-card,
.center-metric-text .ops-card {
  align-items: center;
  text-align: center;
}

.center-metric-text .metric-label-row,
.center-metric-text .ops-top,
.center-metric-text .margin-track {
  width: 100%;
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

.designer-panel {
  display: flex;
  flex-direction: column;
  gap: 24px;
  padding: 0 20px 20px;
}

.designer-block-head h3 {
  margin: 0 0 4px;
  font-size: 15px;
  color: var(--xc-text);
}

.designer-block-head p {
  margin: 0 0 14px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--xc-text-muted);
}

.designer-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.designer-item {
  padding: 10px;
  border: 1px solid var(--xc-border);
  border-radius: 10px;
  background: var(--xc-card-bg);
  transition:
    border-color 150ms var(--xc-ease),
    box-shadow 150ms var(--xc-ease),
    opacity 150ms var(--xc-ease);
}

.designer-item.is-dragging {
  opacity: 0.55;
  border-color: var(--xc-primary);
  box-shadow: 0 6px 18px rgb(0 0 0 / 8%);
}

.designer-item-main {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.designer-drag-handle {
  cursor: move;
  color: var(--xc-text-muted);
  flex: none;
}

.designer-item-label {
  flex: 1;
  min-width: 0;
  font-size: 13px;
  font-weight: 500;
  color: var(--xc-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.designer-item-controls {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  margin-top: 8px;
}

.designer-span-select {
  width: 96px;
}

.designer-field {
  margin-bottom: 18px;
}

.designer-field:last-child {
  margin-bottom: 0;
}

.designer-switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 4px;
  font-size: 13px;
  color: var(--xc-text-secondary);
}

.designer-field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--xc-text-secondary);
}

.designer-field-head b {
  color: var(--xc-text);
  font-variant-numeric: tabular-nums;
}

.designer-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

@container (max-width: 900px) {
  .dashboard-widget.span-6 {
    grid-column: span 12;
  }

  .entity-row {
    grid-template-columns: 1fr;
    gap: 10px;
  }
}

@container (max-width: 720px) {
  .dashboard-widget.span-4 {
    grid-column: span 12;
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
