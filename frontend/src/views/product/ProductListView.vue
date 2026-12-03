<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- SPU & SKU Management Tab (default first tab) -->
      <el-tab-pane label="原料 SPU / SKU 档案" name="spu">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="keyword"
              placeholder="搜索原料名 / 别名 / CAS号"
              clearable
              style="width: 240px"
              @keyup.enter="searchSpus"
            />
            <el-button type="primary" @click="searchSpus">查询</el-button>
          </div>
          <el-button v-perm="'product:write'" type="primary" @click="openCreateSpu">新增原料 SPU</el-button>
        </div>

        <el-table :data="spus" v-loading="loading" stripe size="small" empty-text="暂无原料档案">
          <el-table-column prop="id" label="SPU ID" width="80" />
          <el-table-column label="共享" width="75">
            <template #default="{ row }">
              <el-tag :type="row.company_id === 0 ? 'info' : 'primary'" size="small">
                {{ row.company_id === 0 ? "全局" : "私有" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="product_name" label="原料名称" min-width="180" show-overflow-tooltip />
          <el-table-column prop="product_alias" label="别名" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.product_alias || "-" }}</template>
          </el-table-column>
          <el-table-column prop="cas_no" label="CAS号" width="120" class-name="mono">
            <template #default="{ row }">{{ row.cas_no || "-" }}</template>
          </el-table-column>
          <el-table-column prop="mesh_size" label="目数" width="85">
            <template #default="{ row }">{{ row.mesh_size || "-" }}</template>
          </el-table-column>
          <el-table-column prop="category" label="分类" width="110">
            <template #default="{ row }">{{ row.category || "-" }}</template>
          </el-table-column>
          <el-table-column label="操作" width="200" fixed="right">
            <template #default="{ row }">
              <el-button v-perm="'product:write'" link type="primary" size="small" @click="openEditSpu(row)">编辑</el-button>
              <el-button link type="primary" size="small" @click="openSkuDrawer(row)">管理 SKU</el-button>
              <el-button v-perm="'product:write'" link type="danger" size="small" @click="removeSpu(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div class="page-pagination">
          <el-pagination
            v-model:current-page="page"
            :page-size="20"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="loadSpus"
          />
        </div>
      </el-tab-pane>

      <!-- Sales Cost Catalog Tab -->
      <el-tab-pane label="销售成本底价表（看成本自主加价）" name="cost">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="costKeyword"
              placeholder="搜索 SKU / 原料名 / 别名 / CAS号"
              clearable
              style="width: 260px"
              @keyup.enter="loadCostCatalog"
            />
            <el-button type="primary" @click="loadCostCatalog">查询实时底价</el-button>
          </div>
          <el-tag type="info" effect="plain">
            底价取数规则：在库批次加权价 → 有效供应商报价 → 最近采购价（下单自动固化快照）
          </el-tag>
        </div>

        <el-table :data="costCatalog" v-loading="costLoading" stripe size="small" empty-text="暂无可售 SKU">
          <el-table-column prop="sku_code" label="SKU编码" min-width="130" class-name="mono" />
          <el-table-column prop="product_name" label="原料名称" min-width="160" show-overflow-tooltip />
          <el-table-column prop="package_size" label="规格" width="105" />
          <el-table-column prop="available_qty" label="可售库存" width="95" align="right" />
          <el-table-column label="当前底价(成本)" width="130" align="right">
            <template #default="{ row }">
              <strong style="color: var(--xc-positive)">{{ formatMoney(row.cost_price) }}</strong>/{{ row.base_unit }}
            </template>
          </el-table-column>
          <el-table-column label="底价来源" width="105">
            <template #default="{ row }">
              <el-tag :type="costSourceTag(row.cost_source).type" size="small">
                {{ costSourceTag(row.cost_source).label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="试算加价 (+¥)" width="145">
            <template #default="{ row }">
              <el-input-number
                v-model="simMarkup[row.sku_id]"
                size="small"
                :step="10"
                :precision="2"
                controls-position="right"
                style="width: 120px"
              />
            </template>
          </el-table-column>
          <el-table-column label="对外报价 / 毛利率" min-width="165" align="right">
            <template #default="{ row }">
              <span>{{ formatMoney(Number(row.cost_price) + Number(simMarkup[row.sku_id] || 0)) }}</span>
              <span style="color: var(--xc-text-muted); margin-left: 6px; font-size: 12px">
                ({{ calcMargin(Number(row.cost_price), Number(simMarkup[row.sku_id] || 0)) }})
              </span>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- Create / Edit SPU Dialog -->
    <el-dialog v-model="spuDialog" :title="editingSpuId ? '编辑原料 SPU' : '新增原料 SPU'" width="520px">
      <el-form :model="spuForm" label-width="100px">
        <el-form-item label="原料名称" required><el-input v-model="spuForm.product_name" placeholder="请输入原料名称" /></el-form-item>
        <el-form-item label="别名"><el-input v-model="spuForm.product_alias" /></el-form-item>
        <el-form-item label="CAS号"><el-input v-model="spuForm.cas_no" placeholder="如 9067-32-7" /></el-form-item>
        <el-form-item label="目数"><el-input v-model="spuForm.mesh_size" placeholder="如 200目" /></el-form-item>
        <el-form-item label="原料来源"><el-input v-model="spuForm.source" /></el-form-item>
        <el-form-item label="一级分类"><el-input v-model="spuForm.category" /></el-form-item>
        <el-form-item v-if="!editingSpuId" label="全局共享">
          <el-switch v-model="spuForm.is_global" active-text="全局共享目录" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="spuDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingSpu" @click="submitSpu">保存</el-button>
      </template>
    </el-dialog>

    <!-- SKU Management Drawer -->
    <el-drawer
      v-model="skuDrawer"
      :title="`SKU 规格管理 - ${currentSpu?.product_name || ''}`"
      size="660px"
    >
      <div class="page-toolbar">
        <el-button v-perm="'product:write'" type="primary" size="small" @click="openCreateSku">新增 SKU 规格</el-button>
      </div>
      <el-table :data="skus" stripe size="small" empty-text="暂无 SKU 规格">
        <el-table-column prop="id" label="SKU ID" width="75" />
        <el-table-column prop="sku_code" label="SKU编码" min-width="130" class-name="mono" />
        <el-table-column prop="package_size" label="包装规格" width="110" />
        <el-table-column label="单位换算" width="110">
          <template #default="{ row }">
            {{ row.aux_unit ? `1${row.aux_unit}=${row.unit_conversion}${row.base_unit}` : row.base_unit }}
          </template>
        </el-table-column>
        <el-table-column prop="purity" label="纯度%" width="80" />
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEditSku(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="removeSku(row.id)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <!-- Create / Edit SKU Dialog -->
    <el-dialog v-model="skuDialog" :title="editingSkuId ? '编辑 SKU 规格' : '新增 SKU 规格'" width="480px">
      <el-form :model="skuForm" label-width="100px">
        <el-form-item label="SKU编码" required><el-input v-model="skuForm.sku_code" placeholder="如 HA-200M-1KG" /></el-form-item>
        <el-form-item label="包装规格" required><el-input v-model="skuForm.package_size" placeholder="如 1kg/铝箔袋" /></el-form-item>
        <el-form-item label="基础单位"><el-input v-model="skuForm.base_unit" placeholder="kg/g/L/mL" /></el-form-item>
        <el-form-item label="辅助单位"><el-input v-model="skuForm.aux_unit" placeholder="袋/桶/瓶" /></el-form-item>
        <el-form-item label="换算系数"><el-input-number v-model="skuForm.unit_conversion" :min="0.0001" :step="1" style="width: 100%" /></el-form-item>
        <el-form-item label="纯度(%)"><el-input-number v-model="skuForm.purity" :min="0" :max="100" :precision="2" style="width: 100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="skuDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingSku" @click="submitSku">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { productApi } from "@/api/product";
import { useAppStore } from "@/stores/app";
import type { Product, ProductSku, SkuCostItem } from "@/types/api";
import { formatMoney } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

const appStore = useAppStore();
const activeTab = ref("spu");
const costLoading = ref(false);
const costKeyword = ref("");
const costCatalog = ref<SkuCostItem[]>([]);
const simMarkup = reactive<Record<number, number>>({});

const loading = ref(false);
const keyword = ref("");
const page = ref(1);
const total = ref(0);
const spus = ref<Product[]>([]);

const spuDialog = ref(false);
const savingSpu = ref(false);
const editingSpuId = ref<number | null>(null);
const spuForm = reactive({
  product_name: "",
  product_alias: "",
  cas_no: "",
  mesh_size: "",
  source: "",
  category: "",
  is_global: false,
});

const skuDrawer = ref(false);
const skuDialog = ref(false);
const savingSku = ref(false);
const editingSkuId = ref<number | null>(null);
const currentSpu = ref<Product | null>(null);
const skus = ref<ProductSku[]>([]);
const skuForm = reactive({
  sku_code: "",
  package_size: "1kg/袋",
  base_unit: "kg",
  aux_unit: "袋",
  unit_conversion: 1,
  purity: 99,
});

function costSourceTag(src: string): { label: string; type: "success" | "primary" | "warning" | "info" } {
  if (src === "BATCH") return { label: "库存批次", type: "success" };
  if (src === "QUOTE") return { label: "供应商报价", type: "primary" };
  if (src === "PURCHASE") return { label: "历史采购", type: "warning" };
  return { label: "暂无底价", type: "info" };
}

function calcMargin(cost: number, markup: number): string {
  const sell = cost + markup;
  if (sell <= 0) return "0.0%";
  return `${((markup / sell) * 100).toFixed(1)}%`;
}

async function loadCostCatalog() {
  costLoading.value = true;
  try {
    costCatalog.value = await productApi.listSkuCostCatalog({
      keyword: costKeyword.value.trim() || undefined,
    });
  } finally {
    costLoading.value = false;
  }
}

async function loadSpus() {
  loading.value = true;
  try {
    const res = await productApi.listSpus({
      page: page.value,
      page_size: 20,
      keyword: keyword.value.trim() || undefined,
    });
    spus.value = res.items;
    total.value = res.pagination.total;
  } finally {
    loading.value = false;
  }
}

function searchSpus() {
  page.value = 1;
  loadSpus();
}

function openCreateSpu() {
  editingSpuId.value = null;
  Object.assign(spuForm, {
    product_name: "",
    product_alias: "",
    cas_no: "",
    mesh_size: "",
    source: "",
    category: "",
    is_global: false,
  });
  spuDialog.value = true;
}

function openEditSpu(row: Product) {
  editingSpuId.value = row.id;
  Object.assign(spuForm, {
    product_name: row.product_name || "",
    product_alias: row.product_alias || "",
    cas_no: row.cas_no || "",
    mesh_size: row.mesh_size || "",
    source: row.source || "",
    category: row.category || "",
    is_global: row.company_id === 0,
  });
  spuDialog.value = true;
}

async function submitSpu() {
  if (!spuForm.product_name.trim()) {
    ElMessage.warning("请填写原料名称");
    return;
  }
  savingSpu.value = true;
  try {
    const payload = {
      product_name: spuForm.product_name.trim(),
      product_alias: spuForm.product_alias.trim(),
      cas_no: spuForm.cas_no.trim(),
      mesh_size: spuForm.mesh_size.trim(),
      source: spuForm.source.trim(),
      category: spuForm.category.trim(),
    };
    if (editingSpuId.value) {
      await productApi.updateSpu(editingSpuId.value, payload);
      ElMessage.success("SPU 已更新");
    } else {
      await productApi.createSpu({ ...payload, is_global: spuForm.is_global });
      ElMessage.success("SPU 已创建");
    }
    spuDialog.value = false;
    await Promise.all([loadSpus(), loadCostCatalog()]);
    appStore.loadBaseOptions().catch(() => {});
  } finally {
    savingSpu.value = false;
  }
}

async function removeSpu(id: number) {
  if (!(await confirmAction("确认删除该原料 SPU？", "删除商品"))) return;
  await productApi.deleteSpu(id);
  ElMessage.success("SPU 已删除");
  await Promise.all([loadSpus(), loadCostCatalog()]);
  appStore.loadBaseOptions().catch(() => {});
}

async function openSkuDrawer(spu: Product) {
  currentSpu.value = spu;
  skuDrawer.value = true;
  const detail = await productApi.getSpu(spu.id);
  skus.value = detail.skus || [];
}

function openCreateSku() {
  editingSkuId.value = null;
  Object.assign(skuForm, {
    sku_code: "",
    package_size: "1kg/袋",
    base_unit: "kg",
    aux_unit: "袋",
    unit_conversion: 1,
    purity: 99,
  });
  skuDialog.value = true;
}

function openEditSku(row: ProductSku) {
  editingSkuId.value = row.id;
  Object.assign(skuForm, {
    sku_code: row.sku_code || "",
    package_size: row.package_size || "",
    base_unit: row.base_unit || "kg",
    aux_unit: row.aux_unit || "",
    unit_conversion: Number(row.unit_conversion || 1),
    purity: row.purity !== null && row.purity !== undefined ? Number(row.purity) : 99,
  });
  skuDialog.value = true;
}

async function submitSku() {
  if (!currentSpu.value) return;
  if (!skuForm.sku_code.trim() || !skuForm.package_size.trim()) {
    ElMessage.warning("请填写 SKU 编码和包装规格");
    return;
  }
  savingSku.value = true;
  try {
    const payload = {
      sku_code: skuForm.sku_code.trim(),
      package_size: skuForm.package_size.trim(),
      base_unit: skuForm.base_unit.trim(),
      aux_unit: skuForm.aux_unit.trim(),
      unit_conversion: skuForm.unit_conversion,
      purity: skuForm.purity,
    };
    if (editingSkuId.value) {
      await productApi.updateSku(editingSkuId.value, payload);
      ElMessage.success("SKU 已更新");
    } else {
      await productApi.createSku({
        ...payload,
        product_id: currentSpu.value.id,
        is_global: currentSpu.value.company_id === 0,
      });
      ElMessage.success("SKU 已添加");
    }
    skuDialog.value = false;
    await openSkuDrawer(currentSpu.value);
    await loadCostCatalog();
    appStore.loadBaseOptions().catch(() => {});
  } finally {
    savingSku.value = false;
  }
}

async function removeSku(id: number) {
  if (!(await confirmAction("确认删除该 SKU 规格？", "删除 SKU"))) return;
  await productApi.deleteSku(id);
  ElMessage.success("SKU 已删除");
  if (currentSpu.value) await openSkuDrawer(currentSpu.value);
  await loadCostCatalog();
  appStore.loadBaseOptions().catch(() => {});
}

onMounted(() => {
  loadCostCatalog();
  loadSpus();
});
</script>
