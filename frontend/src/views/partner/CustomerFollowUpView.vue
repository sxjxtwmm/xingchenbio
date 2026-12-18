<template>
  <div class="followup-page">
    <!-- Top Date Range & Quick Actions -->
    <div class="page-card" style="margin-bottom: 14px">
      <div class="page-toolbar" style="margin-bottom: 14px">
        <div class="page-toolbar-left">
          <el-radio-group v-model="datePreset" size="small" @change="onPresetChange">
            <el-radio-button value="TODAY">今日</el-radio-button>
            <el-radio-button value="LAST_7D">近 7 天</el-radio-button>
            <el-radio-button value="THIS_MONTH">本月</el-radio-button>
            <el-radio-button value="CUSTOM">自定义</el-radio-button>
          </el-radio-group>
          <el-date-picker
            v-if="datePreset === 'CUSTOM'"
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            size="small"
            style="width: 240px"
            @change="onCustomDateChange"
          />
          <el-select
            v-if="summary?.can_view_all"
            v-model="shopFilter"
            placeholder="全部店铺"
            clearable
            :value-on-clear="undefined"
            filterable
            size="small"
            style="width: 175px"
            @change="reloadAll"
          >
            <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
          </el-select>
          <el-button size="small" @click="reloadAll">刷新</el-button>
        </div>
        <div class="page-toolbar-actions">
          <el-button v-perm="'customer:write'" type="primary" size="small" icon="Plus" @click="openQuickPick">
            快速记录跟进
          </el-button>
        </div>
      </div>

      <!-- KPI Overview Cards -->
      <div class="kpi-grid" v-loading="loadingSummary">
        <div class="kpi-card">
          <div class="kpi-label">区间跟进次数</div>
          <div class="kpi-value">{{ summary?.overview.total_follow_ups ?? 0 }}</div>
          <div class="kpi-sub">触达 {{ summary?.overview.touched_customers ?? 0 }} 位客户</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">区间新增客户</div>
          <div class="kpi-value">{{ summary?.overview.new_customers_count ?? 0 }}</div>
          <div class="kpi-sub">{{ summary?.start_date }} ~ {{ summary?.end_date }}</div>
        </div>
        <div class="kpi-card is-clickable" @click="jumpCustomers('DUE_TODAY')">
          <div class="kpi-label">今日待跟进</div>
          <div class="kpi-value is-primary">{{ summary?.overview.due_today_count ?? 0 }}</div>
          <div class="kpi-sub">点击查看待跟进客户 →</div>
        </div>
        <div
          class="kpi-card is-clickable"
          :class="{ 'is-danger-card': (summary?.overview.overdue_count ?? 0) > 0 }"
          @click="jumpCustomers('OVERDUE')"
        >
          <div class="kpi-label">已逾期未跟进</div>
          <div class="kpi-value is-danger">{{ summary?.overview.overdue_count ?? 0 }}</div>
          <div class="kpi-sub">超期标红提醒 · 点击处理 →</div>
        </div>
        <div class="kpi-card is-clickable" @click="jumpCustomers('STALE_7D')">
          <div class="kpi-label">超 7 天未跟进</div>
          <div class="kpi-value is-warning">{{ summary?.overview.stale_7d_count ?? 0 }}</div>
          <div class="kpi-sub">防止沉睡流失 · 点击查看 →</div>
        </div>
      </div>
    </div>

    <!-- Employee Supervision Summary Table -->
    <div class="page-card" style="margin-bottom: 14px">
      <div class="section-header">
        <div>
          <span class="section-title">
            {{ summary?.can_view_all ? "员工跟进工作量督导汇总" : "我的跟进工作量统计" }}
          </span>
          <span class="section-sub">
            统计周期：{{ summary?.start_date || "-" }} 至 {{ summary?.end_date || "-" }}
          </span>
        </div>
        <el-button v-if="feedEmployeeFilter" link type="primary" size="small" @click="clearEmployeeFilter">
          清除员工筛选（查看全部动态）
        </el-button>
      </div>
      <el-table
        :data="summary?.employees || []"
        v-loading="loadingSummary"
        stripe
        size="small"
        empty-text="暂无员工数据"
      >
        <el-table-column prop="employee_name" label="员工姓名" min-width="110" />
        <el-table-column prop="follow_up_count" label="跟进次数" width="90" align="right" sortable>
          <template #default="{ row }">
            <span style="font-weight: 600">{{ row.follow_up_count }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="touched_customer_count" label="触达客户" width="90" align="right" sortable />
        <el-table-column prop="new_customer_count" label="新增客户" width="90" align="right" sortable />
        <el-table-column prop="quoted_or_sampling_count" label="报价/打样" width="95" align="right" />
        <el-table-column prop="won_count" label="推进成交" width="90" align="right" />
        <el-table-column prop="claim_count" label="认领公海" width="90" align="right" />
        <el-table-column prop="release_count" label="释放公海" width="90" align="right" />
        <el-table-column prop="overdue_customer_count" label="当前逾期客户" width="115" align="right" sortable>
          <template #default="{ row }">
            <el-tag v-if="row.overdue_customer_count > 0" type="danger" size="small" effect="dark">
              {{ row.overdue_customer_count }} 位逾期
            </el-tag>
            <span v-else style="color: var(--xc-text-muted)">0</span>
          </template>
        </el-table-column>
        <el-table-column label="最近跟进时间" width="155">
          <template #default="{ row }">
            {{ row.last_follow_at ? formatDateTime(row.last_follow_at) : "-" }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="105" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="filterFeedByEmployee(row.employee_id)">
              查看动态
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- Follow-Up Activity Feed -->
    <div class="page-card">
      <div class="section-header" style="margin-bottom: 10px">
        <span class="section-title">
          {{ summary?.can_view_all ? "全员跟进动态流水" : "跟进动态流水" }}
        </span>
      </div>
      <div class="page-toolbar">
        <div class="page-toolbar-left">
          <el-input
            v-model="feedKeyword"
            placeholder="客户名称 / 沟通纪要 / 下一步计划"
            clearable
            style="width: 240px"
            @keyup.enter="searchFeed"
          />
          <el-select
            v-if="summary?.can_view_all"
            v-model="feedEmployeeFilter"
            placeholder="跟进员工"
            clearable
            :value-on-clear="undefined"
            filterable
            style="width: 145px"
            @change="searchFeed"
          >
            <el-option
              v-for="e in summary?.employees || []"
              :key="e.employee_id"
              :label="e.employee_name"
              :value="e.employee_id"
            />
          </el-select>
          <el-select
            v-model="feedTypeFilter"
            placeholder="跟进方式"
            clearable
            style="width: 125px"
            @change="searchFeed"
          >
            <el-option v-for="(label, val) in FOLLOW_TYPE_MAP" :key="val" :label="label" :value="val" />
          </el-select>
          <el-select
            v-model="feedStageFilter"
            placeholder="跟进阶段"
            clearable
            style="width: 125px"
            @change="searchFeed"
          >
            <el-option v-for="(meta, val) in FOLLOW_STAGE_MAP" :key="val" :label="meta.label" :value="val" />
          </el-select>
          <el-button @click="searchFeed">查询</el-button>
          <el-button
            v-if="feedKeyword || feedEmployeeFilter !== undefined || feedTypeFilter || feedStageFilter"
            link
            type="info"
            @click="feedKeyword = ''; feedEmployeeFilter = undefined; feedTypeFilter = ''; feedStageFilter = ''; searchFeed()"
          >
            重置
          </el-button>
        </div>
      </div>

      <el-table :data="feedRows" v-loading="loadingFeed" stripe size="small" empty-text="暂无跟进记录">
        <el-table-column label="跟进时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column prop="employee_name" label="跟进员工" width="95" />
        <el-table-column label="客户名称" min-width="165" show-overflow-tooltip>
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openCustomerDrawer(row.customer_id, row.customer_name)">
              {{ row.customer_name }}
            </el-button>
            <el-tag v-if="row.customer_is_public_pool === 1" size="small" type="success" style="margin-left: 4px">
              公海
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="所属店铺" width="135" show-overflow-tooltip>
          <template #default="{ row }">{{ row.shop_name || (row.customer_is_public_pool ? "公海池" : "-") }}</template>
        </el-table-column>
        <el-table-column label="方式 / 阶段" width="165">
          <template #default="{ row }">
            <div style="display: flex; gap: 4px; flex-wrap: wrap">
              <el-tag size="small" type="primary" effect="plain">
                {{ FOLLOW_TYPE_MAP[row.follow_type] || row.follow_type }}
              </el-tag>
              <el-tag size="small" :type="FOLLOW_STAGE_MAP[row.stage]?.type || 'info'">
                {{ FOLLOW_STAGE_MAP[row.stage]?.label || row.stage }}
              </el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="content" label="沟通纪要" min-width="240" show-overflow-tooltip />
        <el-table-column label="下次跟进 / 计划" min-width="190">
          <template #default="{ row }">
            <div
              v-if="row.next_follow_at"
              :style="{ color: row.is_next_overdue ? 'var(--xc-negative, #dc2626)' : 'var(--xc-text)', fontWeight: row.is_next_overdue ? 600 : 400 }"
            >
              {{ formatDateTime(row.next_follow_at) }}
              <el-tag v-if="row.is_next_overdue" type="danger" size="small" effect="dark" style="margin-left: 4px">
                逾期
              </el-tag>
            </div>
            <div v-if="row.next_plan" style="font-size: 12px; color: var(--xc-text-muted)">
              {{ row.next_plan }}
            </div>
            <span v-if="!row.next_follow_at && !row.next_plan" style="color: var(--xc-text-muted)">-</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="125" fixed="right">
          <template #default="{ row }">
            <el-button link type="info" size="small" @click="openCustomerDrawer(row.customer_id, row.customer_name)">
              时间轴
            </el-button>
            <span v-if="summary?.can_view_all" class="action-sep" aria-hidden="true" />
            <el-button
              v-if="summary?.can_view_all"
              link
              type="danger"
              size="small"
              @click="removeFollowUp(row.id)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="page-pagination">
        <el-pagination
          v-model:current-page="feedPage"
          :page-size="20"
          :total="feedTotal"
          layout="total, prev, pager, next"
          @current-change="loadFeed"
        />
      </div>
    </div>

    <!-- Quick pick customer dialog -->
    <el-dialog v-model="quickPickDialog" title="选择要跟进的客户" width="460px">
      <CustomerPicker
        v-model="quickPickCustomerId"
        placeholder="点击分页搜索选择要跟进的客户"
        @change="onQuickCustomerPicked"
      />
      <template #footer>
        <el-button @click="quickPickDialog = false">取消</el-button>
        <el-button type="primary" @click="confirmQuickPick">打开跟进抽屉</el-button>
      </template>
    </el-dialog>

    <CustomerFollowUpDrawer
      v-model="drawerOpen"
      :customer-id="drawerCustomerId"
      :customer-name="drawerCustomerName"
      @updated="reloadAll"
    />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import CustomerFollowUpDrawer from "@/components/CustomerFollowUpDrawer.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import { partnerApi } from "@/api/partner";
import { useAppStore } from "@/stores/app";
import type { Customer, CustomerFollowUp, FollowUpSummaryResponse } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import { FOLLOW_STAGE_MAP, FOLLOW_TYPE_MAP, formatDateTime } from "@/utils/format";

const router = useRouter();
const appStore = useAppStore();

function formatYmd(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function getPresetRange(preset: "TODAY" | "LAST_7D" | "THIS_MONTH"): [string, string] {
  const now = new Date();
  const end = formatYmd(now);
  if (preset === "TODAY") return [end, end];
  if (preset === "THIS_MONTH") {
    const start = new Date(now.getFullYear(), now.getMonth(), 1);
    return [formatYmd(start), end];
  }
  const start = new Date(now);
  start.setDate(start.getDate() - 6);
  return [formatYmd(start), end];
}

const datePreset = ref<"TODAY" | "LAST_7D" | "THIS_MONTH" | "CUSTOM">("LAST_7D");
const dateRange = ref<[string, string]>(getPresetRange("LAST_7D"));
const shopFilter = ref<number | undefined>(undefined);

const loadingSummary = ref(false);
const summary = ref<FollowUpSummaryResponse | null>(null);

const loadingFeed = ref(false);
const feedRows = ref<CustomerFollowUp[]>([]);
const feedPage = ref(1);
const feedTotal = ref(0);
const feedKeyword = ref("");
const feedEmployeeFilter = ref<number | undefined>(undefined);
const feedTypeFilter = ref("");
const feedStageFilter = ref("");

const drawerOpen = ref(false);
const drawerCustomerId = ref<number | null>(null);
const drawerCustomerName = ref("");

const quickPickDialog = ref(false);
const quickPickCustomerId = ref<number | undefined>(undefined);
const quickPickCustomerName = ref("");

function currentDates(): { start_date?: string; end_date?: string } {
  if (dateRange.value && dateRange.value.length === 2) {
    return { start_date: dateRange.value[0], end_date: dateRange.value[1] };
  }
  return {};
}

function onPresetChange() {
  if (datePreset.value !== "CUSTOM") {
    dateRange.value = getPresetRange(datePreset.value);
    reloadAll();
  }
}

function onCustomDateChange(val: [string, string] | null) {
  if (!val || val.length !== 2) {
    datePreset.value = "LAST_7D";
    dateRange.value = getPresetRange("LAST_7D");
  }
  reloadAll();
}

async function loadSummary() {
  loadingSummary.value = true;
  try {
    summary.value = await partnerApi.getFollowUpSummary({
      ...currentDates(),
      shop_id: shopFilter.value || undefined,
    });
  } finally {
    loadingSummary.value = false;
  }
}

async function loadFeed() {
  loadingFeed.value = true;
  try {
    const res = await partnerApi.listFollowUps({
      page: feedPage.value,
      page_size: 20,
      ...currentDates(),
      shop_id: shopFilter.value || undefined,
      employee_id: feedEmployeeFilter.value || undefined,
      follow_type: feedTypeFilter.value || undefined,
      stage: feedStageFilter.value || undefined,
      keyword: feedKeyword.value.trim() || undefined,
    });
    feedRows.value = res.items;
    feedTotal.value = res.pagination.total;
  } finally {
    loadingFeed.value = false;
  }
}

function searchFeed() {
  feedPage.value = 1;
  loadFeed();
}

function reloadAll() {
  feedPage.value = 1;
  loadSummary();
  loadFeed();
}

function filterFeedByEmployee(employeeId: number) {
  feedEmployeeFilter.value = employeeId;
  searchFeed();
}

function clearEmployeeFilter() {
  feedEmployeeFilter.value = undefined;
  searchFeed();
}

function jumpCustomers(followStatus: string) {
  const query: Record<string, string> = {
    follow_status: followStatus,
    pool_scope: "PRIVATE",
  };
  if (shopFilter.value) {
    query.owner_shop_id = String(shopFilter.value);
  }
  router.push({ path: "/customers", query });
}

function openCustomerDrawer(customerId: number, customerName?: string) {
  drawerCustomerId.value = customerId;
  drawerCustomerName.value = customerName || "";
  drawerOpen.value = true;
}

function openQuickPick() {
  quickPickCustomerId.value = undefined;
  quickPickCustomerName.value = "";
  quickPickDialog.value = true;
}

function onQuickCustomerPicked(customer: Customer | null) {
  quickPickCustomerName.value = customer?.customer_name || "";
}

function confirmQuickPick() {
  if (!quickPickCustomerId.value) {
    ElMessage.warning("请先选择客户");
    return;
  }
  quickPickDialog.value = false;
  openCustomerDrawer(quickPickCustomerId.value, quickPickCustomerName.value);
}

async function removeFollowUp(id: number) {
  if (!(await confirmAction("确认删除该条跟进记录？", "删除跟进记录"))) return;
  await partnerApi.deleteFollowUp(id);
  ElMessage.success("已删除");
  reloadAll();
}

onMounted(() => {
  if (!appStore.shops.length || !appStore.skus.length) {
    appStore.loadBaseOptions().catch(() => {});
  }
  reloadAll();
});
</script>

<style scoped>
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
}
@media (max-width: 1100px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.kpi-card {
  padding: 14px 16px;
  border-radius: var(--xc-radius-md);
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  transition: border-color 140ms var(--xc-ease), background-color 140ms var(--xc-ease);
}
.kpi-card.is-clickable {
  cursor: pointer;
}
.kpi-card.is-clickable:hover {
  border-color: var(--xc-primary);
  background: var(--xc-surface-hover);
}
.kpi-card.is-danger-card {
  border-color: rgba(185, 28, 28, 0.35);
  background: rgba(185, 28, 28, 0.04);
}
.kpi-label {
  font-size: 12px;
  font-weight: 500;
  color: var(--xc-text-muted);
  margin-bottom: 6px;
}
.kpi-value {
  font-size: 24px;
  font-weight: 700;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
  color: var(--xc-text);
}
.kpi-value.is-primary {
  color: var(--el-color-primary);
}
.kpi-value.is-danger {
  color: var(--xc-negative, #dc2626);
}
.kpi-value.is-warning {
  color: var(--el-color-warning);
}
.kpi-sub {
  margin-top: 6px;
  font-size: 11px;
  color: var(--xc-text-muted);
}
.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.section-title {
  font-size: 15px;
  font-weight: 600;
}
.section-sub {
  margin-left: 10px;
  font-size: 12px;
  color: var(--xc-text-muted);
}
</style>
