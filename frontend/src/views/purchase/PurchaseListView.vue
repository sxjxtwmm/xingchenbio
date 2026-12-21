<template>
  <div class="purchase-page">
    <!-- Compact KPI Overview Strip -->
    <div class="po-kpi-strip">
      <div class="po-kpi-tile is-clickable" @click="quickStatusFilter(1)">
        <span class="po-kpi-label">待入库采购单</span>
        <strong class="po-kpi-value is-primary tabular">{{ pagePendingCount }}</strong>
      </div>
      <div class="po-kpi-tile is-clickable" @click="quickStatusFilter(2)">
        <span class="po-kpi-label">部分入库中</span>
        <strong class="po-kpi-value is-warning tabular">{{ pagePartialCount }}</strong>
      </div>
      <div
        class="po-kpi-tile is-clickable"
        :class="{ 'is-danger-tile': pageOverdueCount > 0 }"
        @click="quickOverdueFilter"
      >
        <span class="po-kpi-label">超期未到货</span>
        <strong class="po-kpi-value is-danger tabular">{{ pageOverdueCount }}</strong>
      </div>
      <div class="po-kpi-tile">
        <span class="po-kpi-label">本页采购总额（含运费）</span>
        <strong class="po-kpi-value tabular">{{ formatMoney(pageGrandTotal) }}</strong>
      </div>
    </div>

    <div class="page-card">
      <!-- Multi-Facet Filter Bar -->
      <div class="po-filter-bar">
        <div class="po-filter-inputs">
          <el-input
            v-model="keyword"
            placeholder="搜采购单号 / 采购人 / 供应商 / 原料名 / SKU / CAS"
            clearable
            prefix-icon="Search"
            style="width: 295px"
            @input="onKeywordInput"
            @keyup.enter="handleSearch"
            @clear="handleSearch"
          />
          <el-select
            v-model="supplierFilter"
            placeholder="供应商"
            clearable
            filterable
            style="width: 165px"
            @change="handleSearch"
          >
            <el-option
              v-for="s in appStore.suppliers"
              :key="s.id"
              :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
              :value="s.id"
            />
          </el-select>
          <el-select
            v-model="warehouseFilter"
            placeholder="目标仓库"
            clearable
            style="width: 130px"
            @change="handleSearch"
          >
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
          <el-select
            v-model="statusFilter"
            placeholder="入库状态"
            clearable
            style="width: 115px"
            @change="handleSearch"
          >
            <el-option label="待入库" :value="1" />
            <el-option label="部分入库" :value="2" />
            <el-option label="全部入库" :value="3" />
            <el-option label="已取消" :value="4" />
          </el-select>
          <el-date-picker
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            style="width: 230px"
            @change="handleSearch"
          />
          <el-checkbox v-model="overdueOnly" @change="handleSearch">仅看超期</el-checkbox>
          <el-button @click="handleSearch">查询</el-button>
          <el-button v-if="activeFilterCount > 0" link type="info" @click="resetFilters">
            重置 ({{ activeFilterCount }})
          </el-button>
        </div>
        <div class="po-filter-actions">
          <el-button v-perm="'purchase:write'" type="primary" icon="Plus" @click="openCreateDialog">
            新建采购单
          </el-button>
        </div>
      </div>

      <!-- PO Data Table -->
      <el-table :data="list" v-loading="loading" stripe size="small">
        <template #empty>
          <div class="po-empty">
            <p class="po-empty-title">
              {{ activeFilterCount > 0 ? "未找到符合条件的采购单" : "暂无采购记录" }}
            </p>
            <el-button v-if="activeFilterCount > 0" size="small" @click="resetFilters">
              清空筛选条件
            </el-button>
          </div>
        </template>

        <el-table-column prop="purchase_no" label="采购单号" min-width="155" class-name="mono" />
        <el-table-column label="供应商" min-width="175" show-overflow-tooltip>
          <template #default="{ row }">{{ appStore.supplierName(row.supplier_id, row.supplier_name) }}</template>
        </el-table-column>
        <el-table-column label="目标仓库" min-width="115" show-overflow-tooltip>
          <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
        </el-table-column>
        <el-table-column label="采购人" width="95" show-overflow-tooltip>
          <template #default="{ row }">{{ purchaserLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="货款 / 运费" width="135" align="right" class-name="tabular">
          <template #default="{ row }">
            <div class="money-stack">
              <strong>{{ formatMoney(row.total_amount) }}</strong>
              <span v-if="Number(row.shipping_fee || 0) > 0" class="money-sub">
                +运费 {{ formatMoney(row.shipping_fee) }}
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态 / 进度" width="135">
          <template #default="{ row }">
            <div class="status-stack">
              <el-tag :type="PURCHASE_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ PURCHASE_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
              <span v-if="(row.item_count || 0) > 0" class="progress-sub tabular">
                {{ row.received_item_count || 0 }}/{{ row.item_count }} 项
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="采购时间" width="155" class-name="tabular">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="预计到货日" width="145">
          <template #default="{ row }">
            <div v-if="row.expect_arrive_date" class="arrive-cell">
              <span class="mono" :class="{ 'is-overdue-text': row.is_overdue }">
                {{ row.expect_arrive_date }}
              </span>
              <el-tag v-if="row.is_overdue" type="danger" size="small" effect="dark" style="margin-left: 4px">
                超期{{ row.overdue_days }}天
              </el-tag>
            </div>
            <span v-else class="text-muted-sm">-</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="255" fixed="right">
          <template #default="{ row }">
            <div class="row-actions-inline">
              <el-button
                v-if="row.status === 1 || row.status === 2"
                v-perm="'purchase:receive'"
                link
                type="primary"
                size="small"
                @click="openReceive(row.id, 'all')"
              >
                全部入库
              </el-button>
              <el-button
                v-if="row.status === 1 || row.status === 2"
                v-perm="'purchase:receive'"
                link
                type="info"
                size="small"
                @click="openReceive(row.id, 'partial')"
              >
                分批入库
              </el-button>
              <el-button link type="info" size="small" @click="openDetail(row.id)">详情</el-button>
              <el-button
                v-if="row.status === 2"
                v-perm="'purchase:write'"
                link
                type="info"
                size="small"
                @click="openEditDialog(row)"
              >
                编辑
              </el-button>
              <el-button
                v-if="row.status === 4"
                v-perm="'purchase:write'"
                link
                type="danger"
                size="small"
                @click="deletePo(row)"
              >
                删除
              </el-button>
              <el-dropdown
                v-if="row.status === 1"
                v-perm="'purchase:write'"
                trigger="click"
                @command="(cmd: string) => handleRowCommand(cmd, row)"
              >
                <el-button link type="info" size="small" class="row-more-btn">
                  更多<el-icon class="el-icon--right"><ArrowDown /></el-icon>
                </el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="edit">编辑采购单</el-dropdown-item>
                    <el-dropdown-item command="cancel" divided>
                      <span class="dropdown-item-warning">取消采购单</span>
                    </el-dropdown-item>
                    <el-dropdown-item command="delete">
                      <span class="dropdown-item-danger">删除采购单</span>
                    </el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <div class="page-pagination">
        <el-pagination
          v-model:current-page="page"
          :page-size="20"
          :total="total"
          layout="total, prev, pager, next"
          @current-change="loadList"
        />
      </div>
    </div>

    <!-- Create PO Dialog -->
    <el-dialog v-model="createDialog" title="新建采购订单（自动带出供应商有效报价）" width="900px">
      <el-form :model="poForm" label-width="95px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="采购人">
              <el-input :model-value="currentPurchaserName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="供应商" required>
              <el-select
                v-model="poForm.supplier_id"
                placeholder="请选择供应商"
                filterable
                style="width: 100%"
                @change="onSupplierChange"
              >
                <el-option
                  v-for="s in appStore.suppliers"
                  :key="s.id"
                  :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                  :value="s.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="入库仓库" required>
              <el-select v-model="poForm.warehouse_id" placeholder="请选择目标仓库" style="width: 100%">
                <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="预计到货日">
              <el-date-picker v-model="poForm.expect_arrive_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="采购运费 (¥)">
              <el-input-number
                v-model="poForm.shipping_fee"
                :min="0"
                :precision="2"
                controls-position="right"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="采购备注">
              <el-input v-model="poForm.remark" placeholder="选填，如付款条件、包装要求等" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-table :data="poForm.items" size="small" border style="margin-bottom: 10px">
          <el-table-column label="原料 SKU *" min-width="250">
            <template #default="{ row, $index }">
              <button
                type="button"
                class="sku-select-trigger"
                @click="openPoSkuPicker('single', $index)"
              >
                <div v-if="skuById(row.sku_id)" class="sku-trigger-filled">
                  <div class="sku-trigger-main">
                    <span class="mono">{{ skuById(row.sku_id)?.sku_code }}</span>
                    <span>· {{ skuById(row.sku_id)?.product_name }}</span>
                  </div>
                  <div class="sku-trigger-sub">
                    <span>{{ skuById(row.sku_id)?.package_size }}</span>
                    <span v-if="skuById(row.sku_id)?.cas_no" class="mono">· {{ skuById(row.sku_id)?.cas_no }}</span>
                    <span v-if="skuById(row.sku_id)?.grade">· {{ skuById(row.sku_id)?.grade }}</span>
                  </div>
                </div>
                <span v-else class="sku-trigger-placeholder">点击搜索选择原料 SKU...</span>
                <span class="sku-trigger-action">选择</span>
              </button>
            </template>
          </el-table-column>
          <el-table-column label="匹配报价" width="140">
            <template #default="{ row }">
              <el-tag v-if="row.quote_no" type="success" size="small" class="mono">{{ row.quote_no }}</el-tag>
              <span v-else style="font-size: 11px; color: var(--xc-text-muted)">无有效报价</span>
            </template>
          </el-table-column>
          <el-table-column label="采购数量 *" width="215">
            <template #default="{ row }">
              <div class="po-qty-row">
                <el-input-number
                  v-model="row.quantity"
                  :min="0.0001"
                  :precision="4"
                  size="small"
                  controls-position="right"
                  style="width: 112px"
                  @change="onPoQtyOrUnitChange(row)"
                />
                <el-select
                  v-model="row.unit"
                  size="small"
                  style="width: 78px"
                  placeholder="单位"
                  @change="onPoQtyOrUnitChange(row)"
                >
                  <el-option v-for="u in poUnitOptionsForRow(row)" :key="u" :label="u" :value="u" />
                </el-select>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="采购总价 (¥) *" width="145">
            <template #default="{ row }">
              <el-input-number
                v-model="row.total_price"
                :min="0"
                :precision="2"
                size="small"
                controls-position="right"
                placeholder="输入总价"
                style="width: 120px"
                @change="onPoTotalPriceChange(row)"
              />
              <div
                v-if="row.quote_id && !row.price_overridden"
                style="font-size: 11px; color: var(--xc-positive); line-height: 1.3; margin-top: 2px"
              >
                按报价由后端自动核算
              </div>
            </template>
          </el-table-column>
          <el-table-column label="采购单价（自动）" width="145" align="right" class-name="tabular">
            <template #default="{ row }">
              <div>
                <span>¥{{ computedPoDisplayUnitPrice(row).toFixed(4) }}</span>
                <span v-if="row.unit" class="po-unit-tag">/{{ row.unit }}</span>
              </div>
              <div
                v-if="poBaseConversionHint(row)"
                style="font-size: 11px; color: var(--xc-text-muted); line-height: 1.3"
              >
                {{ poBaseConversionHint(row) }}
              </div>
            </template>
          </el-table-column>
          <el-table-column width="52" align="center">
            <template #default="{ $index }">
              <el-button v-if="poForm.items.length > 1" link type="danger" @click="poForm.items.splice($index, 1)">删</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px">
          <div style="display: flex; gap: 8px">
            <el-button size="small" type="primary" plain @click="openPoSkuPicker('multiple')">
              + 批量挑选原料 SKU
            </el-button>
            <el-button size="small" @click="addPoLine">+ 添加空行</el-button>
          </div>
          <div style="font-size: 13px" class="tabular">
            货款合计：<strong>{{ formatMoney(poItemsTotal) }}</strong>
            <span style="margin-left: 14px">采购运费：<strong>{{ formatMoney(poForm.shipping_fee || 0) }}</strong></span>
            <span style="margin-left: 14px">
              含运费总额：<strong style="color: var(--el-color-primary)">{{ formatMoney(poItemsTotal + Number(poForm.shipping_fee || 0)) }}</strong>
            </span>
          </div>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="creatingPo" @click="submitCreate">创建采购单</el-button>
      </template>
    </el-dialog>

    <!-- Edit PO Dialog -->
    <el-dialog v-model="editDialog" :title="`编辑采购单 - ${editingPo?.purchase_no || ''}`" width="480px">
      <el-alert
        v-if="editingPo?.status === 2"
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
        title="该采购单已部分入库，收货仓库和采购运费已锁定，仅支持修改预计到货日与备注。"
      />
      <el-form :model="editForm" label-width="95px">
        <el-form-item label="目标仓库" required>
          <el-select
            v-model="editForm.warehouse_id"
            :disabled="editingPo?.status === 2"
            style="width: 100%"
          >
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="采购运费 (¥)">
          <el-input-number
            v-model="editForm.shipping_fee"
            :disabled="editingPo?.status === 2"
            :min="0"
            :precision="2"
            controls-position="right"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="预计到货日">
          <el-date-picker
            v-model="editForm.expect_arrive_date"
            type="date"
            value-format="YYYY-MM-DD"
            clearable
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="采购备注">
          <el-input v-model="editForm.remark" type="textarea" :rows="2" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingEdit" @click="submitEdit">保存修改</el-button>
      </template>
    </el-dialog>

    <!-- Detail Drawer -->
    <el-drawer v-model="detailDrawer" :title="`采购单详情 - ${activePo?.purchase_no || ''}`" size="860px">
      <div v-if="activePo">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="采购单号">{{ activePo.purchase_no }}</el-descriptions-item>
          <el-descriptions-item label="采购时间">{{ formatDateTime(activePo.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="货款总金额">{{ formatMoney(activePo.total_amount) }}</el-descriptions-item>
          <el-descriptions-item label="采购运费">{{ formatMoney(activePo.shipping_fee) }}</el-descriptions-item>
          <el-descriptions-item label="预计到货日">{{ activePo.expect_arrive_date || "-" }}</el-descriptions-item>
          <el-descriptions-item label="采购人">{{ purchaserLabel(activePo) }}</el-descriptions-item>
          <el-descriptions-item label="供应商">{{ appStore.supplierName(activePo.supplier_id, activePo.supplier_name) }}</el-descriptions-item>
          <el-descriptions-item label="目标仓库">{{ appStore.warehouseName(activePo.warehouse_id, activePo.warehouse_name) }}</el-descriptions-item>
          <el-descriptions-item label="采购备注">{{ activePo.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>采购明细</h4>
        <el-table :data="activePo.items || []" size="small" stripe style="margin-bottom: 16px">
          <el-table-column prop="id" label="明细ID" width="75" />
          <el-table-column label="货物名称" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.product_name || `SKU #${row.sku_id}` }}</template>
          </el-table-column>
          <el-table-column label="规格" width="100">
            <template #default="{ row }">{{ row.package_size || "-" }}</template>
          </el-table-column>
          <el-table-column label="关联报价" width="145" class-name="mono">
            <template #default="{ row }">
              <el-tag v-if="row.quote_no || row.quote_id" type="success" size="small">
                {{ row.quote_no || `#${row.quote_id}` }}
              </el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column label="采购量" width="95" align="right" class-name="tabular">
            <template #default="{ row }">{{ row.quantity }} {{ row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column label="已入库" width="95" align="right" class-name="tabular">
            <template #default="{ row }">{{ row.inbound_qty }} {{ row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column label="采购总价" width="95" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.total_price) }}</template>
          </el-table-column>
          <el-table-column prop="unit_price" label="单价" width="95" align="right" class-name="tabular" />
        </el-table>

        <h4>入库批次记录 ({{ activePo.batches?.length || 0 }})</h4>
        <el-table :data="activePo.batches || []" size="small" stripe empty-text="暂无入库记录">
          <el-table-column prop="inbound_no" label="入库单号" min-width="165" class-name="mono">
            <template #default="{ row }">{{ row.inbound_no || "-" }}</template>
          </el-table-column>
          <el-table-column prop="batch_no" label="批次号" min-width="120" class-name="mono" />
          <el-table-column prop="tracking_no" label="物流单号" min-width="130" class-name="mono">
            <template #default="{ row }">{{ row.tracking_no || "-" }}</template>
          </el-table-column>
          <el-table-column prop="goods_name" label="货物名称" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.goods_name || "-" }}</template>
          </el-table-column>
          <el-table-column prop="spec" label="规格" width="95">
            <template #default="{ row }">{{ row.spec || "-" }}</template>
          </el-table-column>
          <el-table-column label="重量" width="95" align="right">
            <template #default="{ row }">{{ formatWeight(row.weight) }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="当前库存余量" width="105" align="right" />
          <el-table-column prop="production_date" label="生产日期" width="105">
            <template #default="{ row }">{{ row.production_date || "-" }}</template>
          </el-table-column>
          <el-table-column prop="expire_date" label="保质期至" width="105">
            <template #default="{ row }">{{ row.expire_date || "-" }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>

    <!-- Receive Dialog (Partial / Full Inbound) -->
    <el-dialog
      v-model="receiveDialog"
      :title="receiveMode === 'all' ? '采购全部入库' : '采购分批入库'"
      :width="receiveMode === 'all' ? '1180px' : '580px'"
    >
      <el-form :model="recForm" label-width="100px">
        <el-form-item label="预计入库单号">
          <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
            <el-tag type="primary" class="mono" style="font-size: 13px">
              {{ previewInboundNo || "提交时自动生成" }}
            </el-tag>
            <span style="font-size: 12px; color: var(--xc-text-muted)">
              按「CG+日期-仓库编码-当日流水」自动递增，次日重置从 0001 开始
            </span>
          </div>
        </el-form-item>
        <el-form-item label="物流单号" required>
          <el-input v-model="recForm.tracking_no" placeholder="必填，请输入入库物流单号" />
        </el-form-item>

        <!-- Single-item partial inbound -->
        <template v-if="receiveMode === 'partial' && recForm.items[0]">
          <el-form-item label="采购明细" required>
            <el-select
              v-model="recForm.items[0].purchase_item_id"
              style="width: 100%"
              @change="onPartialItemChange"
            >
              <el-option
                v-for="it in pendingItems"
                :key="it.id"
                :label="`明细#${it.id} · ${it.product_name || `SKU:${it.sku_id}`} (${it.package_size || '-'}) 待入:${pendingQty(it)}`"
                :value="it.id"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="货物名称" required>
            <el-input v-model="recForm.items[0].goods_name" placeholder="必填，是什么货物" />
          </el-form-item>
          <el-form-item label="货物规格" required>
            <el-input v-model="recForm.items[0].spec" placeholder="必填，如 25kg/桶" />
          </el-form-item>
          <el-form-item label="货物重量" required>
            <WeightInput
              v-model="recForm.items[0].weight"
              v-model:unit="recForm.items[0].weight_unit"
              placeholder="必填，支持 g / kg"
            />
          </el-form-item>
          <el-form-item label="本次入库量" required>
            <div style="display: flex; align-items: center; gap: 8px; width: 100%">
              <el-input-number
                v-model="recForm.items[0].inbound_qty"
                :min="0.0001"
                :precision="4"
                style="flex: 1"
              />
              <span v-if="recForm.items[0].base_unit" class="po-unit-tag">{{ recForm.items[0].base_unit }}</span>
            </div>
          </el-form-item>
          <el-form-item label="原料批次号">
            <el-input v-model="recForm.items[0].batch_no" placeholder="选填，可填厂家批号；留空自动生成独立 LOT 批号" />
          </el-form-item>
          <el-form-item label="生产日期">
            <el-date-picker
              v-model="recForm.items[0].production_date"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="选填，批次生产日期"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="保质期至">
            <el-date-picker
              v-model="recForm.items[0].expire_date"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="选填，保质期到期日"
              style="width: 100%"
            />
          </el-form-item>
        </template>

        <!-- Multi-item full inbound -->
        <template v-else>
          <el-table :data="recForm.items" size="small" border style="margin-bottom: 12px">
            <el-table-column label="采购明细" width="95">
              <template #default="{ row }">明细 #{{ row.purchase_item_id }}</template>
            </el-table-column>
            <el-table-column label="货物名称 *" min-width="150">
              <template #default="{ row }">
                <el-input v-model="row.goods_name" size="small" placeholder="是什么货物" />
              </template>
            </el-table-column>
            <el-table-column label="规格 *" width="120">
              <template #default="{ row }">
                <el-input v-model="row.spec" size="small" placeholder="如 25kg/桶" />
              </template>
            </el-table-column>
            <el-table-column label="货物重量 *" width="235">
              <template #default="{ row }">
                <WeightInput
                  v-model="row.weight"
                  v-model:unit="row.weight_unit"
                  compact
                  placeholder="重量"
                />
              </template>
            </el-table-column>
            <el-table-column label="入库量" width="110" align="right" class-name="tabular">
              <template #default="{ row }">
                <strong>{{ row.inbound_qty }}</strong>
                <span v-if="row.base_unit" class="po-unit-tag" style="margin-left: 3px">{{ row.base_unit }}</span>
              </template>
            </el-table-column>
            <el-table-column label="原料批次号" width="160">
              <template #default="{ row }">
                <el-input v-model="row.batch_no" size="small" placeholder="可填厂家批号/留空自动生成LOT" />
              </template>
            </el-table-column>
            <el-table-column label="生产日期" width="145">
              <template #default="{ row }">
                <el-date-picker
                  v-model="row.production_date"
                  type="date"
                  value-format="YYYY-MM-DD"
                  size="small"
                  style="width: 125px"
                />
              </template>
            </el-table-column>
            <el-table-column label="保质期至" width="145">
              <template #default="{ row }">
                <el-date-picker
                  v-model="row.expire_date"
                  type="date"
                  value-format="YYYY-MM-DD"
                  size="small"
                  style="width: 125px"
                />
              </template>
            </el-table-column>
          </el-table>
        </template>

        <el-form-item label="入库备注">
          <el-input v-model="recForm.remark" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="receiveDialog = false">取消</el-button>
        <el-button type="primary" :loading="receiving" @click="submitReceive">
          {{ receiveMode === "all" ? "确认全部入库" : "确认入库" }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Reusable SKU Picker Dialog -->
    <SkuPickerDialog
      v-model="skuPickerOpen"
      :catalog="skuCatalog"
      :mode="skuPickerMode"
      :current-sku-id="skuPickerTargetIdx !== null ? poForm.items[skuPickerTargetIdx]?.sku_id : undefined"
      :existing-sku-ids="poExistingSkuIds"
      @confirm="onPoSkuPicked"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import WeightInput, { type WeightUnit } from "@/components/WeightInput.vue";
import { authApi } from "@/api/auth";
import { inventoryApi } from "@/api/inventory";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import { purchaseApi } from "@/api/purchase";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type {
  PurchaseOrder,
  PurchaseOrderItem,
  SkuCostItem,
  SupplierQuote,
} from "@/types/api";
import { formatDateTime, formatMoney, PURCHASE_STATUS_MAP } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";
import {
  isSameUnit,
  normalizeUnitLabel,
  trySkuUnitConvert,
} from "@/utils/unit";

const PO_UNIT_OPTIONS = ["mg", "g", "kg", "t", "ml", "L"] as const;

interface PoLineDraft {
  sku_id: number | undefined;
  quote_id: number | null;
  quote_no: string;
  quantity: number;
  unit: string;
  total_price: number;
  price_overridden: boolean;
}

interface ReceiveLineDraft {
  purchase_item_id: number;
  base_unit: string;
  inbound_qty: number;
  batch_no: string;
  goods_name: string;
  spec: string;
  weight: number | undefined;
  weight_unit: WeightUnit;
  production_date: string | undefined;
  expire_date: string | undefined;
}

const appStore = useAppStore();
const authStore = useAuthStore();

const currentPurchaserName = computed(() => {
  const empId = authStore.user?.employee_id;
  if (empId) {
    const emp = appStore.employees.find((e) => e.id === empId);
    if (emp?.name) return emp.name;
  }
  return authStore.user?.username || "-";
});

function purchaserLabel(po: PurchaseOrder): string {
  if (po.purchaser_name) return po.purchaser_name;
  if (po.employee_id) {
    const emp = appStore.employees.find((e) => e.id === po.employee_id);
    if (emp?.name) return emp.name;
    return `员工 #${po.employee_id}`;
  }
  return "-";
}

function pendingQty(it: PurchaseOrderItem): number {
  return Math.max(0, Number((Number(it.quantity) - Number(it.inbound_qty || 0)).toFixed(4)));
}

// --- List & Filters ---
const loading = ref(false);
const keyword = ref("");
const supplierFilter = ref<number | undefined>(undefined);
const warehouseFilter = ref<number | undefined>(undefined);
const statusFilter = ref<number | undefined>(undefined);
const dateRange = ref<[string, string] | null>(null);
const overdueOnly = ref(false);
const page = ref(1);
const total = ref(0);
const list = ref<PurchaseOrder[]>([]);
let kwDebounceTimer: ReturnType<typeof setTimeout> | null = null;

const activeFilterCount = computed(() => {
  let n = 0;
  if (keyword.value.trim()) n += 1;
  if (supplierFilter.value !== undefined) n += 1;
  if (warehouseFilter.value !== undefined) n += 1;
  if (statusFilter.value !== undefined) n += 1;
  if (dateRange.value && dateRange.value.length === 2) n += 1;
  if (overdueOnly.value) n += 1;
  return n;
});

const pagePendingCount = computed(() => list.value.filter((r) => r.status === 1).length);
const pagePartialCount = computed(() => list.value.filter((r) => r.status === 2).length);
const pageOverdueCount = computed(() => list.value.filter((r) => r.is_overdue).length);
const pageGrandTotal = computed(() =>
  list.value
    .filter((r) => r.status !== 4)
    .reduce((acc, r) => acc + Number(r.total_amount || 0) + Number(r.shipping_fee || 0), 0),
);

function handleRowCommand(cmd: string, row: PurchaseOrder) {
  if (cmd === "edit") {
    openEditDialog(row);
  } else if (cmd === "cancel") {
    cancelPo(row.id);
  } else if (cmd === "delete") {
    deletePo(row);
  }
}

function quickStatusFilter(status: number) {
  overdueOnly.value = false;
  statusFilter.value = statusFilter.value === status ? undefined : status;
  handleSearch();
}

function quickOverdueFilter() {
  statusFilter.value = undefined;
  overdueOnly.value = !overdueOnly.value;
  handleSearch();
}

function resetFilters() {
  keyword.value = "";
  supplierFilter.value = undefined;
  warehouseFilter.value = undefined;
  statusFilter.value = undefined;
  dateRange.value = null;
  overdueOnly.value = false;
  handleSearch();
}

function onKeywordInput() {
  if (kwDebounceTimer) clearTimeout(kwDebounceTimer);
  kwDebounceTimer = setTimeout(() => {
    handleSearch();
  }, 300);
}

// --- Create PO ---
const createDialog = ref(false);
const creatingPo = ref(false);
const skuCatalog = ref<SkuCostItem[]>([]);
const supplierQuotes = ref<SupplierQuote[]>([]);

const skuPickerOpen = ref(false);
const skuPickerMode = ref<"single" | "multiple">("single");
const skuPickerTargetIdx = ref<number | null>(null);

const poExistingSkuIds = computed(() =>
  poForm.items.map((it) => it.sku_id).filter((id): id is number => typeof id === "number"),
);

function skuById(skuId?: number): SkuCostItem | undefined {
  if (!skuId) return undefined;
  return skuCatalog.value.find((s) => s.sku_id === skuId) || appStore.skus.find((s) => s.sku_id === skuId);
}

function poUnitOptionsForRow(row: PoLineDraft): string[] {
  const opts: string[] = [...PO_UNIT_OPTIONS];
  const sku = skuById(row.sku_id);
  const addOpt = (u?: string | null) => {
    const clean = normalizeUnitLabel(u);
    if (clean && !opts.some((x) => x.toLowerCase() === clean.toLowerCase())) {
      opts.push(clean);
    }
  };
  addOpt(sku?.base_unit);
  addOpt(sku?.aux_unit);
  addOpt(row.unit);
  return opts;
}

function makePoLine(skuId?: number): PoLineDraft {
  const baseUnit = normalizeUnitLabel(skuBaseUnit(skuId)) || "kg";
  return {
    sku_id: skuId,
    quote_id: null,
    quote_no: "",
    quantity: 1,
    unit: baseUnit,
    total_price: 0,
    price_overridden: false,
  };
}

function convertedPoBaseQty(row: PoLineDraft): number | null {
  const qty = Number(row.quantity || 0);
  if (qty <= 0) return 0;
  const sku = skuById(row.sku_id);
  const baseUnit = sku?.base_unit || skuBaseUnit(row.sku_id);
  if (!baseUnit) return qty;
  return trySkuUnitConvert(qty, row.unit || baseUnit, baseUnit, {
    base_unit: baseUnit,
    aux_unit: sku?.aux_unit,
    unit_conversion: sku?.unit_conversion,
  });
}

function computedPoDisplayUnitPrice(row: PoLineDraft): number {
  const qty = Number(row.quantity || 0);
  const totalPrice = Number(row.total_price || 0);
  if (qty <= 0 || totalPrice <= 0) return 0;
  return Number((totalPrice / qty).toFixed(4));
}

function computedPoBaseUnitPrice(row: PoLineDraft): number {
  const baseQty = convertedPoBaseQty(row);
  const totalPrice = Number(row.total_price || 0);
  if (!baseQty || baseQty <= 0 || totalPrice <= 0) return 0;
  return Number((totalPrice / baseQty).toFixed(4));
}

function poBaseConversionHint(row: PoLineDraft): string {
  const baseUnit = skuBaseUnit(row.sku_id);
  if (!baseUnit) return "";
  if (isSameUnit(row.unit, baseUnit)) return "";
  const baseQty = convertedPoBaseQty(row);
  if (baseQty === null) return `与基准单位 ${baseUnit} 不兼容`;
  return `折合 ${baseQty}${baseUnit} · ¥${computedPoBaseUnitPrice(row).toFixed(4)}/${baseUnit}`;
}

function onPoQtyOrUnitChange(row: PoLineDraft) {
  if (!row.sku_id) return;
  if (row.price_overridden) return;
  const baseQty = convertedPoBaseQty(row);
  if (baseQty === null || baseQty <= 0) return;
  const matched = supplierQuotes.value.find((q) => q.sku_id === row.sku_id);
  if (matched) {
    row.total_price = Number((baseQty * Number(matched.quote_price)).toFixed(2));
  }
}

function onPoTotalPriceChange(row: PoLineDraft) {
  row.price_overridden = true;
}

const poForm = reactive({
  supplier_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  expect_arrive_date: undefined as string | undefined,
  shipping_fee: 0,
  remark: "",
  items: [makePoLine()] as PoLineDraft[],
});

const poItemsTotal = computed(() =>
  poForm.items.reduce((acc, it) => acc + Number(it.total_price || 0), 0),
);

function applyQuoteToPoLine(row: PoLineDraft) {
  if (!row.sku_id) {
    row.quote_id = null;
    row.quote_no = "";
    return;
  }
  const baseUnit = skuBaseUnit(row.sku_id);
  if (baseUnit) {
    row.unit = normalizeUnitLabel(baseUnit);
  }
  const baseQty = convertedPoBaseQty(row) ?? Number(row.quantity || 0);
  const matched = supplierQuotes.value.find((q) => q.sku_id === row.sku_id);
  if (matched) {
    row.quote_id = matched.id;
    row.quote_no = matched.quote_no;
    row.price_overridden = false;
    row.total_price = Number((baseQty * Number(matched.quote_price)).toFixed(2));
  } else {
    row.quote_id = null;
    row.quote_no = "";
    row.price_overridden = true;
    const skuMeta = skuCatalog.value.find((c) => c.sku_id === row.sku_id);
    if (!row.total_price && skuMeta && Number(skuMeta.cost_price) > 0) {
      row.total_price = Number((baseQty * Number(skuMeta.cost_price)).toFixed(2));
    }
  }
}

async function loadSupplierActiveQuotes(supplierId?: number) {
  if (!supplierId) {
    supplierQuotes.value = [];
    return;
  }
  try {
    const res = await partnerApi.listQuotes({
      supplier_id: supplierId,
      active_only: true,
      page_size: 100,
    });
    supplierQuotes.value = res.items;
  } catch {
    supplierQuotes.value = [];
  }
}

async function onSupplierChange() {
  await loadSupplierActiveQuotes(poForm.supplier_id);
  poForm.items.forEach((row) => applyQuoteToPoLine(row));
}

function openPoSkuPicker(mode: "single" | "multiple", targetIdx?: number) {
  skuPickerMode.value = mode;
  skuPickerTargetIdx.value = targetIdx ?? null;
  skuPickerOpen.value = true;
}

function onPoSkuPicked(picked: SkuCostItem[]) {
  if (!picked.length) return;
  if (skuPickerMode.value === "single" && skuPickerTargetIdx.value !== null) {
    const row = poForm.items[skuPickerTargetIdx.value];
    if (row) {
      row.sku_id = picked[0].sku_id;
      row.total_price = 0;
      applyQuoteToPoLine(row);
    }
    return;
  }
  // Multiple mode: replace empty placeholder rows first, then append new ones
  const existing = new Set(poExistingSkuIds.value);
  for (const sk of picked) {
    if (existing.has(sk.sku_id)) continue;
    const emptyRow = poForm.items.find((r) => !r.sku_id);
    if (emptyRow) {
      emptyRow.sku_id = sk.sku_id;
      emptyRow.total_price = 0;
      applyQuoteToPoLine(emptyRow);
    } else {
      const line = makePoLine(sk.sku_id);
      applyQuoteToPoLine(line);
      poForm.items.push(line);
    }
    existing.add(sk.sku_id);
  }
}

function addPoLine() {
  poForm.items.push(makePoLine());
}

async function openCreateDialog() {
  try {
    skuCatalog.value = await productApi.listSkuCostCatalog({ limit: 500 });
  } catch {
    skuCatalog.value = [];
  }
  poForm.supplier_id = appStore.suppliers[0]?.id;
  poForm.warehouse_id = appStore.warehouses[0]?.id;
  poForm.expect_arrive_date = undefined;
  poForm.shipping_fee = 0;
  poForm.remark = "";
  await loadSupplierActiveQuotes(poForm.supplier_id);
  const firstLine = makePoLine(skuCatalog.value[0]?.sku_id);
  applyQuoteToPoLine(firstLine);
  poForm.items = [firstLine];
  createDialog.value = true;
}

// --- Edit PO ---
const editDialog = ref(false);
const savingEdit = ref(false);
const editingPo = ref<PurchaseOrder | null>(null);
const editForm = reactive({
  warehouse_id: undefined as number | undefined,
  shipping_fee: 0,
  expect_arrive_date: undefined as string | undefined,
  remark: "",
});

function openEditDialog(row: PurchaseOrder) {
  editingPo.value = row;
  editForm.warehouse_id = row.warehouse_id;
  editForm.shipping_fee = Number(row.shipping_fee || 0);
  editForm.expect_arrive_date = row.expect_arrive_date || undefined;
  editForm.remark = row.remark || "";
  editDialog.value = true;
}

async function submitEdit() {
  if (!editingPo.value) return;
  savingEdit.value = true;
  try {
    const payload: Record<string, unknown> = {
      expect_arrive_date: editForm.expect_arrive_date || null,
      remark: editForm.remark.trim(),
    };
    if (editingPo.value.status === 1) {
      payload.warehouse_id = editForm.warehouse_id;
      payload.shipping_fee = editForm.shipping_fee || 0;
    }
    await purchaseApi.update(editingPo.value.id, payload);
    editDialog.value = false;
    ElMessage.success("采购单已更新");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    savingEdit.value = false;
  }
}

// --- Detail & Receive ---
const detailDrawer = ref(false);
const receiveDialog = ref(false);
const receiving = ref(false);
const receiveMode = ref<"partial" | "all">("partial");
const previewInboundNo = ref("");
const activePo = ref<PurchaseOrder | null>(null);
const pendingItems = computed(() =>
  (activePo.value?.items || []).filter((it) => pendingQty(it) > 0),
);

const recForm = reactive({
  tracking_no: "",
  remark: "",
  idempotency_key: "",
  items: [] as ReceiveLineDraft[],
});

function makeReceiveDraft(it: PurchaseOrderItem): ReceiveLineDraft {
  return {
    purchase_item_id: it.id,
    base_unit: it.base_unit || "",
    inbound_qty: pendingQty(it),
    batch_no: "",
    goods_name: it.product_name || "",
    spec: it.package_size || "",
    weight: undefined,
    weight_unit: "kg",
    production_date: undefined,
    expire_date: undefined,
  };
}

function onPartialItemChange(itemId: number) {
  const matched = pendingItems.value.find((it) => it.id === itemId);
  if (!matched || !recForm.items[0]) return;
  recForm.items[0].base_unit = matched.base_unit || "";
  recForm.items[0].inbound_qty = pendingQty(matched);
  recForm.items[0].goods_name = matched.product_name || "";
  recForm.items[0].spec = matched.package_size || "";
}

async function loadList() {
  loading.value = true;
  try {
    const res = await purchaseApi.list({
      page: page.value,
      page_size: 20,
      keyword: keyword.value.trim() || undefined,
      supplier_id: supplierFilter.value,
      warehouse_id: warehouseFilter.value,
      status: statusFilter.value,
      start_date: dateRange.value?.[0] || undefined,
      end_date: dateRange.value?.[1] || undefined,
      overdue_only: overdueOnly.value || undefined,
    });
    list.value = res.items;
    total.value = res.pagination.total;
  } finally {
    loading.value = false;
  }
}

function handleSearch() {
  page.value = 1;
  loadList();
}

async function submitCreate() {
  if (!poForm.supplier_id) {
    ElMessage.warning("请选择供应商");
    return;
  }
  if (!poForm.warehouse_id) {
    ElMessage.warning("请选择入库仓库");
    return;
  }
  const validItems: Array<Record<string, unknown>> = [];
  for (const it of poForm.items) {
    if (!it.sku_id) continue;
    if (!it.quantity || it.quantity <= 0) {
      ElMessage.warning("采购数量必须大于 0");
      return;
    }
    // 原始数量与单位直接交给后端权威换算；关联报价且未手动改价时不传价格，由后端按数据库报价核算
    const useServerQuotePricing = Boolean(it.quote_id) && !it.price_overridden;
    validItems.push({
      sku_id: it.sku_id,
      ...(it.quote_id ? { quote_id: it.quote_id } : {}),
      quantity: it.quantity,
      unit: (it.unit || "").trim(),
      ...(!useServerQuotePricing ? { total_price: it.total_price } : {}),
    });
  }
  if (!validItems.length) {
    ElMessage.warning("请至少选择一个原料 SKU");
    return;
  }
  creatingPo.value = true;
  try {
    await purchaseApi.create({
      supplier_id: poForm.supplier_id,
      warehouse_id: poForm.warehouse_id,
      expect_arrive_date: poForm.expect_arrive_date || undefined,
      shipping_fee: poForm.shipping_fee || 0,
      remark: poForm.remark.trim(),
      items: validItems,
    });
    createDialog.value = false;
    ElMessage.success("采购单创建成功");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    creatingPo.value = false;
  }
}

async function openDetail(id: number) {
  try {
    activePo.value = await purchaseApi.get(id);
    detailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function openReceive(id: number, mode: "partial" | "all") {
  try {
    activePo.value = await purchaseApi.get(id);
  } catch {
    return;
  }
  const remain = (activePo.value.items || []).filter((it) => pendingQty(it) > 0);
  if (!remain.length) {
    ElMessage.info("该采购单已无待入库明细");
    return;
  }
  receiveMode.value = mode;
  recForm.tracking_no = "";
  recForm.remark = "";
  recForm.idempotency_key = "";
  recForm.items =
    mode === "all" ? remain.map((it) => makeReceiveDraft(it)) : [makeReceiveDraft(remain[0])];
  previewInboundNo.value = "";
  authApi
    .issueIdempotencyToken(`po_recv_${id}`)
    .then((res) => {
      if (receiveDialog.value && activePo.value?.id === id) {
        recForm.idempotency_key = res.idempotency_key;
      }
    })
    .catch(() => {});
  inventoryApi
    .previewInboundNo({ inbound_type: "CG", warehouse_id: activePo.value.warehouse_id })
    .then((res) => {
      previewInboundNo.value = res.inbound_no;
    })
    .catch(() => {});
  receiveDialog.value = true;
}

async function submitReceive() {
  if (!activePo.value) return;
  const trackingNo = recForm.tracking_no.trim();
  if (!trackingNo) {
    ElMessage.warning("请填写物流单号");
    return;
  }
  const payloadItems: Array<Record<string, unknown>> = [];
  for (let i = 0; i < recForm.items.length; i += 1) {
    const line = recForm.items[i];
    const prefix = recForm.items.length > 1 ? `第 ${i + 1} 行` : "";
    if (!line.goods_name.trim()) {
      ElMessage.warning(`${prefix}请填写货物名称`);
      return;
    }
    if (!line.spec.trim()) {
      ElMessage.warning(`${prefix}请填写货物规格`);
      return;
    }
    if (!line.weight || line.weight <= 0) {
      ElMessage.warning(`${prefix}请填写大于 0 的货物重量`);
      return;
    }
    if (!line.inbound_qty || line.inbound_qty <= 0) {
      ElMessage.warning(`${prefix}本次入库量必须大于 0`);
      return;
    }
    if (line.production_date && line.expire_date && line.production_date > line.expire_date) {
      ElMessage.warning(`${prefix}生产日期不能晚于保质期到期日`);
      return;
    }
    payloadItems.push({
      purchase_item_id: line.purchase_item_id,
      inbound_qty: line.inbound_qty,
      batch_no: line.batch_no.trim(),
      goods_name: line.goods_name.trim(),
      spec: line.spec.trim(),
      weight: line.weight,
      weight_unit: line.weight_unit,
      ...(line.production_date ? { production_date: line.production_date } : {}),
      ...(line.expire_date ? { expire_date: line.expire_date } : {}),
    });
  }

  if (receiveMode.value === "all") {
    const totalQty = recForm.items.reduce((sum, it) => sum + Number(it.inbound_qty || 0), 0);
    const whName = appStore.warehouseName(activePo.value.warehouse_id, activePo.value.warehouse_name);
    const confirmed = await confirmAction(
      `确认对采购单【${activePo.value.purchase_no}】执行全部入库？入库仓库：${whName}，物流单号：${trackingNo}，共 ${payloadItems.length} 个品项（合计入库量 ${totalQty}）。确认后将写入库存并置为「全部入库」。`,
      "二次确认：全部入库",
    );
    if (!confirmed) return;
  }

  receiving.value = true;
  try {
    if (!recForm.idempotency_key) {
      const tok = await authApi.issueIdempotencyToken(`po_recv_${activePo.value.id}`);
      recForm.idempotency_key = tok.idempotency_key;
    }
    const res = await purchaseApi.receive(activePo.value.id, {
      tracking_no: trackingNo,
      remark: recForm.remark.trim(),
      idempotency_key: recForm.idempotency_key,
      items: payloadItems,
    });
    receiveDialog.value = false;
    const noHint = res?.inbound_no ? `，入库单号：${res.inbound_no}` : "";
    ElMessage.success(
      `${receiveMode.value === "all" ? "采购全部入库成功" : "采购入库成功"}${noHint}`,
    );
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    receiving.value = false;
  }
}

async function cancelPo(id: number) {
  if (!(await confirmAction("确认取消该采购单？", "取消采购单"))) return;
  try {
    await purchaseApi.cancel(id);
    ElMessage.success("采购单已取消");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function deletePo(row: PurchaseOrder) {
  if (!(await confirmAction(`确认删除采购单【${row.purchase_no}】？删除后将无法恢复。`, "删除采购单"))) {
    return;
  }
  try {
    await purchaseApi.delete(row.id);
    ElMessage.success("采购单已删除");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

function skuBaseUnit(skuId?: number): string {
  if (!skuId) return "";
  const cat = skuCatalog.value.find((s) => s.sku_id === skuId);
  if (cat?.base_unit) return cat.base_unit;
  const sku = appStore.skus.find((s) => s.sku_id === skuId);
  return sku?.base_unit || "";
}

function formatWeight(weight: string | number | null | undefined): string {
  if (weight === null || weight === undefined || weight === "") return "-";
  const kg = Number(weight);
  if (Number.isNaN(kg)) return String(weight);
  if (kg > 0 && kg < 1) {
    const g = Math.round(kg * 1000 * 10) / 10;
    return `${g}g`;
  }
  const cleanKg = Math.round(kg * 10000) / 10000;
  return `${cleanKg}kg`;
}

onMounted(loadList);

onUnmounted(() => {
  if (kwDebounceTimer) clearTimeout(kwDebounceTimer);
});
</script>

<style scoped>
.purchase-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.po-kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

@media (max-width: 900px) {
  .po-kpi-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.po-kpi-tile {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 13px 16px;
  border-radius: 12px;
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  transition: border-color 140ms var(--xc-ease);
}

.po-kpi-tile.is-clickable {
  cursor: pointer;
}

.po-kpi-tile.is-clickable:hover {
  border-color: var(--xc-primary);
}

.po-kpi-tile.is-danger-tile {
  border-color: rgba(201, 52, 52, 0.35);
}

.po-kpi-label {
  font-size: 12.5px;
  color: var(--xc-text-muted);
}

.po-kpi-value {
  font-size: 20px;
  font-weight: 600;
  color: var(--xc-text);
}

.po-kpi-value.is-primary {
  color: var(--xc-primary);
}

.po-kpi-value.is-warning {
  color: var(--xc-warning);
}

.po-kpi-value.is-danger {
  color: var(--xc-negative);
}

.po-filter-bar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.po-filter-inputs {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  flex: 1;
  min-width: 0;
}

.po-filter-actions {
  flex-shrink: 0;
}

.money-stack {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  line-height: 1.35;
}

.money-sub {
  font-size: 11px;
  color: var(--xc-text-muted);
}

.status-stack {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.progress-sub {
  font-size: 11.5px;
  color: var(--xc-text-muted);
}

.arrive-cell {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
}

.is-overdue-text {
  color: var(--xc-negative);
  font-weight: 600;
}

.text-muted-sm {
  font-size: 12px;
  color: var(--xc-text-muted);
}

.row-actions-inline {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}

.row-actions-inline :deep(.el-button + .el-button) {
  margin-left: 0;
}

.row-more-btn {
  display: inline-flex;
  align-items: center;
}

.dropdown-item-warning {
  color: var(--el-color-warning);
}

.dropdown-item-danger {
  color: var(--el-color-danger);
}

.po-qty-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.po-unit-tag {
  font-size: 12px;
  color: var(--xc-text-muted);
  white-space: nowrap;
}

.sku-select-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  min-height: 32px;
  padding: 4px 10px;
  border-radius: 6px;
  border: 1px solid var(--el-border-color);
  background: var(--el-fill-color-blank);
  color: var(--xc-text);
  text-align: left;
  cursor: pointer;
  transition: border-color 140ms var(--xc-ease);
}

.sku-select-trigger:hover {
  border-color: var(--el-color-primary);
}

.sku-trigger-filled {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.3;
}

.sku-trigger-main {
  font-size: 12.5px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sku-trigger-sub {
  font-size: 11px;
  color: var(--xc-text-muted);
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

.sku-trigger-placeholder {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}

.sku-trigger-action {
  flex-shrink: 0;
  font-size: 12px;
  color: var(--el-color-primary);
  font-weight: 500;
}

.po-empty {
  padding: 28px 16px;
  text-align: center;
}

.po-empty-title {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 600;
  color: var(--xc-text);
}
</style>
