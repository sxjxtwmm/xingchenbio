<template>
  <div class="product-page">
    <!-- Compact Catalog KPI Strip (anchored to unfiltered catalog totals) -->
    <div class="catalog-kpi-strip">
      <div class="kpi-tile is-clickable" @click="activeTab = 'spu'">
        <span class="kpi-tile-label">SPU 原料品种</span>
        <strong class="kpi-tile-value tabular">{{ totalSpuKpi }}</strong>
      </div>
      <div class="kpi-tile is-clickable" @click="jumpCostFilter('ALL')">
        <span class="kpi-tile-label">在售 SKU 规格</span>
        <strong class="kpi-tile-value tabular">{{ allCostCatalog.length }}</strong>
      </div>
      <div class="kpi-tile is-clickable" @click="jumpCostFilter('IN_STOCK')">
        <span class="kpi-tile-label">有现货 SKU</span>
        <strong class="kpi-tile-value is-positive tabular">{{ inStockSkuCount }}</strong>
      </div>
      <div
        class="kpi-tile is-clickable"
        :class="{ 'is-warn-tile': missingCostSkuCount > 0 }"
        @click="jumpCostFilter('NO_COST')"
      >
        <span class="kpi-tile-label">暂无底价 SKU</span>
        <strong class="kpi-tile-value is-warning tabular">{{ missingCostSkuCount }}</strong>
      </div>
    </div>

    <div class="page-card">
      <el-tabs v-model="activeTab">
        <!-- Tab 1: SPU & SKU Catalog -->
        <el-tab-pane label="原料 SPU / SKU 档案" name="spu">
          <div class="page-toolbar">
            <div class="page-toolbar-left">
              <el-input
                v-model="keyword"
                placeholder="搜原料名 / 别名 / SKU编码 / CAS号 / 目数 / 颜色"
                clearable
                prefix-icon="Search"
                style="width: 300px"
                @input="debouncedSearchSpus"
                @keyup.enter="searchSpus"
                @clear="searchSpus"
              />
              <el-select
                v-model="categoryFilter"
                placeholder="分类"
                clearable
                filterable
                allow-create
                default-first-option
                style="width: 125px"
                @change="searchSpus"
              >
                <el-option v-for="c in categoryOptions" :key="c" :label="c" :value="c" />
              </el-select>
              <el-select
                v-model="gradeFilter"
                placeholder="等级"
                clearable
                style="width: 115px"
                @change="searchSpus"
              >
                <el-option v-for="g in gradeOptions" :key="g" :label="g" :value="g" />
              </el-select>
              <el-select
                v-model="extractionFilter"
                placeholder="提取方式"
                clearable
                style="width: 110px"
                @change="searchSpus"
              >
                <el-option v-for="ex in extractionOptions" :key="ex" :label="ex" :value="ex" />
              </el-select>
              <el-select
                v-model="testMethodFilter"
                placeholder="检测方式"
                clearable
                style="width: 110px"
                @change="searchSpus"
              >
                <el-option v-for="tm in testMethodOptions" :key="tm" :label="tm" :value="tm" />
              </el-select>
              <el-button @click="searchSpus">查询</el-button>
              <el-button v-if="activeSpuFilterCount > 0" link type="info" @click="resetSpuFilters">
                重置 ({{ activeSpuFilterCount }})
              </el-button>
            </div>
            <div class="page-toolbar-actions">
              <el-button v-perm="'product:write'" type="primary" icon="Plus" @click="openCreateSpu">
                新增原料 SPU
              </el-button>
            </div>
          </div>

          <ConfigurableTable table-key="product.spu" :data="spus" v-loading="loading" stripe size="small">
            <template #empty>
              <div class="catalog-empty">
                <p class="catalog-empty-title">
                  {{ activeSpuFilterCount > 0 ? "未找到符合条件的原料档案" : "暂无原料档案" }}
                </p>
                <p class="catalog-empty-sub">
                  {{
                    activeSpuFilterCount > 0
                      ? "可尝试放宽等级、提取方式、检测方式或关键词筛选条件"
                      : "点击右上角「新增原料 SPU」开始建立原料商品库"
                  }}
                </p>
                <el-button v-if="activeSpuFilterCount > 0" size="small" @click="resetSpuFilters">
                  清空全部筛选
                </el-button>
              </div>
            </template>

            <el-table-column prop="id" label="ID" width="64" class-name="tabular" />
            <el-table-column label="原料名称 / 别名" min-width="200">
              <template #default="{ row }">
                <div class="spu-name-cell">
                  <div class="spu-name-top">
                    <span class="spu-name-text">{{ row.product_name }}</span>
                  </div>
                  <div v-if="row.product_alias || row.source" class="spu-name-sub">
                    <span v-if="row.product_alias">别名：{{ row.product_alias }}</span>
                    <span v-if="row.product_alias && row.source"> · </span>
                    <span v-if="row.source">来源：{{ row.source }}</span>
                  </div>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="category" label="分类" width="110" show-overflow-tooltip>
              <template #default="{ row }">{{ row.category || "-" }}</template>
            </el-table-column>
            <el-table-column label="状态" width="76">
              <template #default="{ row }">
                <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
                  {{ row.status === 1 ? "启用" : "停用" }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="SKU 规格预览" min-width="320">
              <template #default="{ row }">
                <div v-if="row.sku_preview && row.sku_preview.length" class="sku-preview-list">
                  <button
                    v-for="sk in row.sku_preview.slice(0, 2)"
                    :key="sk.id"
                    type="button"
                    class="sku-preview-chip"
                    @click="openSkuDrawer(row)"
                  >
                    <span class="mono sku-chip-code">{{ sk.sku_code }}</span>
                    <span class="sku-chip-meta">{{ sk.package_size }}</span>
                    <span v-if="sk.grade" class="sku-chip-tag">{{ sk.grade }}</span>
                    <span v-if="sk.extraction_method" class="sku-chip-tag">{{ sk.extraction_method }}</span>
                    <span v-if="sk.test_method" class="sku-chip-tag">{{ sk.test_method }}</span>
                    <span v-if="sk.cas_no" class="mono sku-chip-cas">{{ sk.cas_no }}</span>
                  </button>
                  <button
                    v-if="(row.sku_count || 0) > 2"
                    type="button"
                    class="sku-preview-more"
                    @click="openSkuDrawer(row)"
                  >
                    +{{ (row.sku_count || 0) - 2 }} 个规格
                  </button>
                </div>
                <span v-else class="text-muted-sm">尚未配置 SKU</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" :width="canWriteProduct ? 215 : 120" fixed="right">
              <template #default="{ row }">
                <div class="row-actions-inline">
                  <el-button link type="primary" size="small" @click="openSkuDrawer(row)">
                    管理 SKU ({{ row.sku_count ?? 0 }})
                  </el-button>
                  <el-button v-perm="'product:write'" link type="info" size="small" @click="openEditSpu(row)">
                    编辑
                  </el-button>
                  <span v-perm="'product:write'" class="action-sep" aria-hidden="true" />
                  <el-button
                    v-perm="'product:write'"
                    link
                    type="danger"
                    size="small"
                    :loading="isLocked(`del-spu:${row.id}`)"
                    @click="removeSpu(row.id)"
                  >
                    删除
                  </el-button>
                </div>
              </template>
            </el-table-column>
          </ConfigurableTable>

          <div class="page-pagination">
            <el-pagination
              v-model:current-page="page"
              v-model:page-size="pageSize"
              :page-sizes="[20, 50, 100]"
              :total="total"
              layout="total, sizes, prev, pager, next"
              @current-change="loadSpus"
              @size-change="searchSpus"
            />
          </div>
        </el-tab-pane>

        <!-- Tab 2: Sales Cost Catalog -->
        <el-tab-pane label="销售成本底价表" name="cost">
          <div class="page-toolbar">
            <div class="page-toolbar-left">
              <el-input
                v-model="costKeyword"
                placeholder="搜 SKU编码 / 原料名 / 别名 / CAS号 / 颜色 / 目数"
                clearable
                prefix-icon="Search"
                style="width: 300px"
                @input="costPage = 1"
                @keyup.enter="onCostSearchEnter"
              />
              <el-select v-model="costSourceFilter" placeholder="底价来源" clearable style="width: 120px" @change="costPage = 1">
                <el-option label="库存批次" value="BATCH" />
                <el-option label="供应商报价" value="QUOTE" />
                <el-option label="历史采购" value="PURCHASE" />
                <el-option label="暂无底价" value="NONE" />
              </el-select>
              <el-select v-model="costStockFilter" placeholder="库存状态" clearable style="width: 115px" @change="costPage = 1">
                <el-option label="仅有现货" value="IN_STOCK" />
                <el-option label="暂无库存" value="OUT_OF_STOCK" />
              </el-select>
              <el-select v-model="costGradeFilter" placeholder="等级" clearable style="width: 110px" @change="costPage = 1">
                <el-option v-for="g in gradeOptions" :key="g" :label="g" :value="g" />
              </el-select>
              <el-select v-model="costExtractionFilter" placeholder="提取方式" clearable style="width: 105px" @change="costPage = 1">
                <el-option v-for="ex in extractionOptions" :key="ex" :label="ex" :value="ex" />
              </el-select>
              <el-select v-model="costTestFilter" placeholder="检测方式" clearable style="width: 105px" @change="costPage = 1">
                <el-option v-for="tm in testMethodOptions" :key="tm" :label="tm" :value="tm" />
              </el-select>
              <el-button @click="loadCostCatalog(true)">刷新底价</el-button>
              <el-button v-if="activeCostFilterCount > 0" link type="info" @click="resetCostFilters">
                重置 ({{ activeCostFilterCount }})
              </el-button>
            </div>
            <div class="page-toolbar-actions">
              <el-tooltip
                content="底价自动取数优先级：在库批次加权均价 → 有效供应商报价 → 最近采购价（下单时固化快照）"
                placement="top"
              >
                <el-tag type="info" effect="plain" style="cursor: help">
                  共 {{ filteredCostCatalog.length }} / {{ allCostCatalog.length }} 个 SKU
                </el-tag>
              </el-tooltip>
            </div>
          </div>

          <ConfigurableTable table-key="product.cost" :data="pagedCostCatalog" v-loading="costLoading" stripe size="small">
            <template #empty>
              <div class="catalog-empty">
                <p class="catalog-empty-title">暂无匹配的 SKU 底价记录</p>
                <el-button v-if="activeCostFilterCount > 0" size="small" @click="resetCostFilters">
                  清空筛选条件
                </el-button>
              </div>
            </template>

            <el-table-column prop="sku_code" label="SKU编码" min-width="125" class-name="mono" />
            <el-table-column label="原料名称 & 规格属性" min-width="230">
              <template #default="{ row }">
                <div class="spu-name-cell">
                  <span class="spu-name-text">{{ row.product_name }}</span>
                  <div class="cost-attr-row">
                    <span v-if="row.grade" class="sku-chip-tag">{{ row.grade }}</span>
                    <span v-if="row.extraction_method" class="sku-chip-tag">{{ row.extraction_method }}</span>
                    <span v-if="row.test_method" class="sku-chip-tag">{{ row.test_method }}</span>
                    <span v-if="row.mesh_size" class="sku-chip-meta">{{ row.mesh_size }}</span>
                    <span v-if="row.product_color" class="sku-chip-meta">{{ row.product_color }}</span>
                  </div>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="cas_no" label="CAS号" width="115" class-name="mono">
              <template #default="{ row }">{{ row.cas_no || "-" }}</template>
            </el-table-column>
            <el-table-column prop="package_size" label="规格" width="95" />
            <el-table-column label="可售库存" width="95" align="right" class-name="tabular">
              <template #default="{ row }">
                <span :style="{ color: Number(row.available_qty) > 0 ? 'var(--xc-positive)' : 'var(--xc-text-muted)', fontWeight: Number(row.available_qty) > 0 ? 600 : 400 }">
                  {{ row.available_qty }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="当前底价(成本)" width="135" align="right" class-name="tabular">
              <template #default="{ row }">
                <strong style="color: var(--xc-positive)">{{ formatMoney(row.cost_price) }}</strong>/{{ row.base_unit }}
              </template>
            </el-table-column>
            <el-table-column label="底价来源" width="135">
              <template #default="{ row }">
                <el-tag :type="costSourceTag(row.cost_source).type" size="small">
                  {{ costSourceTag(row.cost_source).label }}
                </el-tag>
                <el-tag
                  v-if="row.cost_source === 'QUOTE' && row.is_tax_included !== undefined"
                  size="small"
                  effect="plain"
                  :type="row.is_tax_included ? 'success' : 'warning'"
                  style="margin-left: 4px"
                >
                  {{ row.is_tax_included ? "含税" : "未税" }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="报价试算" min-width="195" align="right" class-name="tabular">
              <template #default="{ row }">
                <el-popover placement="left" :width="260" trigger="click">
                  <template #reference>
                    <el-button link type="primary" size="small">
                      <template v-if="simMarkup[row.sku_id]">
                        {{ formatMoney(Number(row.cost_price) + Number(simMarkup[row.sku_id] || 0)) }}
                        ({{ calcMargin(Number(row.cost_price), Number(simMarkup[row.sku_id] || 0)) }})
                      </template>
                      <template v-else>试算加价</template>
                    </el-button>
                  </template>
                  <div class="sim-popover">
                    <div class="sim-row">
                      <span>底价</span>
                      <strong class="tabular">{{ formatMoney(row.cost_price) }} / {{ row.base_unit }}</strong>
                    </div>
                    <div class="sim-row">
                      <span>加价 (+¥)</span>
                      <el-input-number
                        v-model="simMarkup[row.sku_id]"
                        size="small"
                        :step="10"
                        :precision="2"
                        controls-position="right"
                        style="width: 130px"
                      />
                    </div>
                    <div class="sim-row">
                      <span>对外报价</span>
                      <strong class="tabular" style="color: var(--xc-primary)">
                        {{ formatMoney(Number(row.cost_price) + Number(simMarkup[row.sku_id] || 0)) }}
                      </strong>
                    </div>
                    <div class="sim-row">
                      <span>毛利率</span>
                      <strong class="tabular">
                        {{ calcMargin(Number(row.cost_price), Number(simMarkup[row.sku_id] || 0)) }}
                      </strong>
                    </div>
                  </div>
                </el-popover>
              </template>
            </el-table-column>
          </ConfigurableTable>

          <div v-if="filteredCostCatalog.length > costPageSize" class="page-pagination">
            <el-pagination
              v-model:current-page="costPage"
              v-model:page-size="costPageSize"
              :page-sizes="[20, 50, 100]"
              :total="filteredCostCatalog.length"
              layout="total, sizes, prev, pager, next"
            />
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- Create / Edit SPU Dialog -->
    <el-dialog
      v-model="spuDialog"
      :title="editingSpuId ? '编辑原料 SPU' : '新增原料 SPU'"
      width="520px"
      @closed="spuFormRef?.clearValidate()"
    >
      <el-form ref="spuFormRef" :model="spuForm" :rules="spuRules" label-width="100px">
        <el-form-item label="原料名称" prop="product_name">
          <el-input v-model="spuForm.product_name" placeholder="请输入原料名称" />
        </el-form-item>
        <el-form-item label="别名"><el-input v-model="spuForm.product_alias" /></el-form-item>
        <el-form-item label="原料来源"><el-input v-model="spuForm.source" /></el-form-item>
        <el-form-item label="一级分类"><el-input v-model="spuForm.category" /></el-form-item>
        <el-form-item v-if="editingSpuId" label="状态">
          <el-switch v-model="spuForm.status" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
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
      size="1080px"
    >
      <div class="page-toolbar">
        <div class="page-toolbar-left" />
        <div class="page-toolbar-actions">
          <el-button v-perm="'product:write'" type="primary" size="small" icon="Plus" @click="openCreateSku">
            新增 SKU 规格
          </el-button>
        </div>
      </div>
      <ConfigurableTable table-key="product.sku" :data="skus" v-loading="loadingSkus" stripe size="small" empty-text="暂无 SKU 规格">
        <el-table-column prop="id" label="SKU ID" width="70" />
        <el-table-column prop="sku_code" label="SKU编码" min-width="115" class-name="mono" />
        <el-table-column prop="cas_no" label="CAS号" width="110" class-name="mono">
          <template #default="{ row }">{{ row.cas_no || "-" }}</template>
        </el-table-column>
        <el-table-column prop="grade" label="等级" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.grade" size="small" type="info" effect="plain">{{ row.grade }}</el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column prop="test_method" label="检测方式" width="85">
          <template #default="{ row }">
            <el-tag v-if="row.test_method" size="small" type="primary" effect="plain">{{ row.test_method }}</el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column prop="mesh_size" label="目数" width="75">
          <template #default="{ row }">{{ row.mesh_size || "-" }}</template>
        </el-table-column>
        <el-table-column prop="product_color" label="颜色" width="80" show-overflow-tooltip>
          <template #default="{ row }">{{ row.product_color || "-" }}</template>
        </el-table-column>
        <el-table-column prop="extraction_method" label="提取方式" width="85">
          <template #default="{ row }">
            <el-tag v-if="row.extraction_method" size="small" type="info" effect="plain">
              {{ row.extraction_method }}
            </el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column prop="package_size" label="包装规格" width="95" />
        <el-table-column label="单位换算" width="110">
          <template #default="{ row }">
            {{ row.aux_unit ? `1${row.aux_unit}=${row.unit_conversion}${row.base_unit}` : row.base_unit }}
          </template>
        </el-table-column>
        <el-table-column label="纯度%" width="80" align="right" class-name="tabular">
          <template #default="{ row }">{{ row.purity ?? "0.00" }}</template>
        </el-table-column>
        <el-table-column label="状态" width="76">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
              {{ row.status === 1 ? "启用" : "停用" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column v-if="canWriteProduct" label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEditSku(row)">编辑</el-button>
            <el-button
              link
              type="danger"
              size="small"
              :loading="isLocked(`del-sku:${row.id}`)"
              @click="removeSku(row.id)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </ConfigurableTable>
    </el-drawer>

    <!-- Create / Edit SKU Dialog -->
    <el-dialog
      v-model="skuDialog"
      :title="editingSkuId ? '编辑 SKU 规格' : '新增 SKU 规格'"
      width="500px"
      @closed="skuFormRef?.clearValidate()"
    >
      <el-form ref="skuFormRef" :model="skuForm" :rules="skuRules" label-width="100px">
        <el-form-item label="SKU编码" prop="sku_code">
          <el-input v-model="skuForm.sku_code" :disabled="Boolean(editingSkuId)" placeholder="如 HA-200M-1KG（创建后不可更改）" />
        </el-form-item>
        <el-form-item label="CAS号"><el-input v-model="skuForm.cas_no" placeholder="选填，如 9067-32-7" /></el-form-item>
        <el-form-item label="目数"><el-input v-model="skuForm.mesh_size" placeholder="选填，如 200目" /></el-form-item>
        <el-form-item label="颜色"><el-input v-model="skuForm.product_color" placeholder="选填，如 棕黄色 / 类白色" /></el-form-item>
        <el-form-item label="提取方式">
          <el-select
            v-model="skuForm.extraction_method"
            placeholder="请选择或输入提取方式"
            clearable
            filterable
            allow-create
            default-first-option
            style="width: 100%"
          >
            <el-option v-for="ex in extractionOptions" :key="ex" :label="ex" :value="ex" />
          </el-select>
        </el-form-item>
        <el-form-item label="等级">
          <el-select
            v-model="skuForm.grade"
            placeholder="请选择或输入原料等级"
            clearable
            filterable
            allow-create
            default-first-option
            style="width: 100%"
          >
            <el-option v-for="g in gradeOptions" :key="g" :label="g" :value="g" />
          </el-select>
        </el-form-item>
        <el-form-item label="检测方式">
          <el-select
            v-model="skuForm.test_method"
            placeholder="请选择或输入检测方式"
            clearable
            filterable
            allow-create
            default-first-option
            style="width: 100%"
          >
            <el-option v-for="tm in testMethodOptions" :key="tm" :label="tm" :value="tm" />
          </el-select>
        </el-form-item>
        <el-form-item label="包装规格" prop="package_size">
          <el-input v-model="skuForm.package_size" placeholder="如 1kg/铝箔袋" />
        </el-form-item>
        <el-form-item label="基础单位" prop="base_unit">
          <el-input v-model="skuForm.base_unit" placeholder="kg/g/L/mL" />
        </el-form-item>
        <el-form-item label="辅助单位" prop="aux_unit">
          <el-input v-model="skuForm.aux_unit" placeholder="袋/桶/瓶（留空表示仅用基础单位）" />
        </el-form-item>
        <el-form-item label="换算系数" prop="unit_conversion">
          <el-input-number v-model="skuForm.unit_conversion" :min="0.0001" :step="1" style="width: 100%" />
        </el-form-item>
        <el-form-item label="纯度(%)"><el-input-number v-model="skuForm.purity" :min="0" :max="100" :precision="2" style="width: 100%" /></el-form-item>
        <el-form-item v-if="editingSkuId" label="状态">
          <el-switch v-model="skuForm.status" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="skuDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingSku" @click="submitSku">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { orgApi } from "@/api/org";
import { productApi } from "@/api/product";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { Product, ProductSku, SkuCostItem, SysDict } from "@/types/api";
import { COST_SOURCE_LABEL, formatMoney } from "@/utils/format";
import { validateSkuUnitConfig } from "@/utils/unit";
import { confirmAction } from "@/utils/confirm";
import { isAbortError, useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import { useActionLock } from "@/composables/useActionLock";

const DEFAULT_GRADES = ["饲料级", "食品级", "化妆品级", "医药级"];
const DEFAULT_EXTRACTIONS = ["水提", "醇提"];
const DEFAULT_TEST_METHODS = ["UV", "HPLC"];

const appStore = useAppStore();
const authStore = useAuthStore();
const { run: runSpuLatest } = useLatestAsync();
const { run: runCostLatest } = useLatestAsync();
const { run: runSkuDetailLatest } = useLatestAsync();
const { isBusy: isLocked, runLocked: withLock } = useActionLock();

const canWriteProduct = computed(() => authStore.hasPerm("product:write"));
const activeTab = ref("spu");

// Dynamic dictionary options with safe fallbacks
const sysDicts = ref<SysDict[]>([]);
function dictValues(typeKey: string, fallback: string[]): string[] {
  const matched = sysDicts.value
    .filter((d) => d.dict_type === typeKey)
    .sort((a, b) => (a.sort ?? 0) - (b.sort ?? 0))
    .map((d) => d.dict_label || d.dict_code)
    .filter(Boolean);
  return matched.length ? matched : fallback;
}
const gradeOptions = computed(() => dictValues("product_grade", DEFAULT_GRADES));
const extractionOptions = computed(() => dictValues("extraction_method", DEFAULT_EXTRACTIONS));
const testMethodOptions = computed(() => dictValues("test_method", DEFAULT_TEST_METHODS));

// --- Tab 1: SPU filters ---
const loading = ref(false);
const keyword = ref("");
const categoryFilter = ref("");
const gradeFilter = ref("");
const extractionFilter = ref("");
const testMethodFilter = ref("");
const page = ref(1);
const pageSize = ref(20);
const total = ref(0);
const totalSpuKpi = ref(0);
const spus = ref<Product[]>([]);

// --- Tab 2: Cost catalog filters ---
const costLoading = ref(false);
const costKeyword = ref("");
const costSourceFilter = ref("");
const costStockFilter = ref("");
const costGradeFilter = ref("");
const costExtractionFilter = ref("");
const costTestFilter = ref("");
const allCostCatalog = ref<SkuCostItem[]>([]);
const costSearchOverride = ref<SkuCostItem[] | null>(null);
const costPage = ref(1);
const costPageSize = ref(20);
const simMarkup = reactive<Record<number, number>>({});

const categoryOptions = computed(() => {
  const set = new Set<string>();
  for (const s of spus.value) {
    if (s.category) set.add(s.category);
  }
  for (const c of allCostCatalog.value) {
    if (c.category) set.add(c.category);
  }
  return Array.from(set).sort();
});

const activeSpuFilterCount = computed(() => {
  let n = 0;
  if (keyword.value.trim()) n += 1;
  if (categoryFilter.value) n += 1;
  if (gradeFilter.value) n += 1;
  if (extractionFilter.value) n += 1;
  if (testMethodFilter.value) n += 1;
  return n;
});

const activeCostFilterCount = computed(() => {
  let n = 0;
  if (costKeyword.value.trim()) n += 1;
  if (costSourceFilter.value) n += 1;
  if (costStockFilter.value) n += 1;
  if (costGradeFilter.value) n += 1;
  if (costExtractionFilter.value) n += 1;
  if (costTestFilter.value) n += 1;
  return n;
});

const inStockSkuCount = computed(
  () => allCostCatalog.value.filter((c) => Number(c.available_qty || 0) > 0).length,
);

const missingCostSkuCount = computed(
  () => allCostCatalog.value.filter((c) => c.cost_source === "NONE").length,
);

const activeCostSourceList = computed(() => costSearchOverride.value ?? allCostCatalog.value);

const filteredCostCatalog = computed(() => {
  const kw = costKeyword.value.trim().toLowerCase();
  return activeCostSourceList.value.filter((row) => {
    if (costSourceFilter.value && row.cost_source !== costSourceFilter.value) return false;
    if (costStockFilter.value === "IN_STOCK" && Number(row.available_qty || 0) <= 0) return false;
    if (costStockFilter.value === "OUT_OF_STOCK" && Number(row.available_qty || 0) > 0) return false;
    if (costGradeFilter.value && row.grade !== costGradeFilter.value) return false;
    if (costExtractionFilter.value && row.extraction_method !== costExtractionFilter.value) return false;
    if (costTestFilter.value && row.test_method !== costTestFilter.value) return false;
    if (kw) {
      const hay = [
        row.sku_code,
        row.product_name,
        row.product_alias,
        row.cas_no,
        row.mesh_size,
        row.product_color,
        row.package_size,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      if (!hay.includes(kw)) return false;
    }
    return true;
  });
});

const pagedCostCatalog = computed(() => {
  const start = (costPage.value - 1) * costPageSize.value;
  return filteredCostCatalog.value.slice(start, start + costPageSize.value);
});

function jumpCostFilter(mode: "ALL" | "IN_STOCK" | "NO_COST") {
  activeTab.value = "cost";
  resetCostFilters();
  if (mode === "IN_STOCK") {
    costStockFilter.value = "IN_STOCK";
  } else if (mode === "NO_COST") {
    costSourceFilter.value = "NONE";
  }
}

function resetSpuFilters() {
  keyword.value = "";
  categoryFilter.value = "";
  gradeFilter.value = "";
  extractionFilter.value = "";
  testMethodFilter.value = "";
  searchSpus();
}

function resetCostFilters() {
  costKeyword.value = "";
  costSourceFilter.value = "";
  costStockFilter.value = "";
  costGradeFilter.value = "";
  costExtractionFilter.value = "";
  costTestFilter.value = "";
  costSearchOverride.value = null;
  costPage.value = 1;
}

const { trigger: debouncedSearchSpus } = useDebouncedFn(() => {
  searchSpus();
}, 300);

// --- SPU / SKU CRUD ---
const spuDialog = ref(false);
const savingSpu = ref(false);
const spuFormRef = ref<FormInstance>();
const editingSpuId = ref<number | null>(null);
const spuForm = reactive({
  product_name: "",
  product_alias: "",
  source: "",
  category: "",
  status: 1,
});
const spuRules: FormRules = {
  product_name: [{ required: true, whitespace: true, message: "请填写原料名称", trigger: "blur" }],
};

const skuDrawer = ref(false);
const loadingSkus = ref(false);
const skuDialog = ref(false);
const savingSku = ref(false);
const skuFormRef = ref<FormInstance>();
const editingSkuId = ref<number | null>(null);
const currentSpu = ref<Product | null>(null);
const skus = ref<ProductSku[]>([]);
const skuForm = reactive({
  sku_code: "",
  cas_no: "",
  mesh_size: "",
  product_color: "",
  extraction_method: "",
  grade: "",
  test_method: "",
  package_size: "1kg/袋",
  base_unit: "kg",
  aux_unit: "袋",
  unit_conversion: 1,
  purity: 0,
  status: 1,
});

const skuRules: FormRules = {
  sku_code: [{ required: true, whitespace: true, message: "请填写 SKU 编码", trigger: "blur" }],
  package_size: [{ required: true, whitespace: true, message: "请填写包装规格", trigger: "blur" }],
  base_unit: [
    {
      required: true,
      validator: (_rule, _val, cb) => {
        const err = validateSkuUnitConfig(skuForm);
        if (err && !skuForm.base_unit.trim()) cb(new Error(err));
        else cb();
      },
      trigger: ["blur", "change"],
    },
  ],
  aux_unit: [
    {
      validator: (_rule, _val, cb) => {
        const err = validateSkuUnitConfig(skuForm);
        if (err) cb(new Error(err));
        else cb();
      },
      trigger: ["blur", "change"],
    },
  ],
  unit_conversion: [
    {
      validator: (_rule, _val, cb) => {
        const err = validateSkuUnitConfig(skuForm);
        if (err) cb(new Error(err));
        else cb();
      },
      trigger: ["blur", "change"],
    },
  ],
};

function costSourceTag(src: string): { label: string; type: "success" | "primary" | "warning" | "info" } {
  const label = COST_SOURCE_LABEL[src] || "暂无底价";
  if (src === "BATCH") return { label, type: "success" };
  if (src === "QUOTE") return { label, type: "primary" };
  if (src === "PURCHASE") return { label, type: "warning" };
  return { label, type: "info" };
}

function calcMargin(cost: number, markup: number): string {
  const sell = cost + markup;
  if (sell <= 0) return "0.0%";
  return `${((markup / sell) * 100).toFixed(1)}%`;
}

async function loadCostCatalog(resetOverride = false) {
  costLoading.value = true;
  if (resetOverride) costSearchOverride.value = null;
  try {
    const list = await runCostLatest((signal) =>
      productApi.listSkuCostCatalog({ limit: 500 }, { signal }),
    );
    if (list.latest && list.data) {
      allCostCatalog.value = list.data;
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    costLoading.value = false;
  }
}

async function onCostSearchEnter() {
  const kw = costKeyword.value.trim();
  costPage.value = 1;
  if (!kw || allCostCatalog.value.length < 500) {
    costSearchOverride.value = null;
    return;
  }
  costLoading.value = true;
  try {
    const list = await runCostLatest((signal) =>
      productApi.listSkuCostCatalog({ limit: 500, keyword: kw }, { signal }),
    );
    if (list.latest && list.data) costSearchOverride.value = list.data;
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    costLoading.value = false;
  }
}

async function loadSpus() {
  loading.value = true;
  try {
    const isUnfiltered = activeSpuFilterCount.value === 0;
    const res = await runSpuLatest((signal) =>
      productApi.listSpus(
        {
          page: page.value,
          page_size: pageSize.value,
          keyword: keyword.value.trim() || undefined,
          category: categoryFilter.value || undefined,
          grade: gradeFilter.value || undefined,
          extraction_method: extractionFilter.value || undefined,
          test_method: testMethodFilter.value || undefined,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) {
      spus.value = res.data.items;
      total.value = res.data.pagination.total;
      if (isUnfiltered) {
        totalSpuKpi.value = res.data.pagination.total;
      }
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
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
    source: "",
    category: "",
    status: 1,
  });
  spuDialog.value = true;
}

function openEditSpu(row: Product) {
  editingSpuId.value = row.id;
  Object.assign(spuForm, {
    product_name: row.product_name || "",
    product_alias: row.product_alias || "",
    source: row.source || "",
    category: row.category || "",
    status: row.status ?? 1,
  });
  spuDialog.value = true;
}

async function submitSpu() {
  const valid = await spuFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  savingSpu.value = true;
  try {
    const payload = {
      product_name: spuForm.product_name.trim(),
      product_alias: spuForm.product_alias.trim(),
      source: spuForm.source.trim(),
      category: spuForm.category.trim(),
      ...(editingSpuId.value ? { status: spuForm.status } : {}),
    };
    if (editingSpuId.value) {
      await productApi.updateSpu(editingSpuId.value, payload);
      ElMessage.success("SPU 已更新");
    } else {
      await productApi.createSpu(payload);
      ElMessage.success("SPU 已创建");
    }
    spuDialog.value = false;
    await Promise.all([loadSpus(), loadCostCatalog(true)]);
    appStore.refreshSkus().catch(() => {});
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingSpu.value = false;
  }
}

async function removeSpu(id: number) {
  if (!(await confirmAction("确认删除该原料 SPU？", "删除商品"))) return;
  await withLock(`del-spu:${id}`, async () => {
    try {
      await productApi.deleteSpu(id);
      ElMessage.success("SPU 已删除");
      await Promise.all([loadSpus(), loadCostCatalog(true)]);
      appStore.refreshSkus().catch(() => {});
    } catch {
      // Error toast handled by interceptor
    }
  });
}

async function openSkuDrawer(spu: Product) {
  currentSpu.value = spu;
  skus.value = [];
  skuDrawer.value = true;
  loadingSkus.value = true;
  try {
    const detail = await runSkuDetailLatest((signal) => productApi.getSpu(spu.id, { signal }));
    if (detail.latest && detail.data) {
      skus.value = detail.data.skus || [];
    }
  } catch (err) {
    if (!isAbortError(err)) skus.value = [];
  } finally {
    loadingSkus.value = false;
  }
}

function openCreateSku() {
  editingSkuId.value = null;
  Object.assign(skuForm, {
    sku_code: "",
    cas_no: "",
    mesh_size: "",
    product_color: "",
    extraction_method: "",
    grade: "",
    test_method: "",
    package_size: "1kg/袋",
    base_unit: "kg",
    aux_unit: "袋",
    unit_conversion: 1,
    purity: 0,
    status: 1,
  });
  skuDialog.value = true;
}

function openEditSku(row: ProductSku) {
  editingSkuId.value = row.id;
  Object.assign(skuForm, {
    sku_code: row.sku_code || "",
    cas_no: row.cas_no || "",
    mesh_size: row.mesh_size || "",
    product_color: row.product_color || "",
    extraction_method: row.extraction_method || "",
    grade: row.grade || "",
    test_method: row.test_method || "",
    package_size: row.package_size || "",
    base_unit: row.base_unit || "kg",
    aux_unit: row.aux_unit || "",
    unit_conversion: Number(row.unit_conversion || 1),
    purity: row.purity !== null && row.purity !== undefined ? Number(row.purity) : 0,
    status: row.status ?? 1,
  });
  skuDialog.value = true;
}

async function submitSku() {
  if (!currentSpu.value) return;
  const valid = await skuFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  const unitErr = validateSkuUnitConfig(skuForm);
  if (unitErr) {
    ElMessage.warning(unitErr);
    return;
  }
  savingSku.value = true;
  try {
    const commonPayload = {
      cas_no: skuForm.cas_no.trim(),
      mesh_size: skuForm.mesh_size.trim(),
      product_color: skuForm.product_color.trim(),
      extraction_method: (skuForm.extraction_method || "").trim(),
      grade: (skuForm.grade || "").trim(),
      test_method: (skuForm.test_method || "").trim(),
      package_size: skuForm.package_size.trim(),
      base_unit: skuForm.base_unit.trim(),
      aux_unit: skuForm.aux_unit.trim(),
      unit_conversion: skuForm.unit_conversion,
      purity: skuForm.purity ?? 0,
    };
    if (editingSkuId.value) {
      await productApi.updateSku(editingSkuId.value, {
        ...commonPayload,
        status: skuForm.status,
      });
      ElMessage.success("SKU 已更新");
    } else {
      await productApi.createSku({
        ...commonPayload,
        sku_code: skuForm.sku_code.trim(),
        product_id: currentSpu.value.id,
      });
      ElMessage.success("SKU 已添加");
    }
    skuDialog.value = false;
    await openSkuDrawer(currentSpu.value);
    await Promise.all([loadSpus(), loadCostCatalog(true)]);
    appStore.refreshSkus().catch(() => {});
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingSku.value = false;
  }
}

async function removeSku(id: number) {
  if (!(await confirmAction("确认删除该 SKU？", "删除规格"))) return;
  await withLock(`del-sku:${id}`, async () => {
    try {
      await productApi.deleteSku(id);
      ElMessage.success("SKU 已删除");
      if (currentSpu.value) await openSkuDrawer(currentSpu.value);
      await Promise.all([loadSpus(), loadCostCatalog(true)]);
      appStore.refreshSkus().catch(() => {});
    } catch {
      // Error toast handled by interceptor
    }
  });
}

onMounted(() => {
  loadSpus();
  loadCostCatalog();
  orgApi
    .listDicts(undefined, { silent: true })
    .then((d) => {
      sysDicts.value = d;
    })
    .catch(() => {});
});
</script>

<style scoped>
.product-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.catalog-kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

@media (max-width: 900px) {
  .catalog-kpi-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.kpi-tile {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 13px 16px;
  border-radius: 12px;
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  transition: border-color 140ms var(--xc-ease), background-color 140ms var(--xc-ease);
}

.kpi-tile.is-clickable {
  cursor: pointer;
}

.kpi-tile.is-clickable:hover {
  border-color: var(--xc-primary);
}

.kpi-tile.is-warn-tile {
  border-color: rgba(161, 92, 21, 0.3);
}

.kpi-tile-label {
  font-size: 12.5px;
  color: var(--xc-text-muted);
}

.kpi-tile-value {
  font-size: 20px;
  font-weight: 600;
  color: var(--xc-text);
}

.kpi-tile-value.is-positive {
  color: var(--xc-positive);
}

.kpi-tile-value.is-warning {
  color: var(--xc-warning);
}

.spu-name-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.spu-name-top {
  display: flex;
  align-items: center;
  gap: 6px;
}

.spu-name-text {
  font-weight: 600;
  color: var(--xc-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spu-name-sub {
  font-size: 11.5px;
  color: var(--xc-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sku-preview-list {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
}

.sku-preview-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  padding: 2px 7px;
  border-radius: 5px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-muted);
  color: var(--xc-text);
  font-size: 11.5px;
  line-height: 1.4;
  cursor: pointer;
  transition: border-color 140ms var(--xc-ease), color 140ms var(--xc-ease);
}

.sku-preview-chip:hover {
  border-color: var(--xc-primary);
  color: var(--xc-primary);
}

.sku-chip-code {
  font-weight: 600;
}

.sku-chip-meta {
  color: var(--xc-text-muted);
  font-size: 11px;
}

.sku-chip-tag {
  padding: 0 4px;
  border-radius: 3px;
  background: color-mix(in srgb, var(--xc-primary) 10%, transparent);
  color: var(--xc-primary);
  font-size: 10.5px;
  font-weight: 500;
}

.sku-chip-cas {
  font-size: 10.5px;
  color: var(--xc-text-muted);
}

.sku-preview-more {
  border: none;
  background: transparent;
  color: var(--xc-primary);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  padding: 2px 4px;
}

.sku-preview-more:hover {
  text-decoration: underline;
}

.cost-attr-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}

.sim-popover {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12.5px;
}

.sim-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.text-muted-sm {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.row-actions-inline {
  display: inline-flex;
  align-items: center;
  white-space: nowrap;
}

.catalog-empty {
  padding: 28px 16px;
  text-align: center;
}

.catalog-empty-title {
  margin: 0 0 4px;
  font-size: 14px;
  font-weight: 600;
  color: var(--xc-text);
}

.catalog-empty-sub {
  margin: 0 0 12px;
  font-size: 12.5px;
  color: var(--xc-text-muted);
}
</style>
