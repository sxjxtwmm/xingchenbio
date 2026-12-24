<template>
  <div class="gift-summary-page">
    <div class="page-card" style="margin-bottom: 12px">
      <div class="page-toolbar" style="margin-bottom: 0">
        <div class="page-toolbar-left">
          <el-date-picker
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            clearable
            style="width: 244px"
          />
          <el-select v-model="entityId" placeholder="全部公司主体" clearable filterable style="width: 180px">
            <el-option
              v-for="ent in appStore.entities"
              :key="ent.id"
              :label="`${ent.entity_name}（${ent.taxpayer_type === 'GENERAL' ? '一般' : '小规模'}）`"
              :value="ent.id"
            />
          </el-select>
          <el-select v-model="taxpayerType" placeholder="纳税人资质" clearable style="width: 120px">
            <el-option label="一般纳税人" value="GENERAL" />
            <el-option label="小规模" value="SMALL_SCALE" />
          </el-select>
          <el-select v-model="shopId" placeholder="全部店铺" clearable filterable style="width: 155px">
            <el-option v-for="s in filteredShops" :key="s.id" :label="s.shop_name" :value="s.id" />
          </el-select>
          <div style="width: 205px">
            <CustomerPicker v-model="customerId" placeholder="全部客户" />
          </div>
          <el-select v-model="lineType" placeholder="全部类型" clearable style="width: 125px">
            <el-option label="随货赠品" value="GIFT" />
            <el-option label="随单样品" value="SAMPLE" />
            <el-option label="赔偿补发" value="COMP" />
          </el-select>
          <el-button type="primary" :loading="loading" @click="loadData">查询</el-button>
          <el-button @click="resetFilters">重置</el-button>
        </div>
        <div class="page-toolbar-actions">
          <el-tooltip
            :disabled="!exportDisabledReason"
            :content="exportDisabledReason"
          >
            <span>
              <el-button
                type="success"
                icon="Download"
                :loading="exporting"
                :disabled="Boolean(exportDisabledReason)"
                @click="onExport"
              >
                导出 Excel
              </el-button>
            </span>
          </el-tooltip>
        </div>
      </div>
    </div>

    <el-alert
      v-if="data?.summary.truncated"
      class="truncate-tip"
      type="warning"
      show-icon
      :closable="false"
      :title="`明细超过 ${data.summary.limit} 行上限，仅展示前 ${data.summary.limit} 行；请缩小日期范围后导出完整数据。`"
    />

    <div v-loading="loading" class="stat-row">
      <div class="page-card stat-card stat-total">
        <div class="stat-label">赠品/样品/赔偿成本合计</div>
        <div class="stat-value tabular">{{ formatMoney(data?.summary.total_cost) }}</div>
        <div class="stat-sub">共 {{ data?.summary.line_count ?? 0 }} 行</div>
      </div>
      <div
        v-for="t in data?.summary.by_type ?? []"
        :key="t.line_type"
        class="page-card stat-card"
      >
        <div class="stat-label">
          <el-tag :type="lineTypeTag(t.line_type).type" size="small">
            {{ t.line_type_label || lineTypeTag(t.line_type).label }}
          </el-tag>
        </div>
        <div class="stat-value tabular">{{ formatMoney(t.cost_amount) }}</div>
        <div class="stat-sub">{{ t.line_count }} 行</div>
      </div>
    </div>

    <div class="page-card" style="margin-bottom: 12px">
      <div class="page-toolbar">
        <div class="page-toolbar-left">
          <span class="table-title">按商品汇总（基准单位）</span>
          <span class="section-meta mono">共 {{ bySkuRows.length }} 项</span>
        </div>
      </div>
      <ConfigurableTable
        table-key="report.gift.by-sku"
        :data="pagedBySku"
        v-loading="loading"
        stripe
        size="small"
        empty-text="所选范围内暂无汇总记录"
      >
        <el-table-column label="类型" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="lineTypeTag(row.line_type).type" size="small">
              {{ lineTypeTag(row.line_type).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="sku_code" label="SKU 编码" min-width="140" class-name="mono" />
        <el-table-column prop="product_name" label="商品名称" min-width="180" show-overflow-tooltip />
        <el-table-column prop="package_size" label="规格" width="110" />
        <el-table-column label="数量(基准)" width="130" align="right" class-name="tabular">
          <template #default="{ row }">{{ row.base_quantity }} {{ row.base_unit }}</template>
        </el-table-column>
        <el-table-column prop="line_count" label="行数" width="80" align="right" class-name="tabular" />
        <el-table-column label="成本金额" width="130" align="right" class-name="tabular">
          <template #default="{ row }">{{ formatMoney(row.cost_amount) }}</template>
        </el-table-column>
      </ConfigurableTable>
      <div v-if="bySkuRows.length > skuPageSize" class="page-pagination">
        <el-pagination
          v-model:current-page="skuPage"
          v-model:page-size="skuPageSize"
          :page-sizes="[20, 50, 100]"
          :total="bySkuRows.length"
          layout="total, sizes, prev, pager, next"
        />
      </div>
    </div>

    <div class="page-card">
      <div class="page-toolbar">
        <div class="page-toolbar-left">
          <span class="table-title">明细记录</span>
          <span class="section-meta mono">共 {{ itemRows.length }} 条</span>
        </div>
      </div>
      <ConfigurableTable
        table-key="report.gift.items"
        :data="pagedItems"
        v-loading="loading"
        stripe
        size="small"
        empty-text="所选范围内暂无明细"
      >
        <el-table-column prop="order_time" label="日期" width="160">
          <template #default="{ row }">{{ formatDateTime(row.order_time) }}</template>
        </el-table-column>
        <el-table-column prop="order_no" label="订单号" min-width="155" class-name="mono" show-overflow-tooltip />
        <el-table-column prop="shop_name" label="店铺" min-width="120" show-overflow-tooltip />
        <el-table-column prop="customer_name" label="客户" min-width="130" show-overflow-tooltip />
        <el-table-column label="类型" width="95" align="center">
          <template #default="{ row }">
            <el-tag :type="lineTypeTag(row.line_type).type" size="small">
              {{ row.line_type_label || lineTypeTag(row.line_type).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="line_reason" label="原因" min-width="160" show-overflow-tooltip />
        <el-table-column prop="sku_code" label="SKU" min-width="130" class-name="mono" />
        <el-table-column prop="product_name" label="商品" min-width="160" show-overflow-tooltip />
        <el-table-column label="数量" width="110" align="right" class-name="tabular">
          <template #default="{ row }">{{ row.quantity }} {{ row.unit }}</template>
        </el-table-column>
        <el-table-column label="单位成本" width="110" align="right" class-name="tabular">
          <template #default="{ row }">{{ formatMoney(row.unit_cost) }}</template>
        </el-table-column>
        <el-table-column label="成本金额" width="125" align="right" class-name="tabular">
          <template #default="{ row }">
            <span class="cost-amount">{{ formatMoney(row.cost_amount) }}</span>
          </template>
        </el-table-column>
      </ConfigurableTable>
      <div v-if="itemRows.length > itemPageSize" class="page-pagination">
        <el-pagination
          v-model:current-page="itemPage"
          v-model:page-size="itemPageSize"
          :page-sizes="[20, 50, 100]"
          :total="itemRows.length"
          layout="total, sizes, prev, pager, next"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import { reportApi, type GiftSummaryData, type GiftSummaryQuery } from "@/api/report";
import { useAppStore } from "@/stores/app";
import {
  defaultRecentDateRange,
  formatDateTime,
  formatMoney,
  isDateSpanExceedingDays,
  ORDER_LINE_TYPE_MAP,
} from "@/utils/format";
import { isAbortError, useLatestAsync } from "@/composables/useLatestAsync";

const appStore = useAppStore();
const { run: runLatest } = useLatestAsync();

const dateRange = ref<[string, string] | null>(defaultRecentDateRange(30));
const entityId = ref<number | undefined>(undefined);
const taxpayerType = ref("");
const shopId = ref<number | undefined>(undefined);
const customerId = ref<number | undefined>(undefined);
const lineType = ref<GiftSummaryQuery["line_type"]>("");
const loading = ref(false);
const exporting = ref(false);
const data = ref<GiftSummaryData | null>(null);
const lastLoadedSignature = ref("");

const skuPage = ref(1);
const skuPageSize = ref(20);
const itemPage = ref(1);
const itemPageSize = ref(20);

const filteredShops = computed(() => {
  return appStore.shops.filter((s) => {
    if (entityId.value !== undefined && s.entity_id !== entityId.value) return false;
    if (taxpayerType.value) {
      const ent = s.entity_id ? appStore.entityMap.get(s.entity_id) : undefined;
      const tType = s.taxpayer_type || ent?.taxpayer_type;
      if (tType !== taxpayerType.value) return false;
    }
    return true;
  });
});

watch([entityId, taxpayerType], () => {
  if (shopId.value !== undefined && !filteredShops.value.some((s) => s.id === shopId.value)) {
    shopId.value = undefined;
  }
});

const currentSignature = computed(() => JSON.stringify(buildParams()));
const filtersDirty = computed(() => Boolean(lastLoadedSignature.value) && currentSignature.value !== lastLoadedSignature.value);

const exportDisabledReason = computed(() => {
  if (data.value?.summary.truncated) {
    return "当前明细已超过导出上限，请缩小日期或筛选范围后再导出";
  }
  if (filtersDirty.value) {
    return "筛选条件已变更，请先点击「查询」确认结果后再导出";
  }
  return "";
});

const bySkuRows = computed(() => data.value?.by_sku ?? []);
const pagedBySku = computed(() => {
  const start = (skuPage.value - 1) * skuPageSize.value;
  return bySkuRows.value.slice(start, start + skuPageSize.value);
});

const itemRows = computed(() => data.value?.items ?? []);
const pagedItems = computed(() => {
  const start = (itemPage.value - 1) * itemPageSize.value;
  return itemRows.value.slice(start, start + itemPageSize.value);
});

function lineTypeTag(t: string): { label: string; type: "primary" | "success" | "warning" | "danger" | "info" } {
  const found = ORDER_LINE_TYPE_MAP[t];
  if (found) return found;
  return { label: t || "-", type: "info" };
}

function validateDateRange(): boolean {
  if (dateRange.value && dateRange.value.length === 2) {
    if (isDateSpanExceedingDays(dateRange.value[0], dateRange.value[1], 366)) {
      ElMessage.warning("查询日期范围不能超过 366 天（含首尾），请缩小时间区间");
      return false;
    }
  }
  return true;
}

function buildParams(): GiftSummaryQuery {
  const params: GiftSummaryQuery = {};
  if (dateRange.value && dateRange.value.length === 2) {
    params.start_date = dateRange.value[0];
    params.end_date = dateRange.value[1];
  }
  if (entityId.value !== undefined) params.entity_id = entityId.value;
  if (taxpayerType.value) params.taxpayer_type = taxpayerType.value;
  if (shopId.value !== undefined) params.shop_id = shopId.value;
  if (customerId.value !== undefined) params.customer_id = customerId.value;
  if (lineType.value) params.line_type = lineType.value;
  return params;
}

async function loadData() {
  if (!validateDateRange()) return;
  const params = buildParams();
  const sig = JSON.stringify(params);
  loading.value = true;
  try {
    const res = await runLatest((signal) => reportApi.giftSummary(params, { signal }));
    if (res.latest && res.data) {
      data.value = res.data;
      lastLoadedSignature.value = sig;
      skuPage.value = 1;
      itemPage.value = 1;
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    loading.value = false;
  }
}

function resetFilters() {
  dateRange.value = defaultRecentDateRange(30);
  entityId.value = undefined;
  taxpayerType.value = "";
  shopId.value = undefined;
  customerId.value = undefined;
  lineType.value = "";
  loadData();
}

async function onExport() {
  if (!validateDateRange() || exportDisabledReason.value) return;
  exporting.value = true;
  try {
    await reportApi.exportGiftSummary(buildParams());
  } catch {
    // Error toast handled by interceptor
  } finally {
    exporting.value = false;
  }
}

onMounted(loadData);
</script>

<style scoped>
.gift-summary-page {
  display: flex;
  flex-direction: column;
}
.truncate-tip {
  margin-bottom: 12px;
}
.stat-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 12px;
}
.stat-card {
  min-width: 180px;
  flex: 1;
}
.stat-total {
  border-left: 3px solid var(--xc-primary);
}
.stat-label {
  color: var(--xc-text-muted);
  font-size: 13px;
  margin-bottom: 6px;
}
.stat-value {
  font-size: 24px;
  font-weight: 600;
  color: var(--xc-text);
}
.stat-sub {
  margin-top: 4px;
  font-size: 12px;
  color: var(--xc-text-muted);
}
.table-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--xc-text);
}
.section-meta {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.cost-amount {
  font-weight: 600;
  color: var(--xc-negative);
}
</style>
