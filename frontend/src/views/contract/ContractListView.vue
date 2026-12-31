<template>
  <div class="contract-list-page">
    <section v-if="activeTab !== 'TEMPLATES'" class="ct-kpi-grid" aria-label="合同核心指标">
      <div class="ct-kpi-card is-hero">
        <div class="ct-kpi-label">筛选范围合同总额（不含作废/过期）</div>
        <div class="ct-kpi-hero-val tabular">{{ formatMoney(summary.total_amount) }}</div>
        <div class="ct-kpi-sub tabular">
          共 {{ summary.total }} 份合同 · 草稿 {{ summary.draft }} · 已完成 {{ summary.completed }}
        </div>
      </div>

      <button
        type="button"
        class="ct-kpi-card is-clickable"
        :class="{ 'is-active': statusFilter === 'PENDING_REVIEW' }"
        @click="toggleQuickStatus('PENDING_REVIEW')"
      >
        <span class="ct-kpi-label">待主管审核</span>
        <strong class="ct-kpi-val is-warning tabular">{{ summary.pending_review }}</strong>
      </button>

      <button
        type="button"
        class="ct-kpi-card is-clickable"
        :class="{ 'is-active': statusFilter === 'APPROVED' || statusFilter === 'SENT' }"
        @click="toggleQuickStatus('APPROVED')"
      >
        <span class="ct-kpi-label">待双签（定稿/已发）</span>
        <strong class="ct-kpi-val is-primary tabular">{{ summary.awaiting_sign }}</strong>
      </button>

      <button
        type="button"
        class="ct-kpi-card is-clickable"
        :class="{ 'is-active': statusFilter === 'EXECUTING' }"
        @click="toggleQuickStatus('EXECUTING')"
      >
        <span class="ct-kpi-label">履约执行中</span>
        <strong class="ct-kpi-val is-positive tabular">{{ summary.executing }}</strong>
      </button>

      <button
        type="button"
        class="ct-kpi-card is-clickable"
        :class="{ 'is-active': statusFilter === 'SIGNED' }"
        @click="toggleQuickStatus('SIGNED')"
      >
        <span class="ct-kpi-label">已双签待执行</span>
        <strong class="ct-kpi-val tabular">{{ summary.signed }}</strong>
      </button>
    </section>

    <section class="page-card">
      <el-tabs v-model="activeTab" @tab-change="onTabChange">
        <el-tab-pane
          v-if="authStore.canViewSalesContracts"
          label="销售合同"
          name="SALES"
        />
        <el-tab-pane
          v-if="authStore.canViewPurchaseContracts"
          label="采购合同"
          name="PURCHASE"
        />
        <el-tab-pane
          v-if="canManageTemplates"
          label="合同模板"
          name="TEMPLATES"
        />
      </el-tabs>

      <template v-if="activeTab === 'SALES' || activeTab === 'PURCHASE'">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="keyword"
              :placeholder="
                activeTab === 'SALES'
                  ? '搜合同号 / 标题 / 客户名称'
                  : '搜合同号 / 标题 / 供应商名称'
              "
              clearable
              prefix-icon="Search"
              class="ct-search-input"
              @input="debouncedSearch.trigger()"
              @keyup.enter="handleSearch"
              @clear="handleSearch"
            />
            <el-select
              v-model="statusFilter"
              placeholder="合同状态"
              clearable
              class="ct-filter-sm"
              @change="handleSearch"
            >
              <el-option
                v-for="(meta, key) in CONTRACT_STATUS_MAP"
                :key="key"
                :label="meta.label"
                :value="key"
              />
            </el-select>
            <el-select
              v-model="typeFilter"
              placeholder="合同类型"
              clearable
              class="ct-filter-sm"
              @change="handleSearch"
            >
              <el-option
                v-for="(meta, key) in CONTRACT_TYPE_MAP"
                :key="key"
                :label="meta.label"
                :value="key"
              />
            </el-select>
            <el-date-picker
              v-model="dateRange"
              type="daterange"
              value-format="YYYY-MM-DD"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              class="ct-filter-date"
              @change="handleSearch"
            />
            <el-button @click="handleSearch">查询</el-button>
            <el-button v-if="hasActiveFilters" link type="info" @click="resetFilters">
              重置
            </el-button>
          </div>

          <div class="page-toolbar-actions">
            <el-button
              v-if="activeTab === 'SALES' && authStore.canWriteSalesContracts"
              type="primary"
              icon="Plus"
              @click="goCreate('SALES')"
            >
              新建销售合同
            </el-button>
            <el-button
              v-if="activeTab === 'PURCHASE' && authStore.canWritePurchaseContracts"
              type="primary"
              icon="Plus"
              @click="goCreate('PURCHASE')"
            >
              新建采购合同
            </el-button>
          </div>
        </div>

        <el-table
          :data="contracts"
          v-loading="loading"
          border
          stripe
          size="small"
          empty-text="暂无符合条件的合同记录"
        >
          <el-table-column label="合同编号 / 标题" min-width="230">
            <template #default="{ row }">
              <div class="ct-no-row">
                <el-button
                  link
                  type="primary"
                  size="small"
                  class="mono ct-no-link"
                  @click="openDetail(row.id)"
                >
                  {{ row.contract_no }}
                </el-button>
                <el-tag
                  v-if="row.has_signed_file"
                  size="small"
                  type="success"
                  effect="plain"
                >
                  已归档
                </el-tag>
              </div>
              <div class="ct-title-sub" :title="row.title">{{ row.title }}</div>
            </template>
          </el-table-column>

          <el-table-column
            :label="activeTab === 'SALES' ? '客户' : '供应商'"
            min-width="165"
            show-overflow-tooltip
          >
            <template #default="{ row }">
              <span class="ct-counterparty">{{ row.counterparty_name || "-" }}</span>
              <div v-if="activeTab === 'SALES' && row.shop_name" class="ct-sub-muted">
                {{ row.shop_name }}
              </div>
            </template>
          </el-table-column>

          <el-table-column label="类型 / 税费" width="125">
            <template #default="{ row }">
              <el-tag
                :type="CONTRACT_TYPE_MAP[row.contract_type]?.type || 'info'"
                size="small"
                effect="plain"
              >
                {{ CONTRACT_TYPE_MAP[row.contract_type]?.label || row.contract_type }}
              </el-tag>
              <div class="ct-sub-muted">
                {{
                  row.tax_mode === "TAX_EXCLUDED"
                    ? "未税"
                    : `含税 ${Number(row.tax_rate || 0)}%`
                }}
              </div>
            </template>
          </el-table-column>

          <el-table-column label="合同金额" width="125" align="right" class-name="tabular">
            <template #default="{ row }">
              <strong>{{ formatMoney(row.total_amount) }}</strong>
              <div class="ct-sub-muted">
                {{ CONTRACT_SETTLEMENT_TYPE_MAP[row.settlement_type] || row.settlement_type }}
              </div>
            </template>
          </el-table-column>

          <el-table-column label="执行进度" width="145" align="right" class-name="tabular">
            <template #default="{ row }">
              <div class="exec-cell">
                <span>{{ formatMoney(row.executed_amount) }}</span>
                <span class="ct-sub-muted">
                  {{ row.linked_order_count || 0 }} 笔 · {{ Number(row.execution_rate || 0).toFixed(0) }}%
                </span>
              </div>
              <el-progress
                :percentage="Math.min(100, Math.max(0, Number(row.execution_rate || 0)))"
                :stroke-width="4"
                :show-text="false"
                color="var(--xc-primary)"
              />
            </template>
          </el-table-column>

          <el-table-column label="状态" width="115" align="center">
            <template #default="{ row }">
              <el-tag
                :type="CONTRACT_STATUS_MAP[row.status]?.type || 'info'"
                size="small"
              >
                {{ CONTRACT_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="签约日 / 创建" width="145" class-name="tabular">
            <template #default="{ row }">
              <div>{{ row.sign_date || "待签定" }}</div>
              <div class="ct-sub-muted">{{ formatDateTime(row.created_at).slice(0, 16) }}</div>
            </template>
          </el-table-column>

          <el-table-column label="经办人" width="90" show-overflow-tooltip>
            <template #default="{ row }">{{ row.employee_name || "-" }}</template>
          </el-table-column>

          <el-table-column
            label="操作"
            width="195"
            align="center"
            :fixed="isCompactViewport ? false : 'right'"
          >
            <template #default="{ row }">
              <div class="ct-row-actions">
                <el-button link type="primary" size="small" @click="openDetail(row.id)">
                  查看
                </el-button>
                <el-button
                  v-if="row.status === 'DRAFT' && canWriteDirection(row.direction)"
                  link
                  type="primary"
                  size="small"
                  @click="goEdit(row.id)"
                >
                  编辑
                </el-button>
                <el-button link type="info" size="small" @click="goPrint(row.id)">
                  打印
                </el-button>
                <el-button
                  v-if="canWriteDirection(row.direction)"
                  link
                  type="info"
                  size="small"
                  :loading="rowLock.isBusy(row.id)"
                  @click="handleDuplicate(row)"
                >
                  复制
                </el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>

        <div class="page-pagination">
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="pageSize"
            :page-sizes="[20, 50, 100]"
            :total="total"
            layout="total, sizes, prev, pager, next"
            @current-change="loadContracts"
            @size-change="handleSearch"
          />
        </div>
      </template>

      <template v-else-if="activeTab === 'TEMPLATES'">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-select
              v-model="tplDirectionFilter"
              placeholder="全部方向"
              clearable
              class="ct-filter-sm"
              @change="loadTemplates"
            >
              <el-option
                v-if="authStore.canApproveSalesContracts"
                label="销售合同"
                value="SALES"
              />
              <el-option
                v-if="authStore.canApprovePurchaseContracts"
                label="采购合同"
                value="PURCHASE"
              />
            </el-select>
            <el-button @click="loadTemplates">刷新</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="openTemplateDialog(null)">
              新建合同模板
            </el-button>
          </div>
        </div>

        <el-table
          :data="filteredTemplates"
          v-loading="tplLoading"
          border
          stripe
          size="small"
          empty-text="暂无合同模板"
        >
          <el-table-column prop="template_code" label="模板编码" width="180" class-name="mono" />
          <el-table-column prop="template_name" label="模板名称" min-width="200" show-overflow-tooltip />
          <el-table-column label="方向" width="95" align="center">
            <template #default="{ row }">
              <el-tag :type="CONTRACT_DIRECTION_MAP[row.direction]?.type || 'info'" size="small">
                {{ CONTRACT_DIRECTION_MAP[row.direction]?.label || row.direction }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="适用类型" width="100" align="center">
            <template #default="{ row }">
              <el-tag :type="CONTRACT_TYPE_MAP[row.contract_type]?.type || 'info'" size="small" effect="plain">
                {{ CONTRACT_TYPE_MAP[row.contract_type]?.label || row.contract_type }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="title_text" label="默认合同标题" min-width="190" show-overflow-tooltip />
          <el-table-column label="条款数" width="80" align="right" class-name="tabular">
            <template #default="{ row }">{{ row.clauses?.length || 0 }} 条</template>
          </el-table-column>
          <el-table-column label="默认 / 状态" width="130" align="center">
            <template #default="{ row }">
              <div class="ct-row-actions">
                <el-tag v-if="row.is_default === 1" size="small" type="primary">默认</el-tag>
                <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small" effect="plain">
                  {{ row.status === 1 ? "启用" : "停用" }}
                </el-tag>
              </div>
            </template>
          </el-table-column>
          <el-table-column
            label="操作"
            width="100"
            align="center"
            :fixed="isCompactViewport ? false : 'right'"
          >
            <template #default="{ row }">
              <el-button
                v-if="canApproveDirection(row.direction)"
                link
                type="primary"
                size="small"
                @click="openTemplateDialog(row)"
              >
                编辑
              </el-button>
              <span v-else class="ct-sub-muted">只读</span>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </section>

    <ContractDetailDrawer
      v-model="detailDrawerOpen"
      :contract-id="detailContractId"
      @updated="loadContracts"
    />

    <el-dialog
      v-model="tplDialogOpen"
      :title="editingTemplateId ? '编辑合同模板' : '新建合同模板'"
      width="min(760px, 96vw)"
      top="5vh"
      destroy-on-close
    >
      <el-form :model="tplForm" label-width="96px" size="small">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="模板编码" required>
              <el-input
                v-model="tplForm.template_code"
                :disabled="Boolean(editingTemplateId)"
                maxlength="64"
                placeholder="如 SALES_SPOT_CUSTOM"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="模板名称" required>
              <el-input
                v-model="tplForm.template_name"
                maxlength="128"
                placeholder="如 标准出口原料购销模板"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :xs="24" :sm="8">
            <el-form-item label="合同方向" required>
              <el-select
                v-model="tplForm.direction"
                :disabled="Boolean(editingTemplateId)"
                style="width: 100%"
              >
                <el-option
                  v-if="authStore.canApproveSalesContracts"
                  label="销售合同"
                  value="SALES"
                />
                <el-option
                  v-if="authStore.canApprovePurchaseContracts"
                  label="采购合同"
                  value="PURCHASE"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="适用类型" required>
              <el-select
                v-model="tplForm.contract_type"
                :disabled="Boolean(editingTemplateId)"
                style="width: 100%"
              >
                <el-option
                  v-for="(meta, key) in CONTRACT_TYPE_MAP"
                  :key="key"
                  :label="meta.label"
                  :value="key"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="默认税费" required>
              <el-select v-model="tplForm.default_tax_mode" style="width: 100%">
                <el-option
                  v-for="(label, key) in CONTRACT_TAX_MODE_MAP"
                  :key="key"
                  :label="label"
                  :value="key"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="默认合同标题" required>
          <el-input
            v-model="tplForm.title_text"
            maxlength="255"
            placeholder="合同正文居中大标题"
          />
        </el-form-item>

        <el-row :gutter="12">
          <el-col :xs="12" :sm="12">
            <el-form-item label="设为默认">
              <el-switch
                v-model="tplForm.is_default"
                :active-value="1"
                :inactive-value="0"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="12" :sm="12">
            <el-form-item label="模板状态">
              <el-switch
                v-model="tplForm.status"
                :active-value="1"
                :inactive-value="0"
                active-text="启用"
                inactive-text="停用"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <div class="tpl-clauses-header">
          <span class="tpl-clauses-title">标准合同条款（{{ tplForm.clauses.length }} 条）</span>
          <el-button size="small" type="primary" plain icon="Plus" @click="addTplClause">
            新增条款
          </el-button>
        </div>

        <div class="tpl-clauses-list">
          <div
            v-for="(cl, idx) in tplForm.clauses"
            :key="idx"
            class="tpl-clause-item"
          >
            <div class="tpl-clause-head">
              <el-input
                v-model="cl.title"
                size="small"
                maxlength="128"
                placeholder="条款标题，如：一、质量标准与COA检验验收"
                style="flex: 1"
              />
              <el-button
                size="small"
                text
                icon="ArrowUp"
                :disabled="idx === 0"
                @click="moveTplClause(idx, -1)"
              />
              <el-button
                size="small"
                text
                icon="ArrowDown"
                :disabled="idx === tplForm.clauses.length - 1"
                @click="moveTplClause(idx, 1)"
              />
              <el-button
                size="small"
                text
                type="danger"
                icon="Delete"
                :disabled="tplForm.clauses.length <= 1"
                @click="tplForm.clauses.splice(idx, 1)"
              />
            </div>
            <el-input
              v-model="cl.body"
              type="textarea"
              :rows="2"
              maxlength="4000"
              placeholder="条款正文内容"
            />
          </div>
        </div>
      </el-form>

      <template #footer>
        <el-button @click="tplDialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="savingTpl" @click="saveTemplate">
          {{ editingTemplateId ? "保存修改" : "创建模板" }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { contractApi } from "@/api/contract";
import ContractDetailDrawer from "@/components/ContractDetailDrawer.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import {
  CONTRACT_DIRECTION_MAP,
  CONTRACT_SETTLEMENT_TYPE_MAP,
  CONTRACT_STATUS_MAP,
  CONTRACT_TAX_MODE_MAP,
  CONTRACT_TYPE_MAP,
} from "@/constants/enums";
import { useAuthStore } from "@/stores/auth";
import type {
  ContractClause,
  ContractDirection,
  ContractListSummary,
  ContractStatus,
  ContractSummary,
  ContractTaxMode,
  ContractTemplate,
  ContractType,
} from "@/types/api";
import { rethrowUnexpectedError } from "@/utils/contract";
import { formatDateTime, formatMoney } from "@/utils/format";

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();
const listLoader = useLatestAsync();
const tplLoader = useLatestAsync();
const rowLock = useActionLock();

const compactQuery =
  typeof window !== "undefined" ? window.matchMedia("(max-width: 900px)") : null;
const isCompactViewport = ref(compactQuery?.matches ?? false);
function onCompactViewportChange(ev: MediaQueryListEvent) {
  isCompactViewport.value = ev.matches;
}

const canManageTemplates = computed(
  () => authStore.canApproveSalesContracts || authStore.canApprovePurchaseContracts,
);

type TabName = "SALES" | "PURCHASE" | "TEMPLATES";

function resolveDefaultTab(): TabName {
  if (authStore.canViewSalesContracts) return "SALES";
  if (authStore.canViewPurchaseContracts) return "PURCHASE";
  return "TEMPLATES";
}

const activeTab = ref<TabName>(resolveDefaultTab());

const loading = ref(false);
const keyword = ref("");
const statusFilter = ref<ContractStatus | undefined>(undefined);
const typeFilter = ref<ContractType | undefined>(undefined);
const dateRange = ref<[string, string] | null>(null);
const page = ref(1);
const pageSize = ref(20);
const total = ref(0);
const contracts = ref<ContractSummary[]>([]);
const summary = reactive<ContractListSummary>({
  total: 0,
  draft: 0,
  pending_review: 0,
  awaiting_sign: 0,
  signed: 0,
  executing: 0,
  completed: 0,
  total_amount: "0.00",
});

const detailDrawerOpen = ref(false);
const detailContractId = ref<number | null>(null);

const tplLoading = ref(false);
const tplDirectionFilter = ref<ContractDirection | undefined>(undefined);
const templates = ref<ContractTemplate[]>([]);
const tplDialogOpen = ref(false);
const editingTemplateId = ref<number | null>(null);
const savingTpl = ref(false);

const tplForm = reactive<{
  template_code: string;
  template_name: string;
  direction: ContractDirection;
  contract_type: ContractType;
  title_text: string;
  default_tax_mode: ContractTaxMode;
  is_default: number;
  status: number;
  clauses: ContractClause[];
}>({
  template_code: "",
  template_name: "",
  direction: "SALES",
  contract_type: "SPOT",
  title_text: "",
  default_tax_mode: "TAX_INCLUDED_13",
  is_default: 0,
  status: 1,
  clauses: [{ title: "一、质量标准", body: "" }],
});

const hasActiveFilters = computed(() =>
  Boolean(
    keyword.value.trim() ||
      statusFilter.value ||
      typeFilter.value ||
      (dateRange.value && dateRange.value.length === 2),
  ),
);

const filteredTemplates = computed(() => {
  if (!tplDirectionFilter.value) return templates.value;
  return templates.value.filter((t) => t.direction === tplDirectionFilter.value);
});

function canWriteDirection(dir: ContractDirection): boolean {
  return dir === "SALES"
    ? authStore.canWriteSalesContracts
    : authStore.canWritePurchaseContracts;
}

function canApproveDirection(dir: ContractDirection): boolean {
  return dir === "SALES"
    ? authStore.canApproveSalesContracts
    : authStore.canApprovePurchaseContracts;
}

async function loadContracts() {
  if (activeTab.value === "TEMPLATES") return;
  loading.value = true;
  const { seq, signal } = listLoader.next();
  try {
    const res = await contractApi.list(
      {
        direction: activeTab.value,
        status: statusFilter.value,
        contract_type: typeFilter.value,
        keyword: keyword.value.trim() || undefined,
        start_date: dateRange.value?.[0] || undefined,
        end_date: dateRange.value?.[1] || undefined,
        page: page.value,
        page_size: pageSize.value,
      },
      { signal },
    );
    if (!listLoader.isLatest(seq)) return;
    contracts.value = res.items;
    total.value = res.pagination.total;
    if (res.summary) {
      Object.assign(summary, res.summary);
    }
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    if (listLoader.isLatest(seq)) loading.value = false;
  }
}

async function loadTemplates() {
  if (!canManageTemplates.value) return;
  tplLoading.value = true;
  const { seq, signal } = tplLoader.next();
  try {
    const res = await contractApi.listTemplates(
      { direction: tplDirectionFilter.value },
      { signal },
    );
    if (!tplLoader.isLatest(seq)) return;
    templates.value = res;
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    if (tplLoader.isLatest(seq)) tplLoading.value = false;
  }
}

function handleSearch() {
  page.value = 1;
  loadContracts();
}

const debouncedSearch = useDebouncedFn(handleSearch, 280);

function resetFilters() {
  keyword.value = "";
  statusFilter.value = undefined;
  typeFilter.value = undefined;
  dateRange.value = null;
  handleSearch();
}

function toggleQuickStatus(status: ContractStatus) {
  statusFilter.value = statusFilter.value === status ? undefined : status;
  handleSearch();
}

function onTabChange() {
  page.value = 1;
  if (activeTab.value === "TEMPLATES") {
    loadTemplates();
  } else {
    statusFilter.value = undefined;
    loadContracts();
  }
}

function openDetail(id: number) {
  detailContractId.value = id;
  detailDrawerOpen.value = true;
}

function goCreate(dir: ContractDirection) {
  router.push({ path: "/contracts/editor", query: { direction: dir } });
}

function goEdit(id: number) {
  router.push(`/contracts/editor/${id}`);
}

function goPrint(id: number) {
  router.push(`/contracts/${id}/print`);
}

async function handleDuplicate(row: ContractSummary) {
  await rowLock.runLocked(row.id, async () => {
    try {
      const cloned = await contractApi.duplicate(row.id);
      ElMessage.success(`已复制为新草稿 ${cloned.contract_no}`);
      await loadContracts();
      router.push(`/contracts/editor/${cloned.id}`);
    } catch (err) {
      rethrowUnexpectedError(err);
    }
  });
}

function openTemplateDialog(tpl: ContractTemplate | null) {
  if (tpl) {
    editingTemplateId.value = tpl.id;
    tplForm.template_code = tpl.template_code;
    tplForm.template_name = tpl.template_name;
    tplForm.direction = tpl.direction;
    tplForm.contract_type = tpl.contract_type;
    tplForm.title_text = tpl.title_text;
    tplForm.default_tax_mode = tpl.default_tax_mode;
    tplForm.is_default = tpl.is_default;
    tplForm.status = tpl.status;
    tplForm.clauses = tpl.clauses.length
      ? tpl.clauses.map((c) => ({ title: c.title, body: c.body }))
      : [{ title: "一、质量标准", body: "" }];
  } else {
    editingTemplateId.value = null;
    tplForm.template_code = "";
    tplForm.template_name = "";
    tplForm.direction = authStore.canApproveSalesContracts ? "SALES" : "PURCHASE";
    tplForm.contract_type = "SPOT";
    tplForm.title_text =
      tplForm.direction === "SALES"
        ? "植物提取物及生物原料购销合同"
        : "原料采购合同";
    tplForm.default_tax_mode = "TAX_INCLUDED_13";
    tplForm.is_default = 0;
    tplForm.status = 1;
    tplForm.clauses = [{ title: "一、质量标准与COA检验验收", body: "" }];
  }
  tplDialogOpen.value = true;
}

function addTplClause() {
  tplForm.clauses.push({
    title: `第 ${tplForm.clauses.length + 1} 条`,
    body: "",
  });
}

function moveTplClause(idx: number, delta: number) {
  const target = idx + delta;
  if (target < 0 || target >= tplForm.clauses.length) return;
  const copy = [...tplForm.clauses];
  const [item] = copy.splice(idx, 1);
  copy.splice(target, 0, item);
  tplForm.clauses = copy;
}

async function saveTemplate() {
  if (!tplForm.template_code.trim() || !tplForm.template_name.trim() || !tplForm.title_text.trim()) {
    ElMessage.warning("请完整填写模板编码、模板名称和默认合同标题");
    return;
  }
  const cleanClauses = tplForm.clauses
    .map((c) => ({ title: c.title.trim(), body: c.body.trim() }))
    .filter((c) => c.title && c.body);
  if (!cleanClauses.length) {
    ElMessage.warning("请至少填写一条完整的合同条款（含标题和正文）");
    return;
  }

  savingTpl.value = true;
  try {
    if (editingTemplateId.value) {
      await contractApi.updateTemplate(editingTemplateId.value, {
        template_name: tplForm.template_name.trim(),
        title_text: tplForm.title_text.trim(),
        default_tax_mode: tplForm.default_tax_mode,
        clauses: cleanClauses,
        is_default: tplForm.is_default,
        status: tplForm.status,
      });
      ElMessage.success("合同模板已更新");
    } else {
      await contractApi.createTemplate({
        template_code: tplForm.template_code.trim(),
        template_name: tplForm.template_name.trim(),
        direction: tplForm.direction,
        contract_type: tplForm.contract_type,
        title_text: tplForm.title_text.trim(),
        default_tax_mode: tplForm.default_tax_mode,
        clauses: cleanClauses,
        is_default: tplForm.is_default,
        status: tplForm.status,
      });
      ElMessage.success("合同模板已创建");
    }
    tplDialogOpen.value = false;
    await loadTemplates();
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    savingTpl.value = false;
  }
}

function handleRouteQuery() {
  const rawDir = typeof route.query.direction === "string" ? route.query.direction.toUpperCase() : "";
  if (rawDir === "SALES" && authStore.canViewSalesContracts) {
    activeTab.value = "SALES";
  } else if (rawDir === "PURCHASE" && authStore.canViewPurchaseContracts) {
    activeTab.value = "PURCHASE";
  }
  const rawId = typeof route.query.contract_id === "string" ? Number(route.query.contract_id) : NaN;
  if (Number.isFinite(rawId) && rawId > 0) {
    openDetail(rawId);
    router.replace({ path: route.path });
  }
}

watch(
  () => [route.query.contract_id, route.query.direction],
  () => handleRouteQuery(),
);

onMounted(() => {
  compactQuery?.addEventListener("change", onCompactViewportChange);
  handleRouteQuery();
  if (activeTab.value === "TEMPLATES") {
    loadTemplates();
  } else {
    loadContracts();
  }
});

onUnmounted(() => {
  compactQuery?.removeEventListener("change", onCompactViewportChange);
});
</script>

<style scoped>
.contract-list-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.ct-kpi-grid {
  display: grid;
  grid-template-columns: 1.5fr repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.ct-kpi-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 6px;
  padding: 14px 16px;
  border-radius: var(--xc-card-radius);
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  box-shadow: var(--xc-card-shadow);
  text-align: left;
  font-family: inherit;
  transition: border-color 140ms var(--xc-ease), background-color 140ms var(--xc-ease);
}

.ct-kpi-card.is-hero {
  border-left: 3px solid var(--xc-primary);
}

.ct-kpi-card.is-clickable {
  cursor: pointer;
}

.ct-kpi-card.is-clickable:hover,
.ct-kpi-card.is-active {
  border-color: var(--xc-primary);
  background: var(--xc-primary-soft);
}

.ct-kpi-label {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.ct-kpi-hero-val {
  font-size: 22px;
  font-weight: 700;
  color: var(--xc-text);
  line-height: 1.25;
}

.ct-kpi-sub {
  font-size: 11.5px;
  color: var(--xc-text-secondary);
}

.ct-kpi-val {
  font-size: 22px;
  font-weight: 600;
  color: var(--xc-text);
  line-height: 1.2;
}

.ct-kpi-val.is-primary {
  color: var(--xc-primary);
}

.ct-kpi-val.is-warning {
  color: var(--xc-warning);
}

.ct-kpi-val.is-positive {
  color: var(--xc-positive);
}

.ct-search-input {
  width: 240px;
}

.ct-filter-sm {
  width: 128px;
}

.ct-filter-date {
  width: 230px;
}

.ct-no-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.ct-no-link {
  font-weight: 600;
  padding: 0;
}

.ct-title-sub {
  margin-top: 2px;
  font-size: 12px;
  color: var(--xc-text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ct-counterparty {
  font-weight: 500;
  color: var(--xc-text);
}

.ct-sub-muted {
  font-size: 11.5px;
  color: var(--xc-text-muted);
  line-height: 1.35;
}

.exec-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  margin-bottom: 4px;
}

.ct-row-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: nowrap;
}

.ct-row-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.tpl-clauses-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 8px 0 10px;
}

.tpl-clauses-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}

.tpl-clauses-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 360px;
  overflow-y: auto;
  padding-right: 4px;
}

.tpl-clause-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px;
  border-radius: 8px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-muted);
}

.tpl-clause-head {
  display: flex;
  align-items: center;
  gap: 4px;
}

.tpl-clause-head :deep(.el-button + .el-button) {
  margin-left: 0;
}

@media (max-width: 1100px) {
  .ct-kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .ct-kpi-card.is-hero {
    grid-column: span 2;
  }
}

@media (max-width: 760px) {
  .ct-search-input,
  .ct-filter-sm,
  .ct-filter-date {
    width: 100%;
  }
}
</style>
