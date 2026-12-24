<template>
  <div class="interested-picker-field">
    <div class="selected-trigger-box" @click="openDialog">
      <div v-if="modelValue.length" class="selected-tags">
        <el-tag
          v-for="item in modelValue"
          :key="item"
          size="small"
          type="primary"
          effect="plain"
          closable
          @close.stop="removeDirect(item)"
          @click.stop
        >
          {{ cleanInterestedProductLabel(item) }}
        </el-tag>
      </div>
      <span v-else class="trigger-placeholder">{{ placeholder || "点击选择客户关注的原料 / SKU（支持按品名筛选与自定义）" }}</span>
      <div class="trigger-actions" @click.stop>
        <el-button v-if="modelValue.length" link type="danger" size="small" @click="clearDirect">清空</el-button>
        <el-button type="primary" plain size="small" @click="openDialog">
          {{ modelValue.length ? `管理 (${modelValue.length})` : "选择商品" }}
        </el-button>
      </div>
    </div>

    <el-dialog
      v-model="dialogOpen"
      title="选择客户关注的商品（支持全库检索、按品名分组筛选、多选 SKU 或自定义添加）"
      width="940px"
      top="6vh"
      append-to-body
      destroy-on-close
      class="interested-picker-dialog"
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
        <span class="picker-count">
          {{ remoteSearching ? "检索中..." : `匹配 ${filteredSkus.length} / ${activeCatalog.length} 个 SKU` }}
        </span>
      </div>

      <div class="picker-body">
        <!-- Left: SPU Raw Material Group List -->
        <aside class="picker-spu-list" aria-label="原料品名分组">
          <div
            class="spu-item"
            :class="{ 'is-active': activeProductId === null }"
            @click="activeProductId = null"
          >
            <span class="spu-name">全部原料</span>
            <span class="spu-badge">{{ catalogAfterSearch.length }}</span>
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
            <div class="spu-right">
              <button
                type="button"
                class="spu-pick-btn"
                :class="{ 'is-picked': draftSet.has(spu.product_name) }"
                :title="draftSet.has(spu.product_name) ? '取消勾选该品名' : '直接按品名加入关注'"
                @click.stop="toggleLabel(spu.product_name)"
              >
                {{ draftSet.has(spu.product_name) ? "已选" : "+品名" }}
              </button>
              <span class="spu-badge">{{ spu.count }}</span>
            </div>
          </div>
          <div v-if="!spuGroups.length" class="spu-empty">无匹配原料</div>
        </aside>

        <!-- Right: Paginated SKU Table -->
        <div class="picker-table-wrap">
          <el-table
            :data="pagedSkus"
            v-loading="remoteSearching"
            row-key="sku_id"
            size="small"
            height="360"
            border
            stripe
            empty-text="没有找到符合条件的原料 SKU"
            @row-click="onRowClick"
          >
            <el-table-column width="44" align="center">
              <template #header>
                <el-checkbox
                  :model-value="isAllPageSelected"
                  :indeterminate="isPageIndeterminate"
                  @change="toggleSelectPage"
                />
              </template>
              <template #default="{ row }">
                <el-checkbox
                  :model-value="draftSet.has(skuDisplayLabel(row))"
                  @click.stop
                  @change="toggleLabel(skuDisplayLabel(row))"
                />
              </template>
            </el-table-column>

            <el-table-column label="原料名称 / 编码" min-width="230">
              <template #default="{ row }">
                <div class="sku-cell-main">
                  <strong class="sku-prod-name">{{ row.product_name || "未命名原料" }}</strong>
                </div>
                <div class="sku-cell-sub">
                  <span class="mono">{{ row.sku_code }}</span>
                  <span v-if="row.cas_no">· CAS {{ row.cas_no }}</span>
                  <span v-if="row.product_alias">· {{ row.product_alias }}</span>
                </div>
              </template>
            </el-table-column>

            <el-table-column label="规格 / 纯度" min-width="140">
              <template #default="{ row }">
                <el-tag size="small" effect="plain">{{ row.package_size || "-" }}</el-tag>
                <span v-if="row.purity && Number(row.purity) > 0" class="sku-purity">
                  {{ String(row.purity).includes("%") ? row.purity : `${row.purity}%` }}
                </span>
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

      <!-- Custom Product Quick Add + Selected Draft Strip -->
      <div class="custom-and-draft">
        <div class="custom-add-row">
          <el-input
            v-model="customInput"
            size="small"
            placeholder="商品库里没有？输入自定义原料名称后按回车或点添加"
            clearable
            style="flex: 1"
            @keyup.enter="addCustomProduct"
          />
          <el-button size="small" @click="addCustomProduct">添加自定义</el-button>
        </div>
        <div class="draft-strip">
          <span class="draft-label">已选关注商品 ({{ draftList.length }})：</span>
          <div v-if="draftList.length" class="draft-tags">
            <el-tag
              v-for="item in draftList"
              :key="item"
              size="small"
              type="primary"
              closable
              @close="removeDraft(item)"
            >
              {{ item }}
            </el-tag>
          </div>
          <span v-else class="draft-empty">暂未选择</span>
        </div>
      </div>

      <template #footer>
        <div class="picker-footer">
          <el-button v-if="draftList.length" link type="danger" @click="draftList = []">清空已选</el-button>
          <span v-else />
          <div>
            <el-button @click="dialogOpen = false">取消</el-button>
            <el-button type="primary" @click="confirmSelection">
              确认选择 ({{ draftList.length }})
            </el-button>
          </div>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { ElMessage, type InputInstance } from "element-plus";
import { productApi } from "@/api/product";
import { useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import type { SkuCostItem } from "@/types/api";
import { cleanInterestedProductLabel } from "@/utils/format";
import { formatQtyNumber } from "@/utils/unit";

const props = defineProps<{
  modelValue: string[];
  placeholder?: string;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: string[]): void;
}>();

const appStore = useAppStore();
const remoteSearchLoader = useLatestAsync();

const dialogOpen = ref(false);
const searchInputRef = ref<InputInstance>();
const keyword = ref("");
const activeProductId = ref<number | null>(null);
const currentPage = ref(1);
const pageSize = 30;
const customInput = ref("");
const draftList = ref<string[]>([]);
const remoteResults = ref<SkuCostItem[] | null>(null);
const remoteSearching = ref(false);

const draftSet = computed(() => new Set(draftList.value));
const activeCatalog = computed(() =>
  remoteResults.value !== null ? remoteResults.value : appStore.skus || [],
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

function skuDisplayLabel(row: SkuCostItem): string {
  const name = (row.product_name || "未命名原料").trim();
  const code = (row.sku_code || "").trim();
  const pkg = (row.package_size || "").trim();
  const effectiveCode = code && code.toLowerCase() !== name.toLowerCase() ? code : "";
  if (effectiveCode && pkg) return `${name}（${effectiveCode} · ${pkg}）`;
  if (effectiveCode) return `${name}（${effectiveCode}）`;
  if (pkg) return `${name}（${pkg}）`;
  return name;
}

const catalogAfterSearch = computed(() => {
  const kw = keyword.value.trim().toLowerCase();
  if (!kw || remoteResults.value !== null) return activeCatalog.value;
  return activeCatalog.value.filter((s) => {
    const hay = [
      s.product_name,
      s.product_alias,
      s.sku_code,
      s.package_size,
      s.purity,
      s.cas_no,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return hay.includes(kw);
  });
});

interface SpuGroup {
  product_id: number;
  product_name: string;
  count: number;
}

const spuGroups = computed<SpuGroup[]>(() => {
  const map = new Map<number, SpuGroup>();
  for (const s of catalogAfterSearch.value) {
    const pid = Number(s.product_id || 0);
    const pname = (s.product_name || "未命名原料").trim();
    const existing = map.get(pid);
    if (existing) {
      existing.count += 1;
    } else {
      map.set(pid, { product_id: pid, product_name: pname, count: 1 });
    }
  }
  return Array.from(map.values()).sort((a, b) => a.product_name.localeCompare(b.product_name, "zh-CN"));
});

const filteredSkus = computed(() => {
  if (activeProductId.value === null) return catalogAfterSearch.value;
  return catalogAfterSearch.value.filter((s) => Number(s.product_id || 0) === activeProductId.value);
});

const pagedSkus = computed(() => {
  const start = (currentPage.value - 1) * pageSize;
  return filteredSkus.value.slice(start, start + pageSize);
});

watch([keyword, activeProductId], () => {
  currentPage.value = 1;
});

const isAllPageSelected = computed(() => {
  if (!pagedSkus.value.length) return false;
  return pagedSkus.value.every((r) => draftSet.value.has(skuDisplayLabel(r)));
});

const isPageIndeterminate = computed(() => {
  if (!pagedSkus.value.length) return false;
  const hit = pagedSkus.value.filter((r) => draftSet.value.has(skuDisplayLabel(r))).length;
  return hit > 0 && hit < pagedSkus.value.length;
});

function toggleLabel(label: string) {
  const clean = label.trim();
  if (!clean) return;
  if (draftSet.value.has(clean)) {
    draftList.value = draftList.value.filter((x) => x !== clean);
  } else {
    if (draftList.value.length >= 50) {
      ElMessage.warning("最多选择 50 项关注商品");
      return;
    }
    draftList.value = [...draftList.value, clean];
  }
}

function toggleSelectPage(checked: unknown) {
  const isCheck = Boolean(checked);
  const next = new Set(draftList.value);
  for (const r of pagedSkus.value) {
    const lbl = skuDisplayLabel(r);
    if (isCheck) {
      if (next.size < 50) next.add(lbl);
    } else {
      next.delete(lbl);
    }
  }
  draftList.value = Array.from(next);
}

function onRowClick(row: SkuCostItem) {
  toggleLabel(skuDisplayLabel(row));
}

function removeDraft(item: string) {
  draftList.value = draftList.value.filter((x) => x !== item);
}

function addCustomProduct() {
  const text = customInput.value.trim();
  if (!text) return;
  const parts = text
    .replace(/，/g, ",")
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean);
  const next = [...draftList.value];
  const seen = new Set(next);
  for (const p of parts) {
    if (!seen.has(p) && next.length < 50) {
      seen.add(p);
      next.push(p);
    }
  }
  draftList.value = next;
  customInput.value = "";
}

function openDialog() {
  if (!appStore.skus.length) {
    appStore.loadBaseOptions().catch(() => {});
  }
  draftList.value = Array.from(new Set((props.modelValue || []).map(cleanInterestedProductLabel)));
  keyword.value = "";
  activeProductId.value = null;
  currentPage.value = 1;
  customInput.value = "";
  remoteResults.value = null;
  remoteSearching.value = false;
  remoteSearchLoader.cancel();
  dialogOpen.value = true;
}

function onOpen() {
  nextTick(() => {
    searchInputRef.value?.focus();
  });
}

function confirmSelection() {
  emit("update:modelValue", [...draftList.value]);
  dialogOpen.value = false;
}

function removeDirect(item: string) {
  emit(
    "update:modelValue",
    (props.modelValue || []).filter((x) => x !== item),
  );
}

function clearDirect() {
  emit("update:modelValue", []);
}
</script>

<style scoped>
.interested-picker-field {
  width: 100%;
}
.selected-trigger-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 36px;
  padding: 5px 10px;
  border-radius: 6px;
  border: 1px solid var(--el-border-color);
  background: var(--el-fill-color-blank);
  cursor: pointer;
  transition: border-color 0.15s ease;
}
.selected-trigger-box:hover {
  border-color: var(--el-color-primary);
}
.selected-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  flex: 1;
}
.trigger-placeholder {
  font-size: 13px;
  color: var(--el-text-color-placeholder);
  flex: 1;
}
.trigger-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.picker-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.picker-count {
  font-size: 12px;
  color: var(--xc-text-muted);
  white-space: nowrap;
}
.picker-body {
  display: flex;
  gap: 12px;
  border: 1px solid var(--xc-border, #e5e7eb);
  border-radius: 8px;
  overflow: hidden;
}
.picker-spu-list {
  width: 225px;
  flex-shrink: 0;
  max-height: 405px;
  overflow-y: auto;
  border-right: 1px solid var(--xc-border, #e5e7eb);
  background: var(--xc-surface-soft, #f8fafc);
  padding: 6px;
}
.spu-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 7px 8px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
  transition: background 0.12s ease;
}
.spu-item:hover {
  background: rgba(37, 99, 235, 0.08);
}
.spu-item.is-active {
  background: rgba(37, 99, 235, 0.14);
  color: var(--el-color-primary);
  font-weight: 600;
}
.spu-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.spu-right {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
.spu-pick-btn {
  border: 1px solid var(--el-border-color);
  background: var(--el-bg-color);
  color: var(--xc-text-muted);
  font-size: 11px;
  padding: 1px 5px;
  border-radius: 4px;
  cursor: pointer;
}
.spu-pick-btn:hover {
  border-color: var(--el-color-primary);
  color: var(--el-color-primary);
}
.spu-pick-btn.is-picked {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary);
  color: #fff;
}
.spu-badge {
  font-size: 11px;
  color: var(--xc-text-muted);
  min-width: 18px;
  text-align: right;
}
.spu-empty {
  text-align: center;
  font-size: 12px;
  color: var(--xc-text-muted);
  padding: 20px 0;
}
.picker-table-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.picker-pagination {
  padding: 6px 10px;
  display: flex;
  justify-content: flex-end;
  border-top: 1px solid var(--xc-border, #e5e7eb);
}
.sku-cell-main {
  display: flex;
  align-items: center;
  gap: 6px;
}
.sku-prod-name {
  font-size: 13px;
}
.sku-cell-sub {
  font-size: 11px;
  color: var(--xc-text-muted);
}
.sku-purity {
  margin-left: 6px;
  font-size: 12px;
  color: var(--xc-text-muted);
}
.sku-no-stock {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.custom-and-draft {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--xc-surface-soft, #f8fafc);
  border: 1px solid var(--xc-border, #e5e7eb);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.custom-add-row {
  display: flex;
  gap: 8px;
}
.draft-strip {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12px;
}
.draft-label {
  color: var(--xc-text-muted);
  white-space: nowrap;
  padding-top: 3px;
}
.draft-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  max-height: 74px;
  overflow-y: auto;
}
.draft-empty {
  color: var(--xc-text-muted);
  padding-top: 3px;
}
.picker-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
</style>
