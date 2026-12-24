<template>
  <div class="customer-picker-field">
    <div
      class="picker-trigger"
      :class="{ 'is-small': size === 'small', 'has-value': Boolean(modelValue) }"
      @click="openDialog"
    >
      <div class="trigger-main">
        <template v-if="modelValue">
          <span class="selected-name">{{ displayLabel }}</span>
          <el-tag
            v-if="selectedObj?.settlement_type === 'MONTHLY'"
            size="small"
            type="warning"
            effect="plain"
          >
            月结
          </el-tag>
          <el-tag
            v-if="selectedObj && (selectedObj.is_public_pool === 1 || selectedObj.customer_type === 3)"
            size="small"
            type="success"
            effect="plain"
          >
            公海
          </el-tag>
        </template>
        <span v-else class="trigger-placeholder">{{ placeholder || "点击搜索选择客户" }}</span>
      </div>
      <div class="trigger-actions" @click.stop>
        <el-button
          v-if="clearable && modelValue"
          link
          type="info"
          size="small"
          @click="clearSelection"
        >
          清除
        </el-button>
        <el-button type="primary" link size="small" @click="openDialog">
          {{ modelValue ? "更换" : "选择" }}
        </el-button>
      </div>
    </div>

    <el-dialog
      v-model="dialogOpen"
      title="选择客户（支持按名称 / 手机 / 信用代码 / 关注商品分页检索）"
      width="900px"
      top="6vh"
      append-to-body
      destroy-on-close
      @open="onDialogOpen"
    >
      <div class="dialog-toolbar">
        <el-input
          ref="searchInputRef"
          v-model="keyword"
          placeholder="搜索客户名称 / 信用代码 / 联系电话 / 关注商品..."
          clearable
          prefix-icon="Search"
          style="flex: 1"
          @input="debouncedSearch.trigger()"
          @keyup.enter="searchNow"
        />
        <el-select
          v-model="poolScope"
          placeholder="客户范围"
          style="width: 120px"
          @change="searchNow"
        >
          <el-option label="全部可见" value="ALL" />
          <el-option label="本店/我的" value="PRIVATE" />
          <el-option label="公海客户" value="PUBLIC" />
        </el-select>
        <el-select
          v-model="levelFilter"
          placeholder="等级"
          clearable
          style="width: 110px"
          @change="searchNow"
        >
          <el-option label="普通客户" value="NORMAL" />
          <el-option label="VIP 客户" value="VIP" />
          <el-option label="SVIP 大客户" value="SVIP" />
        </el-select>
        <el-button type="primary" @click="searchNow">查询</el-button>
      </div>

      <el-table
        :data="rows"
        v-loading="loading"
        size="small"
        height="400"
        border
        stripe
        highlight-current-row
        empty-text="没有找到符合条件的客户"
        @row-click="selectRow"
      >
        <el-table-column label="客户名称" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <div style="display: flex; align-items: center; gap: 6px">
              <strong>{{ row.customer_name }}</strong>
              <el-tag v-if="row.is_public_pool === 1 || row.customer_type === 3" size="small" type="success">
                公海
              </el-tag>
              <el-tag :type="CUSTOMER_LEVEL_MAP[row.level]?.type || 'info'" size="small" effect="plain">
                {{ CUSTOMER_LEVEL_MAP[row.level]?.label || row.level }}
              </el-tag>
            </div>
            <div v-if="row.interested_products?.length" style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
              关注：{{ row.interested_products.slice(0, 3).map(cleanInterestedProductLabel).join("、") }}
              <template v-if="row.interested_products.length > 3">等{{ row.interested_products.length }}项</template>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="归属店铺" width="130" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.is_public_pool === 1 || row.customer_type === 3 ? "公海池" : row.owner_shop_name || "-" }}
          </template>
        </el-table-column>
        <el-table-column label="联系人 / 电话" width="155" show-overflow-tooltip>
          <template #default="{ row }">
            <div>{{ row.contact_person || "-" }}</div>
            <div style="font-size: 11px; color: var(--xc-text-muted)">{{ row.phone || "-" }}</div>
          </template>
        </el-table-column>
        <el-table-column label="结算 / 欠款" width="155" align="right">
          <template #default="{ row }">
            <el-tag v-if="row.settlement_type === 'MONTHLY'" type="warning" size="small">
              月结 · 次月{{ row.monthly_due_day === 31 ? "底" : `${row.monthly_due_day || 15}日` }}
            </el-tag>
            <el-tag v-else type="info" size="small" effect="plain">现结</el-tag>
            <div
              v-if="Number(row.unpaid_amount || 0) > 0"
              style="font-size: 11px; margin-top: 2px"
              :style="{ color: row.has_overdue || row.is_over_limit ? 'var(--xc-negative)' : 'var(--xc-text-muted)' }"
            >
              欠款 {{ formatMoney(row.unpaid_amount) }}
              <template v-if="row.has_overdue">（逾期）</template>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90" align="center" fixed="right">
          <template #default="{ row }">
            <el-tooltip
              v-if="isPublicRowBlocked(row)"
              content="公海客户需先认领到本店后才能下单/寄样"
              placement="left"
            >
              <el-button type="info" link size="small" disabled>需先认领</el-button>
            </el-tooltip>
            <el-button v-else type="primary" link size="small" @click.stop="selectRow(row)">
              {{ modelValue === row.id ? "当前" : "选择" }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="dialog-pagination">
        <el-pagination
          v-model:current-page="page"
          :page-size="20"
          :total="total"
          layout="total, prev, pager, next"
          small
          @current-change="loadRows"
        />
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { ElMessage, type InputInstance } from "element-plus";
import { partnerApi } from "@/api/partner";
import { useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import type { Customer } from "@/types/api";
import { cleanInterestedProductLabel, CUSTOMER_LEVEL_MAP, formatMoney } from "@/utils/format";

const props = withDefaults(
  defineProps<{
    modelValue?: number;
    placeholder?: string;
    clearable?: boolean;
    settlementFilter?: "PREPAID" | "MONTHLY";
    size?: "small" | "default";
    defaultPoolScope?: "ALL" | "PRIVATE" | "PUBLIC";
    disablePublic?: boolean;
  }>(),
  {
    clearable: true,
    size: "default",
    defaultPoolScope: "ALL",
    disablePublic: false,
  },
);

const emit = defineEmits<{
  (e: "update:modelValue", value: number | undefined): void;
  (e: "change", customer: Customer | null): void;
}>();

const appStore = useAppStore();
const listLoader = useLatestAsync();
const detailLoader = useLatestAsync();

const dialogOpen = ref(false);
const searchInputRef = ref<InputInstance>();
const loading = ref(false);
const keyword = ref("");
const poolScope = ref<"ALL" | "PRIVATE" | "PUBLIC">(props.defaultPoolScope);
const levelFilter = ref("");
const page = ref(1);
const total = ref(0);
const rows = ref<Customer[]>([]);
const selectedObj = ref<Customer | null>(null);

watch(
  () => props.modelValue,
  async (val) => {
    if (!val) {
      detailLoader.cancel();
      selectedObj.value = null;
      return;
    }
    if (selectedObj.value?.id === val) return;
    const fromStore = appStore.customerMap.get(val);
    if (fromStore) {
      selectedObj.value = fromStore;
      return;
    }
    // Hydrate selected customer when outside the top-100 appStore cache
    const res = await detailLoader
      .run((signal) => partnerApi.getCustomer(val, { silent: true, signal }))
      .catch(() => ({ latest: false as const, data: undefined }));
    if (res.latest && res.data && props.modelValue === val) {
      selectedObj.value = res.data;
    }
  },
  { immediate: true },
);

const displayLabel = computed(() => {
  if (!props.modelValue) return "";
  if (selectedObj.value?.id === props.modelValue) {
    return `${selectedObj.value.customer_name}${selectedObj.value.phone ? ` (${selectedObj.value.phone})` : ""}`;
  }
  return appStore.customerName(props.modelValue);
});

async function loadRows() {
  loading.value = true;
  const { seq, signal } = listLoader.next();
  try {
    const res = await partnerApi.listCustomers(
      {
        page: page.value,
        page_size: 20,
        keyword: keyword.value.trim() || undefined,
        pool_scope: poolScope.value === "ALL" ? undefined : poolScope.value,
        level: levelFilter.value || undefined,
        settlement_type: props.settlementFilter || undefined,
      },
      { signal },
    );
    if (!listLoader.isLatest(seq)) return;
    rows.value = res.items;
    total.value = res.pagination.total;
  } catch {
    // Aborted or handled by interceptor
  } finally {
    if (listLoader.isLatest(seq)) {
      loading.value = false;
    }
  }
}

function searchNow() {
  page.value = 1;
  loadRows();
}

const debouncedSearch = useDebouncedFn(searchNow, 250);

function openDialog() {
  dialogOpen.value = true;
}

function isPublicRowBlocked(row: Customer): boolean {
  return Boolean(props.disablePublic && (row.is_public_pool === 1 || row.customer_type === 3));
}

function onDialogOpen() {
  poolScope.value = props.defaultPoolScope;
  page.value = 1;
  loadRows();
  nextTick(() => {
    searchInputRef.value?.focus();
  });
}

function selectRow(row: Customer) {
  if (isPublicRowBlocked(row)) {
    ElMessage.warning("公海客户不可直接下单/寄样，请先在客户管理中认领后再操作");
    return;
  }
  selectedObj.value = row;
  emit("update:modelValue", row.id);
  emit("change", row);
  dialogOpen.value = false;
}

function clearSelection() {
  selectedObj.value = null;
  emit("update:modelValue", undefined);
  emit("change", null);
}
</script>

<style scoped>
.customer-picker-field {
  width: 100%;
}
.picker-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-height: 32px;
  padding: 2px 10px;
  border-radius: 4px;
  border: 1px solid var(--el-border-color);
  background: var(--el-fill-color-blank);
  cursor: pointer;
  transition: border-color 0.15s ease;
  box-sizing: border-box;
}
.picker-trigger.is-small {
  min-height: 24px;
  padding: 0 8px;
  font-size: 12px;
}
.picker-trigger:hover {
  border-color: var(--el-color-primary);
}
.trigger-main {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex: 1;
}
.selected-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: var(--el-text-color-regular);
}
.trigger-placeholder {
  font-size: 13px;
  color: var(--el-text-color-placeholder);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.trigger-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
.dialog-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.dialog-pagination {
  margin-top: 10px;
  display: flex;
  justify-content: flex-end;
}
</style>
