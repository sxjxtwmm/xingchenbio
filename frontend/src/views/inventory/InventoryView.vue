<template>
  <div class="page-card">
    <!-- Hoisted Warehouse Filter applying across all 4 Inventory Tabs -->
    <div class="inv-global-bar">
      <div class="inv-global-left">
        <span style="font-size: 13px; color: var(--xc-text-muted)">仓库范围：</span>
        <el-select v-model="whFilter" placeholder="全部仓库" clearable style="width: 175px" @change="onWarehouseChange">
          <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
        </el-select>
        <el-button @click="reloadActiveTab">刷新当前页</el-button>
        <el-button v-if="whFilter !== undefined" link type="info" @click="whFilter = undefined; onWarehouseChange()">
          全部仓库
        </el-button>
      </div>
      <div>
        <el-button v-perm="'inventory:write'" type="primary" icon="Plus" @click="openInboundDialog">
          手动批次入库
        </el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" @tab-change="onTabChange">
      <!-- Batches (Server Paginated) -->
      <el-tab-pane label="批次库存明细" name="batches">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="batchKeyword"
              placeholder="搜批次号 / 入库单号 / 货物名"
              clearable
              style="width: 230px"
              @keyup.enter="searchBatches"
            />
            <el-checkbox v-model="batchInStockOnly" @change="searchBatches">仅看有库存批次</el-checkbox>
            <el-button @click="searchBatches">查询</el-button>
          </div>
        </div>

        <ConfigurableTable
          table-key="inventory.batch"
          :data="batches"
          v-loading="batchLoading"
          stripe
          size="small"
          empty-text="暂无批次库存"
        >
          <el-table-column prop="id" label="批次ID" width="75" />
          <el-table-column prop="inbound_no" label="入库单号" min-width="165" class-name="mono">
            <template #default="{ row }">{{ row.inbound_no || "-" }}</template>
          </el-table-column>
          <el-table-column label="入库类型" width="125" align="center">
            <template #default="{ row }">
              <el-tag
                v-if="row.inbound_type && INBOUND_TYPE_MAP[row.inbound_type]"
                :type="INBOUND_TYPE_MAP[row.inbound_type].type"
                size="small"
              >
                {{ INBOUND_TYPE_MAP[row.inbound_type].label }}
              </el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column prop="batch_no" label="批次编号" min-width="185" class-name="mono">
            <template #default="{ row }">
              <span>{{ row.batch_no }}</span>
              <el-tag v-if="String(row.batch_no || '').endsWith('-DEFECT')" type="warning" size="small" style="margin-left: 4px">
                次品隔离
              </el-tag>
              <el-tag v-else-if="String(row.batch_no || '').endsWith('-EXPIRED')" type="danger" size="small" style="margin-left: 4px">
                过期隔离
              </el-tag>
              <el-tag v-else-if="isBatchExpired(row)" type="danger" size="small" effect="plain" style="margin-left: 4px">
                已过期
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="仓库" min-width="115" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
          </el-table-column>
          <el-table-column label="原料 / SKU" min-width="185" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="总库存" width="95" align="right" class-name="tabular" />
          <el-table-column prop="available_qty" label="可用库存" width="95" align="right" class-name="tabular" />
          <el-table-column prop="locked_qty" label="锁定库存" width="95" align="right" class-name="tabular" />
          <el-table-column prop="purchase_price" label="采购单价" width="95" align="right" class-name="tabular" />
          <el-table-column prop="production_date" label="生产日期" width="115">
            <template #default="{ row }">{{ row.production_date || "-" }}</template>
          </el-table-column>
          <el-table-column prop="expire_date" label="保质期到期日" width="120">
            <template #default="{ row }">{{ row.expire_date || "-" }}</template>
          </el-table-column>
          <el-table-column v-if="canWriteInventory" label="操作" width="175" fixed="right" align="center">
            <template #default="{ row }">
              <el-button link type="primary" size="small" :disabled="!canUnlockBatch(row)" @click="openLock(row, 'unlock')">
                解锁
              </el-button>
              <el-button link type="warning" size="small" :disabled="Number(row.available_qty || 0) <= 0" @click="openLock(row, 'lock')">
                锁库
              </el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button link type="danger" size="small" :disabled="Number(row.stock_qty || 0) <= 0" @click="openScrap(row)">
                报废
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>

        <div class="page-pagination">
          <el-pagination
            v-model:current-page="batchPage"
            v-model:page-size="batchPageSize"
            :page-sizes="[20, 50, 100]"
            :total="batchTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadBatches"
            @size-change="searchBatches"
          />
        </div>
      </el-tab-pane>

      <!-- SKU Summary -->
      <el-tab-pane label="SKU 库存汇总" name="summary">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-checkbox v-model="summaryExcludeExpired" @change="loadSummary">仅统计未过期可用库存</el-checkbox>
          </div>
        </div>
        <ConfigurableTable
          table-key="inventory.summary"
          :data="summary"
          v-loading="summaryLoading"
          stripe
          size="small"
          empty-text="暂无库存汇总"
        >
          <el-table-column label="原料 / SKU" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="总库存" align="right" class-name="tabular" />
          <el-table-column prop="available_qty" label="可用库存" align="right" class-name="tabular" />
          <el-table-column prop="locked_qty" label="锁定库存" align="right" class-name="tabular" />
        </ConfigurableTable>
      </el-tab-pane>

      <!-- Expiry Alerts -->
      <el-tab-pane label="临期预警" name="alerts">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <span>预警天数阈值：</span>
            <el-input-number v-model="warningDays" :min="1" :max="730" size="small" @change="loadAlerts" />
          </div>
        </div>
        <ConfigurableTable
          table-key="inventory.alert"
          :data="alerts"
          v-loading="alertLoading"
          stripe
          size="small"
          empty-text="暂无临期或过期批次"
        >
          <el-table-column prop="batch_no" label="批次号" min-width="140" class-name="mono" />
          <el-table-column label="仓库" min-width="115" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.warehouseName(row.warehouse_id, row.warehouse_name) }}</template>
          </el-table-column>
          <el-table-column label="原料 / SKU" min-width="190" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="总库存" width="95" align="right" class-name="tabular" />
          <el-table-column prop="available_qty" label="可用数量" width="95" align="right" class-name="tabular" />
          <el-table-column prop="locked_qty" label="锁定数量" width="95" align="right" class-name="tabular" />
          <el-table-column prop="expire_date" label="到期日" width="120" />
          <el-table-column label="状态" width="130" align="center">
            <template #default="{ row }">
              <el-tag :type="row.is_expired ? 'danger' : 'warning'" size="small">
                {{ row.is_expired ? `已过期 ${Math.abs(row.days_remaining ?? 0)} 天` : `剩余 ${row.days_remaining} 天` }}
              </el-tag>
            </template>
          </el-table-column>
        </ConfigurableTable>
      </el-tab-pane>

      <!-- Logs (Server Paginated + Filterable) -->
      <el-tab-pane label="永久库存流水" name="logs">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-select v-model="logTypeFilter" placeholder="全部流水类型" clearable style="width: 135px" @change="searchLogs">
              <el-option v-for="(cfg, key) in INVENTORY_LOG_TYPE_MAP" :key="key" :label="cfg.label" :value="key" />
            </el-select>
            <el-select v-model="logSkuFilter" placeholder="筛选原料 SKU" clearable filterable style="width: 220px" @change="searchLogs">
              <el-option
                v-for="s in appStore.skus"
                :key="s.sku_id"
                :label="`${s.sku_code} · ${s.product_name}`"
                :value="s.sku_id"
              />
            </el-select>
            <el-input-number
              v-model="logBatchIdFilter"
              :min="1"
              :controls="false"
              placeholder="批次ID"
              style="width: 110px"
              @keyup.enter="searchLogs"
            />
            <el-button @click="searchLogs">查询</el-button>
            <el-button
              v-if="logTypeFilter || logSkuFilter || logBatchIdFilter"
              link
              type="info"
              @click="logTypeFilter = ''; logSkuFilter = undefined; logBatchIdFilter = undefined; searchLogs()"
            >
              重置
            </el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="inventory.log"
          :data="logs"
          v-loading="logLoading"
          stripe
          size="small"
          empty-text="暂无库存流水"
        >
          <el-table-column prop="id" label="流水ID" width="80" />
          <el-table-column prop="type" label="类型" width="95" align="center">
            <template #default="{ row }">
              <el-tag :type="INVENTORY_LOG_TYPE_MAP[row.type]?.type || 'info'" size="small">
                {{ INVENTORY_LOG_TYPE_MAP[row.type]?.label || row.type }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="业务来源" width="125">
            <template #default="{ row }">
              <span>{{ INVENTORY_REF_TYPE_MAP[row.ref_type] || row.ref_type || "-" }}</span>
              <span v-if="row.ref_id" class="mono" style="margin-left: 4px; font-size: 11px; color: var(--xc-text-muted)">
                #{{ row.ref_id }}
              </span>
            </template>
          </el-table-column>
          <el-table-column prop="inbound_no" label="入库单号" min-width="165" class-name="mono">
            <template #default="{ row }">{{ row.inbound_no || "-" }}</template>
          </el-table-column>
          <el-table-column label="原料 / SKU" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column prop="batch_id" label="批次ID" width="80" />
          <el-table-column prop="before_qty" label="变动前" width="95" align="right" class-name="tabular" />
          <el-table-column prop="change_qty" label="变动量" width="95" align="right" class-name="tabular" />
          <el-table-column prop="after_qty" label="变动后" width="95" align="right" class-name="tabular" />
          <el-table-column prop="remark" label="备注" min-width="160" show-overflow-tooltip />
          <el-table-column label="时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
        </ConfigurableTable>

        <div class="page-pagination">
          <el-pagination
            v-model:current-page="logPage"
            v-model:page-size="logPageSize"
            :page-sizes="[20, 50, 100]"
            :total="logTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadLogs"
            @size-change="searchLogs"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- Inbound Dialog -->
    <el-dialog
      v-model="inboundDialog"
      title="手动批次入库（支持多 SKU / 多供应商）"
      width="1060px"
      top="5vh"
      @closed="inboundIdem.reset('inventory_manual_inbound_bulk')"
    >
      <el-alert
        v-if="inboundIdem.conflictNotice.value"
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
        :title="inboundIdem.conflictNotice.value"
      />
      <el-form :model="inboundForm" label-width="95px">
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="入库类型" required>
              <el-select v-model="inboundForm.inbound_type" style="width: 100%" @change="refreshInboundPreview">
                <el-option v-for="(cfg, key) in INBOUND_TYPE_MAP" :key="key" :label="cfg.label" :value="key" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="目标仓库" required>
              <el-select v-model="inboundForm.warehouse_id" placeholder="请选择启用中的仓库" style="width: 100%" @change="refreshInboundPreview">
                <el-option
                  v-for="w in appStore.activeWarehouses"
                  :key="w.id"
                  :label="`${w.warehouse_code} · ${w.warehouse_name}`"
                  :value="w.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="预计入库单号">
              <el-tag type="primary" class="mono" style="font-size: 13px">
                {{ inboundNoPreview || "选择仓库后自动预览" }}
              </el-tag>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="默认供应商">
              <el-select v-model="inboundForm.default_supplier_id" placeholder="选填，新增行自动带入" filterable clearable style="width: 100%">
                <el-option
                  v-for="s in appStore.activeSuppliers"
                  :key="s.id"
                  :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                  :value="s.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="16">
            <el-form-item label="整单备注">
              <el-input v-model="inboundForm.remark" maxlength="500" placeholder="选填，同一入库单下每条明细均可独立选择不同供应商与批次号" />
            </el-form-item>
          </el-col>
        </el-row>

        <div class="inbound-items-header">
          <span class="inbound-items-title">
            入库原料明细
            <el-tag size="small" type="info" effect="plain" style="margin-left: 6px">共 {{ inboundForm.items.length }} 条</el-tag>
            <el-tag v-if="inboundSupplierCount > 0" size="small" type="success" effect="plain" style="margin-left: 6px">
              {{ inboundSupplierCount }} 家供应商
            </el-tag>
          </span>
          <el-button type="primary" plain size="small" icon="Plus" @click="openInboundSkuPickerMultiple">
            从原料库选择 / 批量添加 SKU
          </el-button>
        </div>

        <el-table :data="inboundForm.items" size="small" border style="margin-bottom: 10px" max-height="360">
          <template #empty>
            <div class="inbound-items-empty">
              <span>暂未选择入库原料，支持全库检索及批量勾选</span>
              <el-button type="primary" size="small" icon="Plus" @click="openInboundSkuPickerMultiple">选择原料 SKU</el-button>
            </div>
          </template>
          <el-table-column label="已选原料 / SKU *" min-width="210">
            <template #default="{ row, $index }">
              <div v-if="row.sku_id" class="selected-sku-cell">
                <div class="selected-sku-top">
                  <strong class="selected-sku-name">{{ inboundSkuById(row.sku_id)?.product_name || appStore.skuLabel(row.sku_id) }}</strong>
                  <el-tag size="small" effect="plain">{{ inboundSkuById(row.sku_id)?.package_size || "-" }}</el-tag>
                </div>
                <div class="selected-sku-sub">
                  <span class="mono">{{ inboundSkuById(row.sku_id)?.sku_code || `SKU#${row.sku_id}` }}</span>
                  <el-button link type="primary" size="small" @click="openInboundSkuPickerSingle($index)">更换</el-button>
                </div>
              </div>
              <el-button v-else link type="primary" size="small" @click="openInboundSkuPickerSingle($index)">+ 选择原料 SKU</el-button>
            </template>
          </el-table-column>
          <el-table-column label="供应商 *" min-width="170">
            <template #default="{ row }">
              <el-select v-model="row.supplier_id" placeholder="选择供应商" filterable size="small" style="width: 100%">
                <el-option
                  v-for="s in appStore.activeSuppliers"
                  :key="s.id"
                  :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                  :value="s.id"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="原料批次号" width="140">
            <template #default="{ row }">
              <el-input v-model="row.batch_no" maxlength="64" size="small" placeholder="留空自动生成 LOT" />
            </template>
          </el-table-column>
          <el-table-column label="入库数量 *" width="140">
            <template #default="{ row }">
              <div style="display: flex; align-items: center; gap: 4px">
                <el-input-number
                  v-model="row.qty"
                  :min="0.0001"
                  :precision="4"
                  placeholder="数量"
                  size="small"
                  controls-position="right"
                  style="width: 94px"
                />
                <span v-if="inboundSkuById(row.sku_id)?.base_unit" style="font-size: 11px; color: var(--xc-text-muted)">
                  {{ inboundSkuById(row.sku_id)?.base_unit }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="入库单价 (¥)" width="145">
            <template #default="{ row }">
              <div style="display: flex; align-items: center; gap: 4px">
                <el-input-number v-model="row.purchase_price" :min="0" :precision="4" size="small" controls-position="right" style="width: 98px" />
                <span v-if="inboundSkuById(row.sku_id)?.base_unit" style="font-size: 11px; color: var(--xc-text-muted)">
                  /{{ inboundSkuById(row.sku_id)?.base_unit }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="生产 / 有效期" width="150">
            <template #default="{ row }">
              <div style="display: flex; flex-direction: column; gap: 4px">
                <el-date-picker v-model="row.production_date" type="date" size="small" value-format="YYYY-MM-DD" placeholder="生产日期" style="width: 128px" />
                <el-date-picker v-model="row.expire_date" type="date" size="small" value-format="YYYY-MM-DD" placeholder="有效期至" style="width: 128px" />
              </div>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="84" align="center" fixed="right">
            <template #default="{ $index }">
              <el-button link type="primary" size="small" @click="duplicateInboundLine($index)">复制</el-button>
              <el-button link type="danger" size="small" @click="inboundForm.items.splice($index, 1)">删</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button size="small" @click="openInboundSkuPickerMultiple">+ 继续添加原料</el-button>
          <span style="font-size: 13px; color: var(--xc-text-secondary)">
            共 <strong>{{ inboundForm.items.length }}</strong> 条明细 · 涉及
            <strong>{{ inboundSupplierCount }}</strong> 家供应商 · 合计金额
            <strong style="color: var(--xc-primary)">{{ formatMoney(inboundTotalAmount) }}</strong>
          </span>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="inboundDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingInbound" :disabled="inboundForm.items.length === 0" @click="submitInbound">
          确认入库（{{ inboundForm.items.length }} 条）
        </el-button>
      </template>
    </el-dialog>

    <!-- Scrap Dialog -->
    <el-dialog v-model="scrapDialog" title="批次报废出库" width="440px">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        :title="
          scrapForm.from_locked
            ? '报废会同时扣减总库存；本次将优先从锁定（隔离）库存扣减，不足部分再从可用库存扣减，操作不可撤销。'
            : '报废会同时扣减总库存；本次将优先从可用库存扣减，不足部分从锁定（隔离）库存扣减，操作不可撤销。'
        "
        style="margin-bottom: 12px"
      />
      <el-form :model="scrapForm" label-width="90px">
        <el-form-item label="批次号"><el-input :model-value="scrapTarget?.batch_no || ''" disabled /></el-form-item>
        <el-form-item label="可报废量">
          <span class="mono">{{ scrapTarget ? `${scrapTarget.available_qty} 可用 / ${scrapTarget.locked_qty} 锁定` : "-" }}</span>
        </el-form-item>
        <el-form-item label="报废数量" required>
          <el-input-number
            v-model="scrapForm.qty"
            :min="0.0001"
            :max="Math.max(Number(scrapTarget?.stock_qty || 0), 0.0001)"
            :precision="4"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item v-if="Number(scrapTarget?.locked_qty || 0) > 0" label="扣减顺序">
          <el-checkbox v-model="scrapForm.from_locked">优先从锁定 / 隔离库存报废</el-checkbox>
        </el-form-item>
        <el-form-item label="报废原因">
          <el-input v-model="scrapForm.reason" maxlength="200" placeholder="如：过期报废 / 变质 / 质检不合格" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="scrapDialog = false">取消</el-button>
        <el-button type="danger" :loading="scrapping" @click="submitScrap">确认报废</el-button>
      </template>
    </el-dialog>

    <!-- Lock / Unlock Dialog -->
    <el-dialog v-model="lockDialog" :title="lockMode === 'lock' ? '批次锁定库存' : '批次解锁库存'" width="420px">
      <el-form label-width="85px">
        <el-form-item label="批次号"><el-input :model-value="lockTarget?.batch_no || ''" disabled /></el-form-item>
        <el-form-item label="可操作量">
          <span class="mono">
            {{ lockMode === "lock" ? `当前可用 ${lockTarget?.available_qty ?? 0}` : `当前锁定 ${lockTarget?.locked_qty ?? 0}` }}
          </span>
        </el-form-item>
        <el-form-item label="操作数量" required>
          <el-input-number v-model="lockQty" :min="0.0001" :max="lockMaxQty" :precision="4" style="width: 100%" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="lockRemark" maxlength="255" placeholder="选填，如：预留订单/复检解锁" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="lockDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingLock" @click="submitLock">确认</el-button>
      </template>
    </el-dialog>

    <SkuPickerDialog
      v-model="inboundSkuPickerVisible"
      :catalog="skuOptions"
      :mode="inboundSkuPickerMode"
      :existing-sku-ids="inboundExistingSkuIds"
      :current-sku-id="inboundSkuPickerCurrentId"
      @confirm="onInboundSkuPickerConfirm"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { inventoryApi } from "@/api/inventory";
import { productApi } from "@/api/product";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { InboundType, InventoryBatch, InventoryLog, SkuCostItem, StockSummaryRow } from "@/types/api";
import {
  formatDateTime,
  formatMoney,
  INBOUND_TYPE_MAP,
  INVENTORY_LOG_TYPE_MAP,
  INVENTORY_REF_TYPE_MAP,
} from "@/utils/format";

interface InboundLineDraft {
  sku_id: number | undefined;
  supplier_id: number | undefined;
  batch_no: string;
  qty: number | undefined;
  purchase_price: number;
  production_date: string | undefined;
  expire_date: string | undefined;
}

const appStore = useAppStore();
const authStore = useAuthStore();
const canWriteInventory = computed(() => authStore.hasPerm("inventory:write"));

const batchLoader = useLatestAsync();
const summaryLoader = useLatestAsync();
const alertLoader = useLatestAsync();
const logLoader = useLatestAsync();
const inboundIdem = useIdempotencyToken("inventory_manual_inbound_bulk");

const activeTab = ref<"batches" | "summary" | "alerts" | "logs">("batches");
const dirtyTabs = reactive({ batches: true, summary: true, alerts: true, logs: true });
const whFilter = ref<number | undefined>(undefined);
const warningDays = ref(90);

// Batches pagination & filters
const batchLoading = ref(false);
const batchKeyword = ref("");
const batchInStockOnly = ref(true);
const batchPage = ref(1);
const batchPageSize = ref(20);
const batchTotal = ref(0);
const batches = ref<InventoryBatch[]>([]);

// Summary
const summaryLoading = ref(false);
const summaryExcludeExpired = ref(false);
const summary = ref<StockSummaryRow[]>([]);

// Alerts
const alertLoading = ref(false);
const alerts = ref<InventoryBatch[]>([]);

// Logs pagination & filters
const logLoading = ref(false);
const logTypeFilter = ref("");
const logSkuFilter = ref<number | undefined>(undefined);
const logBatchIdFilter = ref<number | undefined>(undefined);
const logPage = ref(1);
const logPageSize = ref(20);
const logTotal = ref(0);
const logs = ref<InventoryLog[]>([]);

const skuOptions = ref<SkuCostItem[]>([]);
const extraSkuMap = ref<Map<number, SkuCostItem>>(new Map());

const inboundDialog = ref(false);
const submittingInbound = ref(false);
const inboundNoPreview = ref("");
const inboundForm = reactive({
  inbound_type: "CG" as InboundType,
  warehouse_id: undefined as number | undefined,
  default_supplier_id: undefined as number | undefined,
  remark: "",
  items: [] as InboundLineDraft[],
});

const inboundSkuMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  skuOptions.value.forEach((s) => m.set(s.sku_id, s));
  extraSkuMap.value.forEach((s, id) => m.set(id, s));
  return m;
});

function inboundSkuById(skuId?: number): SkuCostItem | undefined {
  return skuId ? inboundSkuMap.value.get(skuId) : undefined;
}

const inboundSkuPickerVisible = ref(false);
const inboundSkuPickerMode = ref<"multiple" | "single">("multiple");
const inboundSkuPickerRowIndex = ref<number | null>(null);
const inboundSkuPickerCurrentId = computed(() =>
  inboundSkuPickerMode.value === "single" && inboundSkuPickerRowIndex.value !== null
    ? inboundForm.items[inboundSkuPickerRowIndex.value]?.sku_id
    : undefined,
);
const inboundExistingSkuIds = computed(() =>
  inboundForm.items.map((it) => it.sku_id).filter((id): id is number => Boolean(id)),
);
const inboundSupplierCount = computed(
  () => new Set(inboundForm.items.map((it) => it.supplier_id).filter(Boolean)).size,
);
const inboundTotalAmount = computed(() =>
  inboundForm.items.reduce(
    (sum, it) => sum + Number(it.qty || 0) * Number(it.purchase_price || 0),
    0,
  ),
);

function makeInboundLine(sku?: SkuCostItem): InboundLineDraft {
  const refCost = sku ? Number(sku.cost_price || 0) : 0;
  return {
    sku_id: sku?.sku_id,
    supplier_id: inboundForm.default_supplier_id ?? appStore.activeSuppliers[0]?.id,
    batch_no: "",
    qty: undefined,
    purchase_price: refCost > 0 ? refCost : 0,
    production_date: undefined,
    expire_date: undefined,
  };
}

function openInboundSkuPickerMultiple() {
  inboundSkuPickerMode.value = "multiple";
  inboundSkuPickerRowIndex.value = null;
  inboundSkuPickerVisible.value = true;
}

function openInboundSkuPickerSingle(rowIndex: number) {
  inboundSkuPickerMode.value = "single";
  inboundSkuPickerRowIndex.value = rowIndex;
  inboundSkuPickerVisible.value = true;
}

function onInboundSkuPickerConfirm(picked: SkuCostItem[]) {
  if (!picked.length) return;
  picked.forEach((s) => extraSkuMap.value.set(s.sku_id, s));
  if (inboundSkuPickerMode.value === "single" && inboundSkuPickerRowIndex.value !== null) {
    const row = inboundForm.items[inboundSkuPickerRowIndex.value];
    if (row) {
      row.sku_id = picked[0].sku_id;
      const refCost = Number(picked[0].cost_price || 0);
      if (refCost > 0 && row.purchase_price === 0) row.purchase_price = refCost;
    }
    return;
  }
  inboundForm.items = inboundForm.items.filter((it) => Boolean(it.sku_id));
  for (const sku of picked) {
    inboundForm.items.push(makeInboundLine(sku));
  }
  ElMessage.success(`已加入 ${picked.length} 条入库原料，请核对数量与有效期`);
}

function duplicateInboundLine(index: number) {
  const src = inboundForm.items[index];
  if (!src) return;
  inboundForm.items.splice(index + 1, 0, { ...src, batch_no: "" });
}

async function refreshInboundPreview() {
  if (inboundForm.warehouse_id === undefined) {
    inboundNoPreview.value = "";
    return;
  }
  try {
    const res = await inventoryApi.previewInboundNo({
      inbound_type: inboundForm.inbound_type,
      warehouse_id: inboundForm.warehouse_id,
    });
    inboundNoPreview.value = res.inbound_no;
  } catch {
    inboundNoPreview.value = "";
  }
}

function isBatchExpired(row: InventoryBatch): boolean {
  if (typeof row.is_expired === "boolean") return row.is_expired;
  if (!row.expire_date) return false;
  const today = todayStr();
  return row.expire_date < today;
}

function isBatchQuarantined(row: InventoryBatch): boolean {
  if (typeof row.is_quarantined === "boolean") return row.is_quarantined;
  const bn = String(row.batch_no || "");
  return bn.endsWith("-DEFECT") || bn.endsWith("-EXPIRED");
}

function canUnlockBatch(row: InventoryBatch): boolean {
  if (Number(row.locked_qty || 0) <= 0) return false;
  if (isBatchQuarantined(row) || isBatchExpired(row)) return false;
  return true;
}

function todayStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function markAllTabsDirty() {
  dirtyTabs.batches = true;
  dirtyTabs.summary = true;
  dirtyTabs.alerts = true;
  dirtyTabs.logs = true;
}

async function loadBatches() {
  batchLoading.value = true;
  const { seq, signal } = batchLoader.next();
  try {
    const res = await inventoryApi.listBatchesPage(
      {
        warehouse_id: whFilter.value,
        in_stock_only: batchInStockOnly.value ? 1 : 0,
        keyword: batchKeyword.value.trim() || undefined,
        page: batchPage.value,
        page_size: batchPageSize.value,
      },
      { signal },
    );
    if (!batchLoader.isLatest(seq)) return;
    batches.value = res.items;
    batchTotal.value = res.pagination.total;
    dirtyTabs.batches = false;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (batchLoader.isLatest(seq)) batchLoading.value = false;
  }
}

function searchBatches() {
  batchPage.value = 1;
  loadBatches();
}

async function loadSummary() {
  summaryLoading.value = true;
  const { seq, signal } = summaryLoader.next();
  try {
    const res = await inventoryApi.stockSummary(
      whFilter.value,
      { exclude_expired: summaryExcludeExpired.value },
      { signal },
    );
    if (!summaryLoader.isLatest(seq)) return;
    summary.value = res;
    dirtyTabs.summary = false;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (summaryLoader.isLatest(seq)) summaryLoading.value = false;
  }
}

async function loadAlerts() {
  alertLoading.value = true;
  const { seq, signal } = alertLoader.next();
  try {
    const res = await inventoryApi.expiryAlerts(
      { warning_days: warningDays.value, warehouse_id: whFilter.value },
      { signal },
    );
    if (!alertLoader.isLatest(seq)) return;
    alerts.value = res;
    dirtyTabs.alerts = false;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (alertLoader.isLatest(seq)) alertLoading.value = false;
  }
}

async function loadLogs() {
  logLoading.value = true;
  const { seq, signal } = logLoader.next();
  try {
    const res = await inventoryApi.listLogsPage(
      {
        warehouse_id: whFilter.value,
        type: logTypeFilter.value || undefined,
        sku_id: logSkuFilter.value,
        batch_id: logBatchIdFilter.value,
        page: logPage.value,
        page_size: logPageSize.value,
      },
      { signal },
    );
    if (!logLoader.isLatest(seq)) return;
    logs.value = res.items;
    logTotal.value = res.pagination.total;
    dirtyTabs.logs = false;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (logLoader.isLatest(seq)) logLoading.value = false;
  }
}

function searchLogs() {
  logPage.value = 1;
  loadLogs();
}

function reloadActiveTab() {
  if (activeTab.value === "batches") loadBatches();
  else if (activeTab.value === "summary") loadSummary();
  else if (activeTab.value === "alerts") loadAlerts();
  else if (activeTab.value === "logs") loadLogs();
}

function onTabChange(name: string | number) {
  const key = String(name) as keyof typeof dirtyTabs;
  if (dirtyTabs[key]) {
    reloadActiveTab();
  }
}

function onWarehouseChange() {
  batchPage.value = 1;
  logPage.value = 1;
  markAllTabsDirty();
  reloadActiveTab();
}

async function openInboundDialog() {
  inboundIdem.reset("inventory_manual_inbound_bulk");
  inboundIdem.prefetch();
  try {
    skuOptions.value = await productApi.listSkuCostCatalog({ limit: 500 });
  } catch {
    skuOptions.value = appStore.skus;
  }
  inboundForm.inbound_type = "CG";
  inboundForm.warehouse_id = appStore.activeWarehouses[0]?.id;
  inboundForm.default_supplier_id = appStore.activeSuppliers[0]?.id;
  inboundForm.remark = "";
  inboundForm.items = [];
  inboundDialog.value = true;
  refreshInboundPreview();
}

async function submitInbound() {
  if (inboundForm.warehouse_id === undefined) {
    ElMessage.warning("请选择目标仓库");
    return;
  }
  if (!inboundForm.items.length) {
    ElMessage.warning("请至少添加一条入库原料明细");
    return;
  }
  const today = todayStr();
  const itemsPayload = [];
  for (let i = 0; i < inboundForm.items.length; i += 1) {
    const line = inboundForm.items[i];
    if (!line.sku_id) {
      ElMessage.warning(`第 ${i + 1} 行请选择原料 SKU`);
      return;
    }
    if (!line.supplier_id) {
      ElMessage.warning(`第 ${i + 1} 行请选择供应商`);
      return;
    }
    if (!line.qty || line.qty <= 0) {
      ElMessage.warning(`第 ${i + 1} 行请填写大于 0 的入库数量`);
      return;
    }
    if (line.production_date && line.expire_date && line.production_date > line.expire_date) {
      ElMessage.warning(`第 ${i + 1} 行生产日期不能晚于有效期`);
      return;
    }
    if (line.expire_date && line.expire_date < today) {
      ElMessage.warning(`第 ${i + 1} 行有效期已过期，不可入库为可售库存`);
      return;
    }
    itemsPayload.push({
      sku_id: line.sku_id,
      supplier_id: line.supplier_id,
      batch_no: line.batch_no.trim(),
      qty: line.qty,
      purchase_price: line.purchase_price || 0,
      ...(line.production_date ? { production_date: line.production_date } : {}),
      ...(line.expire_date ? { expire_date: line.expire_date } : {}),
    });
  }
  submittingInbound.value = true;
  try {
    const key = await inboundIdem.ensure("inventory_manual_inbound_bulk").catch(() => "");
    const res = await inventoryApi.inboundBatch({
      inbound_type: inboundForm.inbound_type,
      warehouse_id: inboundForm.warehouse_id,
      remark: inboundForm.remark.trim(),
      idempotency_key: key || undefined,
      items: itemsPayload,
    });
    inboundIdem.reset("inventory_manual_inbound_bulk");
    inboundDialog.value = false;
    ElMessage.success(`入库成功，共入库 ${res.count} 个批次，入库单号：${res.inbound_no}`);
    markAllTabsDirty();
    reloadActiveTab();
  } catch (err) {
    inboundIdem.handleSubmitError(err);
  } finally {
    submittingInbound.value = false;
  }
}

const lockDialog = ref(false);
const submittingLock = ref(false);
const lockMode = ref<"lock" | "unlock">("lock");
const lockTarget = ref<InventoryBatch | null>(null);
const lockQty = ref<number | undefined>(1);
const lockRemark = ref("");
const lockMaxQty = computed(() => {
  if (!lockTarget.value) return 999999;
  const raw =
    lockMode.value === "lock"
      ? Number(lockTarget.value.available_qty || 0)
      : Number(lockTarget.value.locked_qty || 0);
  return Math.max(raw, 0.0001);
});

function openLock(row: InventoryBatch, mode: "lock" | "unlock") {
  lockTarget.value = row;
  lockMode.value = mode;
  lockQty.value = Math.max(
    mode === "lock" ? Number(row.available_qty || 0) : Number(row.locked_qty || 0),
    0.0001,
  );
  lockRemark.value = "";
  lockDialog.value = true;
}

async function submitLock() {
  if (!lockTarget.value) return;
  if (!lockQty.value || lockQty.value <= 0) {
    ElMessage.warning("操作数量必须大于 0");
    return;
  }
  submittingLock.value = true;
  try {
    const payload = {
      batch_id: lockTarget.value.id,
      qty: lockQty.value,
      remark: lockRemark.value.trim(),
    };
    if (lockMode.value === "lock") {
      await inventoryApi.lockBatch(payload);
      ElMessage.success("库存已锁定");
    } else {
      await inventoryApi.unlockBatch(payload);
      ElMessage.success("库存已解锁");
    }
    lockDialog.value = false;
    markAllTabsDirty();
    reloadActiveTab();
  } catch {
    // Handled by interceptor
  } finally {
    submittingLock.value = false;
  }
}

const scrapDialog = ref(false);
const scrapping = ref(false);
const scrapTarget = ref<InventoryBatch | null>(null);
const scrapForm = reactive({ qty: 1, reason: "", from_locked: false });

function openScrap(row: InventoryBatch) {
  scrapTarget.value = row;
  scrapForm.qty = Math.max(Number(row.stock_qty || 0), 0.0001);
  scrapForm.reason = "";
  scrapForm.from_locked =
    Number(row.locked_qty || 0) > 0 &&
    (Number(row.available_qty || 0) <= 0 || isBatchQuarantined(row));
  scrapDialog.value = true;
}

async function submitScrap() {
  if (!scrapTarget.value || !(scrapForm.qty > 0)) {
    ElMessage.warning("请填写报废数量");
    return;
  }
  scrapping.value = true;
  try {
    await inventoryApi.scrap({
      batch_id: scrapTarget.value.id,
      qty: scrapForm.qty,
      reason: scrapForm.reason.trim(),
      from_locked: scrapForm.from_locked,
    });
    scrapDialog.value = false;
    ElMessage.success("报废已登记");
    markAllTabsDirty();
    reloadActiveTab();
  } catch {
    // Handled by interceptor
  } finally {
    scrapping.value = false;
  }
}

onMounted(loadBatches);
</script>

<style scoped>
.inv-global-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding-bottom: 12px;
  margin-bottom: 8px;
  border-bottom: 1px solid var(--xc-border);
}
.inv-global-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.inbound-items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
}
.inbound-items-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}
.inbound-items-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 20px 12px;
  font-size: 12.5px;
  color: var(--xc-text-muted);
}
.selected-sku-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
  line-height: 1.35;
}
.selected-sku-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.selected-sku-name {
  font-size: 13px;
  color: var(--xc-text);
}
.selected-sku-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--xc-text-muted);
}
</style>
