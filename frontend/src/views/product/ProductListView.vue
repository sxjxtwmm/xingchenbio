<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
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

        <el-table :data="costCatalog" v-loading="costLoading" stripe size="small">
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

      <!-- SPU & SKU Management Tab -->
      <el-tab-pane label="原料 SPU / SKU 档案" name="spu">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="keyword"
              placeholder="搜索原料名 / 别名 / CAS号"
              clearable
              style="width: 240px"
              @keyup.enter="loadSpus"
            />
            <el-button type="primary" @click="loadSpus">查询</el-button>
          </div>
          <el-button type="primary" @click="spuDialog = true">新增原料 SPU</el-button>
        </div>

        <el-table :data="spus" v-loading="loading" stripe size="small">
          <el-table-column prop="id" label="SPU ID" width="80" />
          <el-table-column label="共享" width="75">
            <template #default="{ row }">
              <el-tag :type="row.company_id === 0 ? 'info' : 'primary'" size="small">
                {{ row.company_id === 0 ? "全局" : "私有" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="product_name" label="原料名称" min-width="180" />
          <el-table-column prop="product_alias" label="别名" width="120" />
          <el-table-column prop="cas_no" label="CAS号" width="120" class-name="mono" />
          <el-table-column prop="mesh_size" label="目数" width="80" />
          <el-table-column prop="category" label="分类" width="110" />
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openSkuDrawer(row)">管理 SKU</el-button>
              <el-button link type="danger" size="small" @click="removeSpu(row.id)">删除</el-button>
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
    </el-tabs>

    <!-- Create SPU Dialog -->
    <el-dialog v-model="spuDialog" title="新增原料 SPU" width="520px">
      <el-form :model="spuForm" label-width="100px">
        <el-form-item label="原料名称" required><el-input v-model="spuForm.product_name" /></el-form-item>
        <el-form-item label="别名"><el-input v-model="spuForm.product_alias" /></el-form-item>
        <el-form-item label="CAS号"><el-input v-model="spuForm.cas_no" placeholder="如 9067-32-7" /></el-form-item>
        <el-form-item label="目数"><el-input v-model="spuForm.mesh_size" placeholder="如 200目" /></el-form-item>
        <el-form-item label="原料来源"><el-input v-model="spuForm.source" /></el-form-item>
        <el-form-item label="一级分类"><el-input v-model="spuForm.category" /></el-form-item>
        <el-form-item label="全局共享">
          <el-switch v-model="spuForm.is_global" active-text="全局(company_id=0)" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="spuDialog = false">取消</el-button>
        <el-button type="primary" @click="submitSpu">保存</el-button>
      </template>
    </el-dialog>

    <!-- SKU Management Drawer -->
    <el-drawer
      v-model="skuDrawer"
      :title="`SKU 规格管理 - ${currentSpu?.product_name || ''}`"
      size="620px"
    >
      <div class="page-toolbar">
        <el-button type="primary" size="small" @click="skuDialog = true">新增 SKU 规格</el-button>
      </div>
      <el-table :data="skus" stripe size="small">
        <el-table-column prop="id" label="SKU ID" width="75" />
        <el-table-column prop="sku_code" label="SKU编码" min-width="130" class-name="mono" />
        <el-table-column prop="package_size" label="包装规格" width="110" />
        <el-table-column label="单位换算" width="110">
          <template #default="{ row }">
            {{ row.aux_unit ? `1${row.aux_unit}=${row.unit_conversion}${row.base_unit}` : row.base_unit }}
          </template>
        </el-table-column>
        <el-table-column prop="purity" label="纯度%" width="80" />
        <el-table-column label="操作" width="75">
          <template #default="{ row }">
            <el-button link type="danger" size="small" @click="removeSku(row.id)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <!-- Create SKU Dialog -->
    <el-dialog v-model="skuDialog" title="新增 SKU 规格" width="480px">
      <el-form :model="skuForm" label-width="100px">
        <el-form-item label="SKU编码" required><el-input v-model="skuForm.sku_code" placeholder="如 HA-200M-1KG" /></el-form-item>
        <el-form-item label="包装规格" required><el-input v-model="skuForm.package_size" placeholder="如 1kg/铝箔袋" /></el-form-item>
        <el-form-item label="基础单位"><el-input v-model="skuForm.base_unit" placeholder="kg/g/L/mL" /></el-form-item>
        <el-form-item label="辅助单位"><el-input v-model="skuForm.aux_unit" placeholder="袋/桶/瓶" /></el-form-item>
        <el-form-item label="换算系数"><el-input-number v-model="skuForm.unit_conversion" :min="0.0001" :step="1" /></el-form-item>
        <el-form-item label="纯度(%)"><el-input-number v-model="skuForm.purity" :min="0" :max="100" :precision="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="skuDialog = false">取消</el-button>
        <el-button type="primary" @click="submitSku">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { productApi } from "@/api/product";
import type { Product, ProductSku, SkuCostItem } from "@/types/api";
import { formatMoney } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

const activeTab = ref("cost");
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
      keyword: costKeyword.value || undefined,
    });
  } finally {
    costLoading.value = false;
  }
}

async function loadSpus() {
  loading.value = true;
  try {
    const res = await productApi.listSpus({ page: page.value, page_size: 20, keyword: keyword.value || undefined });
    spus.value = res.items;
    total.value = res.pagination.total;
  } finally {
    loading.value = false;
  }
}

async function submitSpu() {
  await productApi.createSpu(spuForm);
  spuDialog.value = false;
  Object.assign(spuForm, { product_name: "", product_alias: "", cas_no: "", mesh_size: "", source: "", category: "", is_global: false });
  ElMessage.success("SPU 已创建");
  await loadSpus();
}

async function removeSpu(id: number) {
  if (!(await confirmAction("确认删除该原料 SPU？", "删除商品"))) return;
  await productApi.deleteSpu(id);
  ElMessage.success("SPU 已删除");
  await loadSpus();
}

async function openSkuDrawer(spu: Product) {
  currentSpu.value = spu;
  skuDrawer.value = true;
  const detail = await productApi.getSpu(spu.id);
  skus.value = detail.skus || [];
}

async function submitSku() {
  if (!currentSpu.value) return;
  await productApi.createSku({
    ...skuForm,
    product_id: currentSpu.value.id,
    is_global: currentSpu.value.company_id === 0,
  });
  skuDialog.value = false;
  ElMessage.success("SKU 已添加");
  await openSkuDrawer(currentSpu.value);
  await loadCostCatalog();
}

async function removeSku(id: number) {
  if (!(await confirmAction("确认删除该 SKU 规格？", "删除 SKU"))) return;
  await productApi.deleteSku(id);
  ElMessage.success("SKU 已删除");
  if (currentSpu.value) await openSkuDrawer(currentSpu.value);
}

onMounted(() => {
  loadCostCatalog();
  loadSpus();
});
</script>
