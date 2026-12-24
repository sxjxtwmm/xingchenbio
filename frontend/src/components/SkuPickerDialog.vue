<template>
  <el-dialog
    :model-value="modelValue"
    :title="mode === 'multiple' ? '选择原料 (支持全库检索、按品名筛选与批量勾选)' : '更换原料 SKU'"
    width="940px"
    top="6vh"
    append-to-body
    destroy-on-close
    class="sku-picker-dialog"
    @update:model-value="emit('update:modelValue', $event)"
    @open="onOpen"
  >
    <div class="picker-toolbar">
      <el-input
        ref="searchInputRef"
        v-model="keyword"
        placeholder="搜索原料名称 / 别名 / SKU 编码 / 规格 / 纯度 / CAS 号（支持服务端全量检索）..."
        clearable
        prefix-icon="Search"
        style="flex: 1"
        @input="onKeywordInput"
      />
      <el-checkbox v-model="onlyInStock" border>仅看有现货</el-checkbox>
      <span class="picker-count">
        {{ remoteSearching ? "检索中..." : `匹配 ${filteredSkus.length} / ${activeCatalog.length} 个 SKU` }}
      </span>
    </div>

    <div class="picker-body">
      <!-- Left: SPU Raw Material Category List -->
      <aside class="picker-spu-list" aria-label="原料品名分组">
        <div
          class="spu-item"
          :class="{ 'is-active': activeProductId === null }"
          @click="activeProductId = null"
        >
          <span class="spu-name">全部原料</span>
          <span class="spu-badge">{{ catalogAfterSearchAndStock.length }}</span>
        </div>
        <div
          v-for="spu in spuGroups"
          :key="spu.product_id"
          class="spu-item"
          :class="{ 'is-active': activeProductId === spu.product_id }"
          :title="spu.product_name"
          @click="activeProductId = spu.product_id"
        >
          <span class="spu-name">{{ spu.product_name }}</span>
          <span class="spu-badge" :class="{ 'has-stock': spu.inStockCount > 0 }">
            {{ spu.count }}
          </span>
        </div>
        <div v-if="!spuGroups.length" class="spu-empty">无匹配原料</div>
      </aside>

      <!-- Right: SKU Specification Table -->
      <div class="picker-table-wrap">
        <el-table
          ref="tableRef"
          :data="pagedSkus"
          v-loading="remoteSearching"
          row-key="sku_id"
          size="small"
          height="420"
          border
          stripe
          highlight-current-row
          empty-text="没有找到符合条件的原料 SKU"
          @row-click="onRowClick"
        >
          <el-table-column v-if="mode === 'multiple'" width="44" align="center">
            <template #header>
              <el-checkbox
                :model-value="isAllPageSelected"
                :indeterminate="isPageIndeterminate"
                @change="toggleSelectPage"
              />
            </template>
            <template #default="{ row }">
              <el-checkbox
                :model-value="selectedMap.has(row.sku_id)"
                @click.stop
                @change="toggleRow(row)"
              />
            </template>
          </el-table-column>

          <el-table-column label="原料名称 / 编码" min-width="230">
            <template #default="{ row }">
              <div class="sku-cell-main">
                <strong class="sku-prod-name">{{ row.product_name || "未命名原料" }}</strong>
                <el-tag
                  v-if="existingSkuIdSet.has(row.sku_id)"
                  size="small"
                  type="info"
                  effect="plain"
                >
                  已在单中
                </el-tag>
              </div>
              <div class="sku-cell-sub">
                <span class="mono">{{ row.sku_code }}</span>
                <span v-if="row.cas_no">· CAS {{ row.cas_no }}</span>
                <span v-if="row.product_alias">· {{ row.product_alias }}</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="规格 / 纯度" min-width="135">
            <template #default="{ row }">
              <el-tag size="small" effect="plain">{{ row.package_size || "-" }}</el-tag>
              <span v-if="row.purity && Number(row.purity) > 0" class="sku-purity">
                {{ String(row.purity).includes("%") ? row.purity : `${row.purity}%` }}
              </span>
            </template>
          </el-table-column>

          <el-table-column label="实时底价" width="115" align="right">
            <template #default="{ row }">
              <span class="sku-cost">{{ formatMoney(row.cost_price) }}</span>
              <div class="sku-cost-src">{{ COST_SOURCE_LABEL[row.cost_source] || row.cost_source }}</div>
            </template>
          </el-table-column>

          <el-table-column label="可用现货" width="115" align="right">
            <template #default="{ row }">
              <el-tag
                v-if="Number(row.available_qty || 0) > 0"
                type="success"
                size="small"
                effect="light"
              >
                {{ formatQtyNumber(row.available_qty) }} {{ row.base_unit || "" }}
              </el-tag>
              <span v-else class="sku-no-stock">暂无库存</span>
            </template>
          </el-table-column>

          <el-table-column v-if="mode === 'single'" label="操作" width="76" align="center" fixed="right">
            <template #default="{ row }">
              <el-button
                type="primary"
                link
                size="small"
                @click.stop="selectSingle(row)"
              >
                {{ currentSkuId === row.sku_id ? "当前" : "选择" }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div v-if="filteredSkus.length > pageSize" class="picker-pagination">
          <el-pagination
            v-model:current-page="currentPage"
            :page-size="pageSize"
            :total="filteredSkus.length"
            layout="total, prev, pager, next"
            small
          />
        </div>
      </div>
    </div>

    <template #footer>
      <div class="picker-footer">
        <div class="picker-footer-left">
          <template v-if="mode === 'multiple'">
            <span>已勾选 <strong>{{ selectedMap.size }}</strong> 个 SKU</span>
            <el-button
              v-if="selectedMap.size > 0"
              link
              type="danger"
              size="small"
              style="margin-left: 8px"
              @click="clearSelection"
            >
              清空已选
            </el-button>
          </template>
          <span v-else class="picker-tip">点击任意一行即可快速选用</span>
        </div>
        <div>
          <el-button @click="close">取消</el-button>
          <el-button
            v-if="mode === 'multiple'"
            type="primary"
            :disabled="selectedMap.size === 0"
            @click="confirmMultiple"
          >
            确认加入（{{ selectedMap.size }}）
          </el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import type { InputInstance } from "element-plus";
import { productApi } from "@/api/product";
import { useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import type { SkuCostItem } from "@/types/api";
import { COST_SOURCE_LABEL, formatMoney } from "@/utils/format";
import { formatQtyNumber } from "@/utils/unit";

const props = withDefaults(
  defineProps<{
    modelValue: boolean;
    catalog: SkuCostItem[];
    mode?: "multiple" | "single";
    existingSkuIds?: number[];
    currentSkuId?: number;
  }>(),
  {
    mode: "multiple",
    existingSkuIds: () => [],
    currentSkuId: undefined,
  },
);

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "confirm", items: SkuCostItem[]): void;
}>();

const searchInputRef = ref<InputInstance | null>(null);
const keyword = ref("");
const onlyInStock = ref(false);
const activeProductId = ref<number | null>(null);
const currentPage = ref(1);
const pageSize = 50;
const selectedMap = ref<Map<number, SkuCostItem>>(new Map());
const remoteResults = ref<SkuCostItem[] | null>(null);
const remoteSearching = ref(false);

const remoteSearchLoader = useLatestAsync();

const existingSkuIdSet = computed(() => new Set(props.existingSkuIds));

const activeCatalog = computed(() =>
  remoteResults.value !== null ? remoteResults.value : props.catalog,
);

async function runRemoteSearch(kw: string) {
  const trimmed = kw.trim();
  if (!trimmed) {
    remoteSearchLoader.cancel();
    remoteResults.value = null;
    remoteSearching.value = false;
    return;
  }
  remoteSearching.value = true;
  const { seq, signal } = remoteSearchLoader.next();
  try {
    const list = await productApi.listSkuCostCatalog(
      { keyword: trimmed, limit: 200 },
      { silent: true, signal },
    );
    if (!remoteSearchLoader.isLatest(seq)) return;
    remoteResults.value = list;
  } catch {
    if (!remoteSearchLoader.isLatest(seq)) return;
    remoteResults.value = null;
  } finally {
    if (remoteSearchLoader.isLatest(seq)) {
      remoteSearching.value = false;
    }
  }
}

const debouncedRemoteSearch = useDebouncedFn((kw: string) => {
  runRemoteSearch(kw);
}, 260);

function onKeywordInput(val: string) {
  if (!val.trim()) {
    debouncedRemoteSearch.cancel();
    remoteSearchLoader.cancel();
    remoteResults.value = null;
    remoteSearching.value = false;
    return;
  }
  debouncedRemoteSearch.trigger(val);
}

const catalogAfterSearchAndStock = computed(() => {
  const kw = keyword.value.trim().toLowerCase();
  return activeCatalog.value.filter((item) => {
    if (onlyInStock.value && Number(item.available_qty || 0) <= 0) {
      return false;
    }
    if (!kw || remoteResults.value !== null) return true;
    const haystack = [
      item.product_name,
      item.product_alias,
      item.sku_code,
      item.package_size,
      item.purity || "",
      item.cas_no || "",
    ]
      .join(" ")
      .toLowerCase();
    return haystack.includes(kw);
  });
});

interface SpuGroup {
  product_id: number;
  product_name: string;
  count: number;
  inStockCount: number;
}

const spuGroups = computed<SpuGroup[]>(() => {
  const map = new Map<number, SpuGroup>();
  for (const item of catalogAfterSearchAndStock.value) {
    const pid = item.product_id || 0;
    let group = map.get(pid);
    if (!group) {
      group = {
        product_id: pid,
        product_name: item.product_name || "未分类原料",
        count: 0,
        inStockCount: 0,
      };
      map.set(pid, group);
    }
    group.count += 1;
    if (Number(item.available_qty || 0) > 0) {
      group.inStockCount += 1;
    }
  }
  return Array.from(map.values()).sort((a, b) => {
    if (b.inStockCount !== a.inStockCount) return b.inStockCount - a.inStockCount;
    return a.product_name.localeCompare(b.product_name, "zh-CN");
  });
});

const filteredSkus = computed(() => {
  const list =
    activeProductId.value === null
      ? catalogAfterSearchAndStock.value
      : catalogAfterSearchAndStock.value.filter((it) => (it.product_id || 0) === activeProductId.value);
  return [...list].sort((a, b) => {
    const aStock = Number(a.available_qty || 0) > 0 ? 1 : 0;
    const bStock = Number(b.available_qty || 0) > 0 ? 1 : 0;
    if (bStock !== aStock) return bStock - aStock;
    const nameCmp = (a.product_name || "").localeCompare(b.product_name || "", "zh-CN");
    if (nameCmp !== 0) return nameCmp;
    return (a.sku_code || "").localeCompare(b.sku_code || "");
  });
});

const pagedSkus = computed(() => {
  const start = (currentPage.value - 1) * pageSize;
  return filteredSkus.value.slice(start, start + pageSize);
});

watch([keyword, onlyInStock, activeProductId], () => {
  currentPage.value = 1;
});

watch(spuGroups, (groups) => {
  if (activeProductId.value !== null && !groups.some((g) => g.product_id === activeProductId.value)) {
    activeProductId.value = null;
  }
});

const isAllPageSelected = computed(
  () => pagedSkus.value.length > 0 && pagedSkus.value.every((r) => selectedMap.value.has(r.sku_id)),
);

const isPageIndeterminate = computed(() => {
  const count = pagedSkus.value.filter((r) => selectedMap.value.has(r.sku_id)).length;
  return count > 0 && count < pagedSkus.value.length;
});

function toggleRow(row: SkuCostItem) {
  const next = new Map(selectedMap.value);
  if (next.has(row.sku_id)) {
    next.delete(row.sku_id);
  } else {
    next.set(row.sku_id, row);
  }
  selectedMap.value = next;
}

function toggleSelectPage(checked: unknown) {
  const next = new Map(selectedMap.value);
  if (checked) {
    pagedSkus.value.forEach((r) => next.set(r.sku_id, r));
  } else {
    pagedSkus.value.forEach((r) => next.delete(r.sku_id));
  }
  selectedMap.value = next;
}

function clearSelection() {
  selectedMap.value = new Map();
}

function onRowClick(row: SkuCostItem) {
  if (props.mode === "single") {
    selectSingle(row);
  } else {
    toggleRow(row);
  }
}

function selectSingle(row: SkuCostItem) {
  emit("confirm", [row]);
  close();
}

function confirmMultiple() {
  emit("confirm", Array.from(selectedMap.value.values()));
  close();
}

function close() {
  emit("update:modelValue", false);
}

async function onOpen() {
  keyword.value = "";
  onlyInStock.value = false;
  activeProductId.value = null;
  currentPage.value = 1;
  selectedMap.value = new Map();
  remoteResults.value = null;
  remoteSearching.value = false;
  remoteSearchLoader.cancel();
  await nextTick();
  searchInputRef.value?.focus();
}
</script>

<style scoped>
.picker-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}

.picker-count {
  flex: none;
  font-size: 12px;
  color: var(--xc-text-muted);
}

.picker-body {
  display: grid;
  grid-template-columns: 208px minmax(0, 1fr);
  gap: 12px;
  min-height: 420px;
}

.picker-spu-list {
  height: 420px;
  overflow-y: auto;
  padding: 6px;
  border: 1px solid var(--xc-border);
  border-radius: 10px;
  background: var(--xc-surface-muted);
}

.spu-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  font-size: 13px;
  color: var(--xc-text-secondary);
  cursor: pointer;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.spu-item:hover {
  background: var(--xc-card-bg);
  color: var(--xc-text);
}

.spu-item.is-active {
  background: var(--xc-primary-soft);
  color: var(--xc-primary);
  font-weight: 600;
}

.spu-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spu-badge {
  flex: none;
  min-width: 22px;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--xc-card-bg);
  color: var(--xc-text-muted);
  font-size: 11px;
  text-align: center;
}

.spu-badge.has-stock {
  color: var(--xc-positive);
}

.spu-empty {
  padding: 24px 8px;
  text-align: center;
  font-size: 12px;
  color: var(--xc-text-muted);
}

.picker-table-wrap {
  min-width: 0;
  border: 1px solid var(--xc-border);
  border-radius: 10px;
  overflow: hidden;
}

.picker-table-wrap :deep(.el-table__row) {
  cursor: pointer;
}

.sku-cell-main {
  display: flex;
  align-items: center;
  gap: 6px;
  line-height: 1.35;
}

.sku-prod-name {
  color: var(--xc-text);
  font-size: 13px;
}

.sku-cell-sub {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--xc-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sku-purity {
  margin-left: 6px;
  font-size: 12px;
  color: var(--xc-text-secondary);
}

.sku-cost {
  font-weight: 600;
  color: var(--xc-positive);
}

.sku-cost-src {
  font-size: 11px;
  color: var(--xc-text-muted);
}

.sku-no-stock {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.picker-pagination {
  display: flex;
  justify-content: flex-end;
  padding: 8px 12px;
  border-top: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
}

.picker-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.picker-footer-left {
  font-size: 13px;
  color: var(--xc-text-secondary);
}

.picker-tip {
  font-size: 12px;
  color: var(--xc-text-muted);
}

@media (max-width: 760px) {
  .picker-body {
    grid-template-columns: minmax(0, 1fr);
  }

  .picker-spu-list {
    height: 130px;
  }
}
</style>
