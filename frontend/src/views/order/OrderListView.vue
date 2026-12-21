<template>
  <div class="page-card">
    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input v-model="keyword" placeholder="订单号 / 平台单号 / 收货人" clearable style="width: 200px" @keyup.enter="handleSearch" />
        <el-select v-model="entityFilter" placeholder="全部公司主体" clearable filterable style="width: 170px" @change="handleSearch">
          <el-option
            v-for="ent in appStore.entities"
            :key="ent.id"
            :label="`${ent.entity_name}（${ent.taxpayer_type === 'GENERAL' ? '一般' : '小规模'}）`"
            :value="ent.id"
          />
        </el-select>
        <el-select v-model="taxpayerFilter" placeholder="纳税人资质" clearable style="width: 120px" @change="handleSearch">
          <el-option label="一般纳税人" value="GENERAL" />
          <el-option label="小规模" value="SMALL_SCALE" />
        </el-select>
        <el-select v-model="shopFilter" placeholder="全部店铺" clearable filterable style="width: 150px" @change="handleSearch">
          <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
        </el-select>
        <el-select v-model="channelFilter" placeholder="线上/线下" clearable style="width: 110px" @change="handleSearch">
          <el-option label="线上订单" value="ONLINE" />
          <el-option label="线下订单" value="OFFLINE" />
        </el-select>
        <el-select v-model="statusFilter" placeholder="订单状态" clearable style="width: 115px" @change="handleSearch">
          <el-option v-for="(cfg, key) in ORDER_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
        </el-select>
        <el-checkbox v-model="includeBrush" @change="handleSearch">包含刷单</el-checkbox>
        <el-button @click="handleSearch">查询</el-button>
        <el-button v-if="hasActiveOrderFilters" link type="info" @click="resetOrderFilters">重置</el-button>
      </div>
      <div class="page-toolbar-actions">
        <el-button v-perm="'order:write'" type="primary" icon="Plus" @click="openCreateDialog">新建销售订单</el-button>
      </div>
    </div>

    <el-table :data="orders" v-loading="loading" stripe size="small">
      <el-table-column prop="order_no" label="订单号" min-width="175" class-name="mono">
        <template #default="{ row }">
          <el-tag
            :type="row.order_channel === 'ONLINE' ? 'primary' : 'info'"
            size="small"
            style="margin-right: 6px"
          >
            {{ row.order_channel === "ONLINE" ? "线上" : "线下" }}
          </el-tag>
          <span>{{ row.order_no }}</span>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="75">
        <template #default="{ row }">
          <el-tag :type="row.order_type === 'BRUSH' ? 'danger' : 'info'" size="small">
            {{ row.order_type === "BRUSH" ? "刷单" : "正常" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="店铺" min-width="170" show-overflow-tooltip>
        <template #default="{ row }">
          {{ appStore.shopName(row.shop_id, row.shop_name) }}
        </template>
      </el-table-column>
      <el-table-column label="客户" min-width="130" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
      </el-table-column>
      <el-table-column label="销售" width="100" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.employeeName(row.employee_id, row.employee_name) }}</template>
      </el-table-column>
      <el-table-column label="实付金额" width="110" align="right">
        <template #default="{ row }">{{ formatMoney(row.pay_amount) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="160">
        <template #default="{ row }">
          <div style="display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap">
            <el-tag :type="ORDER_STATUS_MAP[row.order_status]?.type || 'info'" size="small">
              {{ ORDER_STATUS_MAP[row.order_status]?.label || row.order_status }}
              <template v-if="row.order_status === 'PARTIAL_DELIVERED'">
                ({{ row.delivery_count || 1 }}批)
              </template>
            </el-tag>
            <el-tag
              v-if="row.order_status !== 'FINISHED' && row.order_status !== 'CANCELLED' && row.sign_progress === 'ALL_SIGNED'"
              type="success"
              effect="plain"
              size="small"
            >
              已签收
            </el-tag>
            <el-tag
              v-else-if="row.order_status !== 'FINISHED' && row.order_status !== 'CANCELLED' && row.sign_progress === 'PARTIAL_SIGNED'"
              type="success"
              effect="plain"
              size="small"
            >
              已签{{ row.signed_delivery_count }}/{{ row.delivery_count }}
            </el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="下单时间" width="160">
        <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="265" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="['PAID', 'PARTIAL_DELIVERED'].includes(row.order_status) && row.ship_progress !== 'FULL'"
            v-perm="'fulfillment:ship'"
            link
            type="primary"
            size="small"
            @click="openShip(row)"
          >
            {{ row.ship_progress === "PARTIAL" ? "继续发货" : "发货" }}
          </el-button>
          <el-button link type="info" size="small" @click="openDetail(row.id)">详情</el-button>
          <el-button
            v-if="row.order_status !== 'CANCELLED'"
            v-perm="'order:write'"
            link
            type="info"
            size="small"
            @click="openEditOrder(row)"
          >
            编辑
          </el-button>
          <el-button v-if="['DELIVERED', 'PARTIAL_DELIVERED'].includes(row.order_status)" v-perm="'order:write'" link type="info" size="small" @click="finishOrder(row.id)">
            完结
          </el-button>
          <template v-if="row.order_status === 'PAID' && row.ship_progress === 'UNSHIPPED'">
            <span class="action-sep" aria-hidden="true" />
            <el-button
              v-perm="'order:write'"
              link
              type="danger"
              size="small"
              @click="cancelOrder(row.id)"
            >
              取消
            </el-button>
          </template>
        </template>
      </el-table-column>
    </el-table>

    <div class="page-pagination">
      <el-pagination
        :current-page="page"
        @update:current-page="page = $event"
        :page-size="pageSize"
        :page-sizes="[10, 20, 50, 100]"
        :total="total"
        layout="total, sizes, prev, pager, next"
        @current-change="loadList"
        @size-change="handleSizeChange"
      />
    </div>

    <!-- Create Order (Transparent Cost + Sales Self-Markup, Snapshot Only) -->
    <el-dialog
      v-model="createDialog"
      title="新建销售订单"
      width="880px"
      @closed="orderFormRef?.clearValidate()"
    >
      <el-form ref="orderFormRef" :model="orderForm" :rules="orderRules" label-width="95px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="订单渠道" required>
              <el-radio-group v-model="orderForm.order_channel" @change="onOrderChannelChange">
                <el-radio value="ONLINE">线上订单</el-radio>
                <el-radio value="OFFLINE">线下订单</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="订单类型">
              <el-radio-group v-model="orderForm.order_type">
                <el-radio value="NORMAL">正常订单</el-radio>
                <el-radio value="BRUSH">刷单</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="来源店铺" prop="shop_id">
              <el-select
                v-model="orderForm.shop_id"
                placeholder="请选择店铺"
                style="width: 100%"
                @change="onOrderShopChange"
              >
                <el-option v-for="s in appStore.shops" :key="s.id" :label="`${s.shop_name} (${s.platform})`" :value="s.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="客户" prop="customer_id">
              <CustomerPicker
                v-model="orderForm.customer_id"
                placeholder="点击分页搜索选择客户（必填）"
                :clearable="false"
                @change="onOrderCustomerChange"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item
              v-if="orderForm.order_channel === 'ONLINE'"
              label="线上订单号"
              prop="platform_order_no"
            >
              <el-input
                v-model="orderForm.platform_order_no"
                placeholder="必填，直接作为系统订单号"
              />
            </el-form-item>
            <el-form-item v-else label="订单号">
              <el-input model-value="提交后系统自动生成" disabled />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="收货人">
              <el-input v-model="orderForm.consignee" placeholder="选填，选择客户后可自动带出" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="收货电话">
              <el-input v-model="orderForm.consignee_phone" placeholder="选填" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="订单备注">
              <el-input v-model="orderForm.remark" placeholder="如：发顺丰、附质检单等" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="收货地址">
          <AddressInput v-model="orderForm.consignee_address" layout="inline" />
        </el-form-item>

        <el-form-item label="收款方式">
          <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap">
            <el-radio-group v-model="orderForm.paid" @change="onOrderPaidChange">
              <el-radio-button :value="true">现结已收款</el-radio-button>
              <el-radio-button :value="false">
                {{ selectedCustomerCredit?.settlement_type === "MONTHLY" ? "月结挂账" : "临时挂账" }}
              </el-radio-button>
            </el-radio-group>
            <el-tag
              v-if="selectedCustomerCredit?.settlement_type === 'MONTHLY'"
              :type="selectedCustomerCredit.has_overdue || isProjectedOverLimit ? 'danger' : 'warning'"
              size="small"
            >
              月结（次月{{ selectedCustomerCredit.monthly_due_day === 31 ? "底" : `${selectedCustomerCredit.monthly_due_day}日` }}结清）
              · 当前欠款 {{ formatMoney(selectedCustomerCredit.unpaid_amount) }}
              <template v-if="Number(selectedCustomerCredit.credit_limit) > 0">
                / 额度 {{ formatMoney(selectedCustomerCredit.credit_limit) }}
              </template>
              <template v-if="selectedCustomerCredit.has_overdue">
                · 已逾期 {{ formatMoney(selectedCustomerCredit.overdue_amount) }}
              </template>
            </el-tag>
          </div>
        </el-form-item>

        <el-alert
          v-if="!orderForm.paid && selectedCustomerCredit?.settlement_type === 'MONTHLY' && (selectedCustomerCredit.has_overdue || isProjectedOverLimit)"
          type="error"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          :title="
            selectedCustomerCredit.has_overdue
              ? `该客户存在 ${selectedCustomerCredit.overdue_count} 笔逾期未结款项（共 ${formatMoney(selectedCustomerCredit.overdue_amount)}），普通业务员将被拦截下单，仅管理员或财务可放行`
              : `加上本单后客户欠款将超出授信额度 ${formatMoney(selectedCustomerCredit.credit_limit)}，普通业务员将被拦截下单，仅管理员或财务可放行或调额`
          "
        />

        <div class="order-items-header">
          <span class="order-items-title">
            订单商品明细
            <el-tag size="small" type="info" effect="plain" style="margin-left: 6px">
              已选 {{ orderForm.items.filter((i) => i.sku_id).length }} 个 SKU
            </el-tag>
          </span>
          <el-button type="primary" plain size="small" icon="Plus" @click="openSkuPickerMultiple">
            从原料库选择 / 批量添加
          </el-button>
        </div>

        <el-table :data="orderForm.items" size="small" border style="margin-bottom: 10px">
          <template #empty>
            <div class="order-items-empty">
              <span>暂未选择原料，支持按品名分组、CAS / 编码搜索及批量勾选</span>
              <el-button type="primary" size="small" icon="Plus" @click="openSkuPickerMultiple">
                选择原料 SKU
              </el-button>
            </div>
          </template>
          <el-table-column label="已选原料 / SKU" min-width="270">
            <template #default="{ row, $index }">
              <div v-if="row.sku_id" class="selected-sku-cell">
                <div class="selected-sku-top">
                  <strong class="selected-sku-name">{{ skuById(row.sku_id)?.product_name || `SKU #${row.sku_id}` }}</strong>
                  <el-tag size="small" effect="plain">{{ skuById(row.sku_id)?.package_size || "-" }}</el-tag>
                  <el-tag
                    v-if="Number(skuById(row.sku_id)?.available_qty || 0) > 0"
                    size="small"
                    type="success"
                    effect="light"
                  >
                    现货 {{ formatQty(skuById(row.sku_id)?.available_qty) }}
                  </el-tag>
                  <el-tag v-else size="small" type="warning" effect="plain">暂无库存</el-tag>
                </div>
                <div class="selected-sku-sub">
                  <span class="mono">{{ skuById(row.sku_id)?.sku_code || "-" }}</span>
                  <span v-if="skuById(row.sku_id)?.purity">· {{ skuById(row.sku_id)?.purity }}</span>
                  <el-button link type="primary" size="small" @click="openSkuPickerSingle($index)">
                    更换
                  </el-button>
                </div>
              </div>
              <el-button v-else link type="primary" size="small" @click="openSkuPickerSingle($index)">
                + 点击选择原料 SKU
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="实时底价" width="135" align="right">
            <template #default="{ row }">
              <span style="color: var(--xc-positive); font-weight: 600">
                ¥{{ scaledCostPreview(row).toFixed(4) }}
              </span>
              <span v-if="row.unit || row.base_unit" style="font-size: 11px; color: var(--xc-text-muted)">
                /{{ row.unit || row.base_unit }}
              </span>
              <div style="font-size: 11px; color: var(--xc-text-muted)">
                <template v-if="row.base_unit && row.unit && !isSameUnit(row.unit, row.base_unit)">
                  基准 ¥{{ Number(row.cost_preview || 0).toFixed(2) }}/{{ row.base_unit }}
                </template>
                <template v-else>
                  {{ COST_SOURCE_LABEL[row.cost_source] || row.cost_source || "暂无底价" }}
                </template>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="数量 / 单位（支持自由填写）" width="235">
            <template #default="{ row }">
              <SpecQtyInput
                v-model:quantity="row.quantity"
                v-model:unit="row.unit"
                :step="1"
                @update:unit="onLineUnitChange(row)"
              />
            </template>
          </el-table-column>
          <el-table-column label="加价 (+¥)" width="120">
            <template #default="{ row }">
              <el-input-number
                v-model="row.markup_amount"
                :step="10"
                :precision="4"
                size="small"
                controls-position="right"
                style="width: 100px"
                @change="onMarkupChange(row)"
              />
            </template>
          </el-table-column>
          <el-table-column label="成交单价 (¥)" width="130">
            <template #default="{ row }">
              <el-input-number
                v-model="row.unit_price"
                :min="0"
                :precision="4"
                size="small"
                controls-position="right"
                style="width: 110px"
                @change="onUnitPriceChange(row)"
              />
            </template>
          </el-table-column>
          <el-table-column label="行预估毛利" width="115" align="right">
            <template #default="{ row }">
              <span :style="{ color: lineProfit(row) < 0 ? 'var(--xc-negative)' : 'var(--xc-positive)', fontWeight: 600 }">
                {{ formatMoney(lineProfit(row)) }}
              </span>
              <div v-if="row.unit_price < scaledCostPreview(row) - 1e-6" style="font-size: 11px; color: var(--xc-negative)">
                低于成本价（仅管理员/财务可放行）
              </div>
            </template>
          </el-table-column>
          <el-table-column width="54" align="center">
            <template #default="{ $index }">
              <el-button link type="danger" @click="orderForm.items.splice($index, 1)">删</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button size="small" @click="openSkuPickerMultiple">+ 继续添加原料</el-button>
          <div style="font-size: 13px">
            成交总额：<strong>{{ formatMoney(orderTotalAmount) }}</strong>
            <span style="margin-left: 16px">
              快照预估毛利：
              <strong :style="{ color: orderTotalProfit < 0 ? 'var(--xc-negative)' : 'var(--xc-positive)' }">
                {{ formatMoney(orderTotalProfit) }}
              </strong>
            </span>
          </div>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitOrder">确认下单</el-button>
      </template>
    </el-dialog>

    <!-- Ship Order Dialog (整单发货 / 分批发货 / 混合拆包发货) -->
    <el-dialog
      v-model="shipDialog"
      :title="`订单发货 - ${shipOrderMeta?.order_no || ''}（整单 / 分批 / 多仓与代发混合拆包）`"
      width="980px"
      @closed="shipFormRef?.clearValidate()"
    >
      <el-alert
        v-if="shipOrderMeta && (shipOrderMeta.deliveries?.length || 0) > 0"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
      >
        <template #title>
          本订单已发 {{ shipOrderMeta.deliveries?.length }} 批，可继续同仓分批、换仓分批或供应商代发分批发货：
        </template>
        <div style="font-size: 12px; margin-top: 4px; line-height: 1.7">
          <div v-for="dn in shipOrderMeta.deliveries" :key="dn.id">
            <strong>第{{ dn.batch_seq || "-" }}批</strong>
            （{{ dn.delivery_type === "DROP_SHIP" ? `代发 · ${appStore.supplierName(dn.supplier_id, dn.supplier_name)}` : `自仓 · ${appStore.warehouseName(dn.warehouse_id, dn.warehouse_name)}` }}
            / {{ dn.logistics_company || "-" }} {{ dn.tracking_no || "" }}）：{{ dn.items_summary || "-" }}
          </div>
        </div>
      </el-alert>

      <el-form ref="shipFormRef" :model="shipForm" :rules="shipRules" label-width="95px">
        <el-form-item label="发货模式">
          <el-radio-group v-model="shipForm.ship_mode" @change="onShipModeChange">
            <el-radio value="FULL">
              {{ (shipOrderMeta?.deliveries?.length || 0) > 0 ? "剩余全部发货" : "整单发货" }}
            </el-radio>
            <el-radio value="PARTIAL">分批发货（单批）</el-radio>
            <el-radio value="SPLIT">混合拆包发货（同单多仓 / 自仓+代发 一次发）</el-radio>
          </el-radio-group>
        </el-form-item>

        <!-- Single-shipment modes: FULL / PARTIAL -->
        <template v-if="shipForm.ship_mode !== 'SPLIT'">
          <el-row :gutter="12">
            <el-col :span="12">
              <el-form-item label="发货方式">
                <el-radio-group v-model="shipForm.delivery_type" @change="onDeliveryTypeChange">
                  <el-radio value="SELF">自仓 FEFO 出库</el-radio>
                  <el-radio value="DROP_SHIP">供应商代发</el-radio>
                </el-radio-group>
              </el-form-item>
            </el-col>
          </el-row>

          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item v-if="shipForm.delivery_type === 'SELF'" label="出库仓库" prop="warehouse_id">
                <el-select v-model="shipForm.warehouse_id" placeholder="请选择出库仓库" style="width: 100%">
                  <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
                </el-select>
              </el-form-item>
              <el-form-item v-else label="代发供应商" prop="supplier_id">
                <el-select v-model="shipForm.supplier_id" placeholder="请选择代发供应商" filterable style="width: 100%">
                  <el-option v-for="s in appStore.suppliers" :key="s.id" :label="s.supplier_name" :value="s.id" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="物流公司" prop="logistics_company">
                <el-select v-model="shipForm.logistics_company" placeholder="请选择物流公司" style="width: 100%">
                  <el-option v-for="company in LOGISTICS_COMPANY_OPTIONS" :key="company" :label="company" :value="company" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="物流成本" prop="shipping_cost">
                <el-input-number
                  v-model="shipForm.shipping_cost"
                  :min="0"
                  :precision="2"
                  placeholder="请输入物流成本"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
          </el-row>

          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item label="快递单号">
                <el-input v-model="shipForm.tracking_no" placeholder="选填，记录本批运单号" />
              </el-form-item>
            </el-col>
            <el-col :span="16">
              <el-form-item label="本批备注">
                <el-input v-model="shipForm.remark" placeholder="选填，如：第一批先发部分现货，剩余下周同仓/代发补发" />
              </el-form-item>
            </el-col>
          </el-row>

          <el-alert
            v-if="shipForm.delivery_type === 'SELF' && singleShipShortages.length > 0"
            :type="hasAnyInStockInSelectedWh ? 'warning' : 'error'"
            :closable="false"
            show-icon
            style="margin-bottom: 10px"
          >
            <template #title>
              <div style="display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap">
                <span>
                  {{
                    hasAnyInStockInSelectedWh
                      ? "所选仓库部分商品有货、部分暂缺（可先发当前有货商品，缺货商品采购入库后再点「继续发货」补发）："
                      : "所选仓库暂无可用现货，请切换其他仓库、改用供应商代发，或先采购入库后再发货："
                  }}
                </span>
                <el-button
                  v-if="hasAnyInStockInSelectedWh"
                  type="primary"
                  size="small"
                  @click="fillAvailableOnly"
                >
                  一键仅发当前有货
                </el-button>
              </div>
            </template>
            <div style="font-size: 12px; margin-top: 4px; line-height: 1.6">
              <div v-for="s in singleShipShortages" :key="s.key">{{ s.message }}</div>
            </div>
          </el-alert>

          <div style="display: flex; justify-content: space-between; align-items: center; margin: 4px 0 8px; flex-wrap: wrap; gap: 8px">
            <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
              <strong style="font-size: 13px">仓库实发商品明细（由仓库自定产品/规格，支持多行关联同一订单品）</strong>
              <el-button
                size="small"
                type="primary"
                plain
                icon="Plus"
                @click="addShipCustomRow()"
              >
                添加实发行
              </el-button>
              <el-button
                v-if="shipForm.delivery_type === 'SELF' && hasAnyInStockInSelectedWh"
                size="small"
                type="success"
                plain
                @click="fillAvailableOnly"
              >
                仅发现货
              </el-button>
              <el-button
                v-if="shipForm.ship_mode === 'PARTIAL'"
                size="small"
                plain
                @click="fillAllRemaining"
              >
                填满未发
              </el-button>
            </div>
            <span style="font-size: 12px; color: var(--xc-text-muted)">
              本批共发 <strong>{{ selectedShipLineCount }}</strong> 行
            </span>
          </div>

          <el-table :data="shipForm.items" row-key="uid" size="small" border style="margin-bottom: 8px">
            <el-table-column label="关联订单品（支持多对1）" min-width="185">
              <template #default="{ row }">
                <el-select
                  v-model="row.order_item_id"
                  size="small"
                  style="width: 100%"
                  @change="onShipRowOrderItemChange(row)"
                >
                  <el-option
                    v-for="oi in shipOrderMeta?.items || []"
                    :key="oi.id"
                    :label="`${oi.product_name || `SKU#${oi.sku_id}`}（下单 ${formatQty(oi.quantity)}${oi.unit || oi.base_unit || ''}）`"
                    :value="oi.id"
                  />
                </el-select>
                <div style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
                  已发 {{ formatQty(row.shipped_qty) }} · 剩余 {{ formatQty(row.remaining_qty) }}{{ row.order_unit || row.base_unit }}
                </div>
              </template>
            </el-table-column>
            <el-table-column label="实发产品 / 规格（仓库自定）" min-width="210">
              <template #default="{ row, $index }">
                <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                  <strong style="font-size: 12px">{{ row.product_name || `SKU #${row.sku_id}` }}</strong>
                  <el-tag v-if="row.sku_id !== row.order_sku_id" type="warning" size="small">换规/自定</el-tag>
                </div>
                <div style="font-size: 11px; color: var(--xc-text-muted); display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                  <span>{{ row.sku_code || "-" }} · {{ row.package_size || "-" }}</span>
                  <el-button link type="primary" size="small" @click="openShipSkuPicker($index)">
                    更换产品/规格
                  </el-button>
                </div>
                <div v-if="shipForm.delivery_type === 'SELF'" style="font-size: 11px; margin-top: 2px">
                  <span
                    v-if="hasWarehouseStockHint(shipForm.warehouse_id, row.sku_id)"
                    :style="{
                      color: isSingleLineStockShort(row) ? 'var(--xc-negative)' : 'var(--xc-positive)',
                      fontWeight: 600,
                    }"
                  >
                    本仓可用 {{ formatQty(getWarehouseAvailableQty(shipForm.warehouse_id, row.sku_id)) }}{{ row.base_unit }}
                  </span>
                  <span v-else style="color: var(--xc-text-muted)">
                    总可用 {{ formatQty(skuById(row.sku_id)?.available_qty ?? 0) }}{{ row.base_unit }}
                  </span>
                  <span
                    v-if="row.unit && row.base_unit && !isSameUnit(row.unit, row.base_unit)"
                    :style="{
                      color: convertShipRowToBase(row) === null ? 'var(--xc-negative)' : 'var(--xc-text-muted)',
                      marginLeft: '6px',
                    }"
                  >
                    <template v-if="convertShipRowToBase(row) !== null">
                      · 折合扣库 {{ formatQty(convertShipRowToBase(row)) }}{{ row.base_unit }}
                    </template>
                    <template v-else>
                      · 单位与 {{ row.base_unit }} 无法自动换算
                    </template>
                  </span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="实发数量 / 单位" width="235">
              <template #default="{ row }">
                <SpecQtyInput
                  v-model:quantity="row.ship_qty"
                  v-model:unit="row.unit"
                  :step="1"
                />
              </template>
            </el-table-column>
            <el-table-column v-if="shipForm.delivery_type === 'DROP_SHIP'" label="代发单价 (¥)" width="115">
              <template #default="{ row }">
                <el-input-number
                  v-model="row.drop_ship_cost_price"
                  :min="0"
                  :precision="2"
                  size="small"
                  controls-position="right"
                  style="width: 98px"
                />
              </template>
            </el-table-column>
            <el-table-column label="本行说明" min-width="120">
              <template #default="{ row }">
                <el-input
                  v-model="row.remark"
                  size="small"
                  placeholder="批号/包装说明"
                />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="95" align="center" fixed="right">
              <template #default="{ row, $index }">
                <el-button link type="primary" size="small" @click="duplicateShipRow(row)">+拆行</el-button>
                <el-button
                  v-if="shipForm.items.length > 1"
                  link
                  type="danger"
                  size="small"
                  @click="shipForm.items.splice($index, 1)"
                >
                  删
                </el-button>
              </template>
            </el-table-column>
          </el-table>

          <div style="display: flex; justify-content: flex-end; margin-top: 6px">
            <el-checkbox v-model="shipForm.mark_completed">
              本批发货后标记订单为已发齐（仓库换规格/多对1配货完结时勾选）
            </el-checkbox>
          </div>
        </template>

        <!-- Multi-package mixed shipping mode: SPLIT (e.g. A from Warehouse + B Drop-Ship in ONE submit) -->
        <template v-else>
          <div
            style="
              padding: 10px 12px;
              border-radius: 8px;
              background: var(--el-fill-color-lighter);
              margin-bottom: 12px;
            "
          >
            <div style="font-size: 12px; font-weight: 600; margin-bottom: 6px">
              订单待发商品分配总览（可按产品拆给不同仓库或供应商代发，未分配数量留待后续分批）：
            </div>
            <div style="display: flex; flex-wrap: wrap; gap: 8px">
              <el-tag
                v-for="summary in splitAllocationSummary"
                :key="summary.order_item_id"
                :type="summary.left < -1e-6 ? 'danger' : summary.left <= 1e-6 ? 'success' : 'warning'"
                size="small"
              >
                {{ summary.label }}：待发 {{ formatQty(summary.remaining_qty) }}{{ summary.order_unit || summary.base_unit }} · 本次分配
                {{ formatQty(summary.allocated) }} ·
                {{
                  summary.left < -1e-6
                    ? `超额 ${formatQty(-summary.left)}`
                    : summary.left <= 1e-6
                      ? "已全部分配"
                      : `剩余 ${formatQty(summary.left)}`
                }}
              </el-tag>
            </div>
          </div>

          <el-alert
            v-if="splitShipShortages.length > 0"
            type="error"
            :closable="false"
            show-icon
            style="margin-bottom: 12px"
          >
            <template #title>以下自仓包裹所选仓库可用库存不足，请调整数量、切换仓库或改为供应商代发：</template>
            <div style="font-size: 12px; margin-top: 4px; line-height: 1.6">
              <div v-for="s in splitShipShortages" :key="s.key">{{ s.message }}</div>
            </div>
          </el-alert>

          <div
            v-for="(pkg, pkgIdx) in splitPackages"
            :key="pkg.uid"
            style="
              border: 1px solid var(--el-border-color);
              border-radius: 8px;
              padding: 12px;
              margin-bottom: 12px;
            "
          >
            <div
              style="
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 10px;
                flex-wrap: wrap;
                gap: 8px;
              "
            >
              <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
                <el-tag :type="pkg.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
                  包裹 #{{ pkgIdx + 1 }}
                </el-tag>
                <el-radio-group v-model="pkg.delivery_type" size="small">
                  <el-radio-button value="SELF">自仓 FEFO 出库</el-radio-button>
                  <el-radio-button value="DROP_SHIP">供应商代发</el-radio-button>
                </el-radio-group>
              </div>
              <div style="display: flex; gap: 6px">
                <el-button
                  v-if="pkg.delivery_type === 'SELF'"
                  size="small"
                  link
                  type="success"
                  @click="fillAvailableIntoPackage(pkgIdx)"
                >
                  按现货填入
                </el-button>
                <el-button size="small" link type="primary" @click="fillRemainingIntoPackage(pkgIdx)">
                  填入剩余未分配
                </el-button>
                <el-button
                  v-if="splitPackages.length > 1"
                  size="small"
                  link
                  type="danger"
                  @click="removeSplitPackage(pkgIdx)"
                >
                  删除包裹
                </el-button>
              </div>
            </div>

            <el-row :gutter="10" style="margin-bottom: 8px">
              <el-col :span="6">
                <div style="font-size: 12px; margin-bottom: 4px; color: var(--xc-text-muted)">
                  <span style="color: var(--el-color-danger)">*</span>
                  {{ pkg.delivery_type === "SELF" ? "出库仓库" : "代发供应商" }}
                </div>
                <el-select
                  v-if="pkg.delivery_type === 'SELF'"
                  v-model="pkg.warehouse_id"
                  size="small"
                  placeholder="选择仓库"
                  style="width: 100%"
                >
                  <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
                </el-select>
                <el-select
                  v-else
                  v-model="pkg.supplier_id"
                  size="small"
                  filterable
                  placeholder="选择代发供应商"
                  style="width: 100%"
                >
                  <el-option v-for="s in appStore.suppliers" :key="s.id" :label="s.supplier_name" :value="s.id" />
                </el-select>
              </el-col>
              <el-col :span="5">
                <div style="font-size: 12px; margin-bottom: 4px; color: var(--xc-text-muted)">
                  <span style="color: var(--el-color-danger)">*</span> 物流公司
                </div>
                <el-select v-model="pkg.logistics_company" size="small" placeholder="选择物流" style="width: 100%">
                  <el-option v-for="c in LOGISTICS_COMPANY_OPTIONS" :key="c" :label="c" :value="c" />
                </el-select>
              </el-col>
              <el-col :span="4">
                <div style="font-size: 12px; margin-bottom: 4px; color: var(--xc-text-muted)">
                  <span style="color: var(--el-color-danger)">*</span> 物流成本
                </div>
                <el-input-number
                  v-model="pkg.shipping_cost"
                  :min="0"
                  :precision="2"
                  size="small"
                  controls-position="right"
                  placeholder="必填"
                  style="width: 100%"
                />
              </el-col>
              <el-col :span="4">
                <div style="font-size: 12px; margin-bottom: 4px; color: var(--xc-text-muted)">快递单号</div>
                <el-input v-model="pkg.tracking_no" size="small" placeholder="选填" />
              </el-col>
              <el-col :span="5">
                <div style="font-size: 12px; margin-bottom: 4px; color: var(--xc-text-muted)">包裹备注</div>
                <el-input v-model="pkg.remark" size="small" placeholder="选填" />
              </el-col>
            </el-row>

            <el-table :data="pkg.items" size="small" border>
              <el-table-column label="商品 / SKU / 规格" min-width="200">
                <template #default="{ row }">
                  <strong>{{ row.product_name || `SKU #${row.sku_id}` }}</strong>
                  <span style="margin-left: 6px; font-size: 11px; color: var(--xc-text-muted)">
                    {{ row.sku_code || "" }} {{ row.package_size ? `(${row.package_size})` : "" }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="订单未发" width="95" align="right">
                <template #default="{ row }">{{ formatQty(row.remaining_qty) }}{{ row.order_unit || row.base_unit }}</template>
              </el-table-column>
              <el-table-column v-if="pkg.delivery_type === 'SELF'" label="所选仓库可用" width="115" align="right">
                <template #default="{ row }">
                  <span
                    :style="{
                      color: isSplitLineStockShort(pkg, row) ? 'var(--xc-negative)' : 'var(--xc-positive)',
                      fontWeight: 600,
                    }"
                  >
                    {{ formatQty(getWarehouseAvailableQty(pkg.warehouse_id, row.sku_id)) }}{{ row.base_unit }}
                  </span>
                  <el-tag v-if="isSplitLineStockShort(pkg, row)" type="danger" size="small" style="margin-left: 4px">不足</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="本包裹发货数量" width="140">
                <template #default="{ row }">
                  <el-input-number
                    v-model="row.ship_qty"
                    :min="0"
                    :max="row.remaining_qty"
                    :precision="4"
                    :step="1"
                    size="small"
                    controls-position="right"
                    style="width: 120px"
                  />
                </template>
              </el-table-column>
              <el-table-column v-if="pkg.delivery_type === 'DROP_SHIP'" label="代发单价 (¥)" width="125">
                <template #default="{ row }">
                  <el-input-number
                    v-model="row.drop_ship_cost_price"
                    :min="0"
                    :precision="2"
                    size="small"
                    controls-position="right"
                    style="width: 105px"
                  />
                </template>
              </el-table-column>
              <el-table-column label="明细说明" min-width="140">
                <template #default="{ row }">
                  <el-input v-model="row.remark" size="small" placeholder="选填" />
                </template>
              </el-table-column>
            </el-table>
          </div>

          <el-button size="small" @click="addSplitPackage('SELF')">+ 新增自仓发货包裹</el-button>
          <el-button size="small" @click="addSplitPackage('DROP_SHIP')">+ 新增供应商代发包裹</el-button>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="shipDialog = false">取消</el-button>
        <el-button type="primary" :loading="shipping" @click="submitShip">
          {{
            shipForm.ship_mode === "SPLIT"
              ? `确认拆包发货（共 ${splitPackages.length} 个包裹）`
              : shipForm.ship_mode === "FULL"
                ? "确认整单发货"
                : "确认本批发货"
          }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Order Detail Drawer -->
    <el-drawer v-model="detailDrawer" :title="`订单全链路详情 - ${activeOrder?.order_no || ''}`" size="860px">
      <div v-if="activeOrder">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="订单号">
            <el-tag
              :type="activeOrder.order_channel === 'ONLINE' ? 'primary' : 'info'"
              size="small"
              style="margin-right: 6px"
            >
              {{ activeOrder.order_channel === "ONLINE" ? "线上订单" : "线下订单" }}
            </el-tag>
            <span class="mono">{{ activeOrder.order_no }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="订单状态">
            <el-tag :type="ORDER_STATUS_MAP[activeOrder.order_status]?.type || 'info'" size="small">
              {{ ORDER_STATUS_MAP[activeOrder.order_status]?.label || activeOrder.order_status }}
              <template v-if="activeOrder.order_status === 'PARTIAL_DELIVERED'">
                ({{ activeOrder.delivery_count || activeOrder.deliveries?.length || 1 }}批)
              </template>
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="来源店铺">{{ appStore.shopName(activeOrder.shop_id, activeOrder.shop_name) }}</el-descriptions-item>
          <el-descriptions-item label="所属公司主体">
            <span>{{ activeOrder.entity_name || appStore.entityName(activeOrder.entity_id) }}</span>
            <el-tag
              v-if="activeOrder.taxpayer_type === 'GENERAL'"
              type="primary"
              size="small"
              style="margin-left: 6px"
            >
              一般纳税人
            </el-tag>
            <el-tag
              v-else-if="activeOrder.taxpayer_type === 'SMALL_SCALE'"
              type="warning"
              size="small"
              style="margin-left: 6px"
            >
              小规模
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="客户">{{ appStore.customerName(activeOrder.customer_id, activeOrder.customer_name) }}</el-descriptions-item>
          <el-descriptions-item label="实付金额">{{ formatMoney(activeOrder.pay_amount) }}</el-descriptions-item>
          <el-descriptions-item label="物流总成本">{{ formatMoney(activeOrder.shipping_cost) }}</el-descriptions-item>
          <el-descriptions-item label="下单成本快照总额">{{ formatMoney(activeOrder.snapshot_cost_total) }}</el-descriptions-item>
          <el-descriptions-item label="快照预估毛利">
            <strong style="color: var(--xc-positive)">{{ formatMoney(activeOrder.snapshot_profit_est) }}</strong>
          </el-descriptions-item>
          <el-descriptions-item label="收货人">{{ activeOrder.consignee || "-" }} {{ activeOrder.consignee_phone }}</el-descriptions-item>
          <el-descriptions-item label="归属销售">{{ appStore.employeeName(activeOrder.employee_id, activeOrder.employee_name) }}</el-descriptions-item>
          <el-descriptions-item label="收货地址" :span="2">{{ activeOrder.consignee_address || "-" }}</el-descriptions-item>
          <el-descriptions-item label="订单备注" :span="2">
            <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px">
              <span>{{ activeOrder.remark || "-" }}</span>
              <el-button
                v-if="activeOrder.order_status !== 'CANCELLED'"
                link
                type="primary"
                size="small"
                @click="openEditOrder(activeOrder)"
              >
                编辑收货/备注
              </el-button>
            </div>
          </el-descriptions-item>
        </el-descriptions>

        <h4>商品明细（含固化成本快照与发货进度）</h4>
        <el-table :data="activeOrder.items || []" size="small" stripe style="margin-bottom: 18px">
          <el-table-column label="商品 / SKU / 规格" min-width="190">
            <template #default="{ row }">
              <div style="font-weight: 600">{{ row.product_name || `SKU #${row.sku_id}` }}</div>
              <div style="font-size: 11px; color: var(--xc-text-muted)">
                {{ row.sku_code || "-" }} · {{ row.package_size || "-" }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="下单量" width="95" align="right">
            <template #default="{ row }">{{ formatQty(row.quantity) }} {{ row.unit || row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column label="已发量" width="75" align="right">
            <template #default="{ row }">{{ formatQty(row.shipped_qty) }}</template>
          </el-table-column>
          <el-table-column label="未发量" width="75" align="right">
            <template #default="{ row }">
              <span :style="{ color: Number(row.remaining_qty || 0) > 0 ? 'var(--xc-negative)' : 'var(--xc-positive)', fontWeight: 600 }">
                {{ formatQty(row.remaining_qty) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="成本快照" width="135" align="right">
            <template #default="{ row }">
              {{ formatMoney(row.cost_price_snapshot) }}<span v-if="row.base_unit" style="font-size: 11px; color: var(--xc-text-muted)">/{{ row.base_unit }}</span>
              <el-tag size="small" type="info" style="margin-left: 4px">{{ row.cost_source || "-" }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="成交单价" width="90" align="right">
            <template #default="{ row }">{{ formatMoney(row.unit_price) }}</template>
          </el-table-column>
          <el-table-column label="快照毛利" width="95" align="right">
            <template #default="{ row }">
              <strong style="color: var(--xc-positive)">{{ formatMoney(row.snapshot_line_profit) }}</strong>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px">
          <h4 style="margin: 0">发货批次记录 (共 {{ activeOrder.deliveries?.length || 0 }} 批)</h4>
          <el-button
            v-if="['PAID', 'PARTIAL_DELIVERED'].includes(activeOrder.order_status) && activeOrder.ship_progress !== 'FULL'"
            type="success"
            size="small"
            @click="openShip(activeOrder)"
          >
            {{ activeOrder.ship_progress === "PARTIAL" ? "继续分批发货" : "去发货" }}
          </el-button>
        </div>

        <el-empty v-if="!activeOrder.deliveries?.length" description="暂未发货" :image-size="60" />

        <div
          v-for="dn in activeOrder.deliveries || []"
          :key="dn.id"
          style="border: 1px solid var(--el-border-color-lighter); border-radius: 8px; padding: 12px; margin-bottom: 12px"
        >
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; flex-wrap: wrap; gap: 8px">
            <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
              <el-tag size="small" type="info">第 {{ dn.batch_seq || "-" }} 批</el-tag>
              <span class="mono" style="font-weight: 600">{{ dn.delivery_no }}</span>
              <el-tag :type="dn.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
                {{ dn.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
              </el-tag>
              <span style="font-size: 12px; color: var(--xc-text-muted)">
                {{
                  dn.delivery_type === "DROP_SHIP"
                    ? `代发商：${appStore.supplierName(dn.supplier_id, dn.supplier_name)}`
                    : `出库仓：${appStore.warehouseName(dn.warehouse_id, dn.warehouse_name)}`
                }}
              </span>
            </div>
            <el-tag :type="DELIVERY_STATUS_MAP[dn.status]?.type || 'info'" size="small">
              {{ DELIVERY_STATUS_MAP[dn.status]?.label || dn.status }}
            </el-tag>
          </div>

          <div style="font-size: 12px; color: var(--xc-text-muted); margin-bottom: 8px; display: flex; gap: 16px; flex-wrap: wrap">
            <span>物流：{{ dn.logistics_company || "-" }}</span>
            <span>单号：<span class="mono">{{ dn.tracking_no || "-" }}</span></span>
            <span>物流成本：{{ formatMoney(dn.shipping_cost) }}</span>
            <span>发货时间：{{ formatDateTime(dn.ship_time) }}</span>
            <span v-if="dn.remark">备注：{{ dn.remark }}</span>
          </div>

          <el-table :data="dn.items || []" size="small" border>
            <el-table-column label="本次发货商品" min-width="190">
              <template #default="{ row }">
                <strong>{{ row.product_name || `SKU #${row.sku_id}` }}</strong>
                <span style="margin-left: 6px; font-size: 11px; color: var(--xc-text-muted)">
                  {{ row.sku_code || "" }} {{ row.package_size ? `(${row.package_size})` : "" }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="本批数量" width="105" align="right">
              <template #default="{ row }">{{ formatQty(row.quantity) }} {{ row.unit || row.base_unit || "" }}</template>
            </el-table-column>
            <el-table-column :label="dn.delivery_type === 'DROP_SHIP' ? '代发单价' : '扣减批次'" min-width="135">
              <template #default="{ row }">
                <span v-if="dn.delivery_type === 'DROP_SHIP'">{{ formatMoney(row.drop_ship_cost_price) }}</span>
                <span v-else class="mono">{{ row.batch_nos || "-" }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="remark" label="明细说明" min-width="130">
              <template #default="{ row }">{{ row.remark || "-" }}</template>
            </el-table-column>
          </el-table>
        </div>
      </div>
    </el-drawer>

    <!-- Edit Order Consignee & Remark Dialog -->
    <el-dialog v-model="editDialog" :title="`编辑订单：${editForm.order_no}`" width="560px">
      <el-form :model="editForm" label-width="90px">
        <el-form-item label="收货人">
          <el-input v-model="editForm.consignee" placeholder="请输入收货人姓名" />
        </el-form-item>
        <el-form-item label="收货电话">
          <el-input v-model="editForm.consignee_phone" placeholder="请输入收货联系电话" />
        </el-form-item>
        <el-form-item label="收货地址">
          <AddressInput v-model="editForm.consignee_address" layout="stack" />
        </el-form-item>
        <el-form-item label="订单备注">
          <el-input v-model="editForm.remark" type="textarea" :rows="3" placeholder="请输入订单备注" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingEdit" @click="submitEditOrder">保存修改</el-button>
      </template>
    </el-dialog>

    <SkuPickerDialog
      v-model="skuPickerVisible"
      :catalog="skuCatalog"
      :mode="skuPickerMode"
      :existing-sku-ids="orderExistingSkuIds"
      :current-sku-id="skuPickerCurrentId"
      @confirm="onSkuPickerConfirm"
    />

    <SkuPickerDialog
      v-model="shipSkuPickerVisible"
      :catalog="skuCatalog"
      mode="single"
      :current-sku-id="shipSkuPickerCurrentId"
      @confirm="onShipSkuPickerConfirm"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { orderApi } from "@/api/order";
import { fulfillmentApi } from "@/api/fulfillment";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import { useAppStore } from "@/stores/app";
import type { Customer, CustomerCreditSummary, OrderInfo, SkuCostItem } from "@/types/api";
import {
  DEFAULT_LOGISTICS_COMPANY,
  DELIVERY_STATUS_MAP,
  formatDateTime,
  formatMoney,
  LOGISTICS_COMPANY_OPTIONS,
  ORDER_STATUS_MAP,
  type LogisticsCompany,
} from "@/utils/format";
import { confirmAction } from "@/utils/confirm";
import { isSameUnit, skuUnitScaleFactor, trySkuUnitConvert } from "@/utils/unit";
import AddressInput from "@/components/AddressInput.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import SpecQtyInput from "@/components/SpecQtyInput.vue";

interface OrderLineDraft {
  sku_id: number | undefined;
  cost_preview: number;
  cost_source: string;
  base_unit: string;
  aux_unit: string;
  unit_conversion: number;
  quantity: number;
  unit: string;
  prev_unit: string;
  markup_amount: number;
  unit_price: number;
  pricing_mode: "markup" | "unit_price";
}

const appStore = useAppStore();
const loading = ref(false);
const keyword = ref("");
const entityFilter = ref<number | undefined>(undefined);
const taxpayerFilter = ref<string | undefined>(undefined);
const shopFilter = ref<number | undefined>(undefined);
const channelFilter = ref<string | undefined>(undefined);
const statusFilter = ref<string | undefined>(undefined);
const includeBrush = ref(false);
const page = ref(1);
const pageSize = ref(10);
const total = ref(0);
const orders = ref<OrderInfo[]>([]);

const createDialog = ref(false);
const submitting = ref(false);
const orderFormRef = ref<FormInstance>();
const skuCatalog = ref<SkuCostItem[]>([]);
const customerOptions = ref<Customer[]>([]);
const selectedCustomerCredit = ref<CustomerCreditSummary | null>(null);

const isProjectedOverLimit = computed(() => {
  const cs = selectedCustomerCredit.value;
  if (!cs || cs.settlement_type !== "MONTHLY") return false;
  const limit = Number(cs.credit_limit || 0);
  if (limit <= 0) return false;
  return Number(cs.unpaid_amount || 0) + orderTotalAmount.value > limit;
});

function onOrderPaidChange() {
  // 月结客户手动切回现结已收款时允许现结，切到挂账则自动按月结记账
}

function makeEmptyLine(): OrderLineDraft {
  return {
    sku_id: undefined,
    cost_preview: 0,
    cost_source: "",
    base_unit: "kg",
    aux_unit: "",
    unit_conversion: 1,
    quantity: 1,
    unit: "kg",
    prev_unit: "kg",
    markup_amount: 50,
    unit_price: 50,
    pricing_mode: "markup",
  };
}

const orderForm = reactive({
  shop_id: undefined as number | undefined,
  order_channel: "ONLINE" as "ONLINE" | "OFFLINE",
  customer_id: undefined as number | undefined,
  order_type: "NORMAL",
  platform_order_no: "",
  consignee: "",
  consignee_phone: "",
  consignee_address: "",
  remark: "",
  paid: true,
  items: [makeEmptyLine()],
});

const editDialog = ref(false);
const savingEdit = ref(false);
const editForm = reactive({
  id: 0,
  order_no: "",
  consignee: "",
  consignee_phone: "",
  consignee_address: "",
  remark: "",
});

const orderRules = computed<FormRules>(() => ({
  shop_id: [{ required: true, message: "请选择来源店铺", trigger: "change" }],
  customer_id: [{ required: true, message: "请选择客户", trigger: "change" }],
  platform_order_no:
    orderForm.order_channel === "ONLINE"
      ? [
          {
            required: true,
            validator: (_rule, value: string, callback) => {
              if (!String(value || "").trim()) {
                callback(new Error("线上订单必须填写线上订单号"));
              } else {
                callback();
              }
            },
            trigger: ["blur", "change"],
          },
        ]
      : [],
}));

function onOrderShopChange() {
  const shop = appStore.shops.find((s) => s.id === orderForm.shop_id);
  if (shop) {
    orderForm.order_channel = shop.platform === "OFFLINE" ? "OFFLINE" : "ONLINE";
  }
  orderFormRef.value?.clearValidate("platform_order_no");
}

function onOrderChannelChange() {
  if (orderForm.order_channel === "OFFLINE") {
    orderForm.platform_order_no = "";
  }
  orderFormRef.value?.clearValidate("platform_order_no");
}

async function onOrderCustomerChange(pickedCustomer?: Customer | null) {
  const customer =
    pickedCustomer || customerOptions.value.find((c) => c.id === orderForm.customer_id);
  selectedCustomerCredit.value = null;
  if (!customer) return;
  if (!orderForm.consignee && customer.contact_person) {
    orderForm.consignee = customer.contact_person;
  }
  if (!orderForm.consignee_phone && customer.phone) {
    orderForm.consignee_phone = customer.phone;
  }
  if (customer.settlement_type === "MONTHLY") {
    orderForm.paid = false;
  }
  try {
    selectedCustomerCredit.value = await partnerApi.getCreditSummary(customer.id);
    if (selectedCustomerCredit.value.settlement_type === "MONTHLY") {
      orderForm.paid = false;
    }
  } catch {
    // 忽略信用概览加载失败，后端下单时仍有权威风控校验
  }
}

function openEditOrder(row: OrderInfo) {
  editForm.id = row.id;
  editForm.order_no = row.order_no;
  editForm.consignee = row.consignee || "";
  editForm.consignee_phone = row.consignee_phone || "";
  editForm.consignee_address = row.consignee_address || "";
  editForm.remark = row.remark || "";
  editDialog.value = true;
}

async function submitEditOrder() {
  if (!editForm.id) return;
  savingEdit.value = true;
  try {
    await orderApi.update(editForm.id, {
      consignee: editForm.consignee.trim(),
      consignee_phone: editForm.consignee_phone.trim(),
      consignee_address: editForm.consignee_address.trim(),
      remark: editForm.remark.trim(),
    });
    editDialog.value = false;
    ElMessage.success("订单收货信息与备注已更新");
    await loadList();
    if (detailDrawer.value && activeOrder.value?.id === editForm.id) {
      await openDetail(editForm.id);
    }
  } finally {
    savingEdit.value = false;
  }
}

const orderTotalAmount = computed(() =>
  orderForm.items.reduce((acc, it) => acc + Number(it.quantity || 0) * Number(it.unit_price || 0), 0),
);
const orderTotalProfit = computed(() =>
  orderForm.items.reduce((acc, it) => acc + lineProfit(it), 0),
);

function scaledCostPreview(row: OrderLineDraft): number {
  const baseCost = Number(row.cost_preview || 0);
  if (!row.base_unit || !row.unit || isSameUnit(row.unit, row.base_unit)) {
    return baseCost;
  }
  const factor = skuUnitScaleFactor(row.unit, row.base_unit, {
    base_unit: row.base_unit,
    aux_unit: row.aux_unit,
    unit_conversion: row.unit_conversion,
  });
  if (factor === null) return baseCost;
  return Number((baseCost * factor).toFixed(4));
}

function lineProfit(row: OrderLineDraft): number {
  return (Number(row.unit_price || 0) - scaledCostPreview(row)) * Number(row.quantity || 0);
}

const COST_SOURCE_LABEL: Record<string, string> = {
  BATCH: "批次均价",
  QUOTE: "供应商报价",
  PURCHASE: "最近采购",
  NONE: "暂无底价",
};

const skuCatalogMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  skuCatalog.value.forEach((c) => m.set(c.sku_id, c));
  return m;
});

function skuById(skuId?: number): SkuCostItem | undefined {
  return skuId ? skuCatalogMap.value.get(skuId) : undefined;
}

const skuPickerVisible = ref(false);
const skuPickerMode = ref<"multiple" | "single">("multiple");
const skuPickerRowIndex = ref<number | null>(null);
const skuPickerCurrentId = computed(() => {
  if (skuPickerMode.value !== "single" || skuPickerRowIndex.value === null) return undefined;
  return orderForm.items[skuPickerRowIndex.value]?.sku_id;
});
const orderExistingSkuIds = computed(() =>
  orderForm.items.map((it) => it.sku_id).filter((id): id is number => Boolean(id)),
);

function openSkuPickerMultiple() {
  skuPickerMode.value = "multiple";
  skuPickerRowIndex.value = null;
  skuPickerVisible.value = true;
}

function openSkuPickerSingle(rowIndex: number) {
  skuPickerMode.value = "single";
  skuPickerRowIndex.value = rowIndex;
  skuPickerVisible.value = true;
}

function onSkuPickerConfirm(picked: SkuCostItem[]) {
  if (!picked.length) return;
  if (skuPickerMode.value === "single" && skuPickerRowIndex.value !== null) {
    const row = orderForm.items[skuPickerRowIndex.value];
    if (row) {
      row.sku_id = picked[0].sku_id;
      onSkuChange(row);
    }
    return;
  }

  // 移除空白占位行
  orderForm.items = orderForm.items.filter((it) => Boolean(it.sku_id));
  let added = 0;
  let incremented = 0;
  for (const item of picked) {
    const existing = orderForm.items.find((row) => row.sku_id === item.sku_id);
    if (existing) {
      existing.quantity = Number((Number(existing.quantity || 0) + 1).toFixed(4));
      incremented += 1;
    } else {
      const line = makeEmptyLine();
      line.sku_id = item.sku_id;
      onSkuChange(line);
      orderForm.items.push(line);
      added += 1;
    }
  }
  if (added && incremented) {
    ElMessage.success(`已新增 ${added} 个 SKU，并将 ${incremented} 个已有 SKU 数量各 +1`);
  } else if (added) {
    ElMessage.success(`已加入 ${added} 个原料 SKU`);
  } else if (incremented) {
    ElMessage.success(`已将 ${incremented} 个已有 SKU 数量各 +1`);
  }
}

function onSkuChange(row: OrderLineDraft) {
  const found = skuCatalog.value.find((c) => c.sku_id === row.sku_id);
  row.cost_preview = found ? Number(found.cost_price) : 0;
  row.cost_source = found ? found.cost_source : "NONE";
  row.base_unit = found?.base_unit || "kg";
  row.aux_unit = found?.aux_unit || "";
  row.unit_conversion = Number(found?.unit_conversion || 1) || 1;
  row.unit = row.base_unit;
  row.prev_unit = row.base_unit;
  row.pricing_mode = row.cost_source !== "NONE" ? "markup" : "unit_price";
  row.unit_price = Number((scaledCostPreview(row) + Number(row.markup_amount || 0)).toFixed(4));
}

function onLineUnitChange(row: OrderLineDraft) {
  const scaled = scaledCostPreview(row);
  if (row.prev_unit && row.unit && !isSameUnit(row.unit, row.prev_unit)) {
    const deltaFactor = skuUnitScaleFactor(row.unit, row.prev_unit, {
      base_unit: row.base_unit,
      aux_unit: row.aux_unit,
      unit_conversion: row.unit_conversion,
    });
    if (deltaFactor !== null && deltaFactor > 0) {
      row.markup_amount = Number((Number(row.markup_amount || 0) * deltaFactor).toFixed(4));
    }
  }
  row.prev_unit = row.unit || row.base_unit;
  row.unit_price = Number((scaled + Number(row.markup_amount || 0)).toFixed(4));
}

function onMarkupChange(row: OrderLineDraft) {
  row.pricing_mode = row.cost_source !== "NONE" ? "markup" : "unit_price";
  row.unit_price = Number((scaledCostPreview(row) + Number(row.markup_amount || 0)).toFixed(4));
}

function onUnitPriceChange(row: OrderLineDraft) {
  row.pricing_mode = "unit_price";
  row.markup_amount = Number((Number(row.unit_price || 0) - scaledCostPreview(row)).toFixed(4));
}

async function openCreateDialog() {
  try {
    const [catalog, customerRes] = await Promise.all([
      productApi.listSkuCostCatalog(),
      partnerApi.listCustomers({ page: 1, page_size: 100 }),
    ]);
    skuCatalog.value = catalog;
    customerOptions.value = customerRes.items;
  } catch {
    return;
  }
  orderForm.shop_id = appStore.shops[0]?.id;
  orderForm.order_channel = appStore.shops[0]?.platform === "OFFLINE" ? "OFFLINE" : "ONLINE";
  orderForm.customer_id = undefined;
  orderForm.order_type = "NORMAL";
  orderForm.platform_order_no = "";
  orderForm.consignee = "";
  orderForm.consignee_phone = "";
  orderForm.consignee_address = "";
  orderForm.remark = "";
  orderForm.paid = true;
  selectedCustomerCredit.value = null;
  orderForm.items = [];
  createDialog.value = true;
}

interface ShipItemDraft {
  uid: number;
  order_item_id: number;
  order_sku_id: number;
  order_unit: string;
  sku_id: number;
  sku_code: string;
  product_name: string;
  package_size: string;
  base_unit: string;
  aux_unit: string;
  unit_conversion: number;
  unit: string;
  order_qty: number;
  shipped_qty: number;
  remaining_qty: number;
  ship_qty: number;
  drop_ship_cost_price: number;
  remark: string;
}

let nextShipRowUid = 1;
const shipSkuPickerVisible = ref(false);
const shipSkuPickerRowIndex = ref<number | null>(null);
const shipSkuPickerCurrentId = computed(() => {
  if (shipSkuPickerRowIndex.value === null) return undefined;
  return shipForm.items[shipSkuPickerRowIndex.value]?.sku_id;
});

function openShipSkuPicker(rowIndex: number) {
  shipSkuPickerRowIndex.value = rowIndex;
  shipSkuPickerVisible.value = true;
}

function onShipSkuPickerConfirm(picked: SkuCostItem[]) {
  if (!picked.length || shipSkuPickerRowIndex.value === null) return;
  const row = shipForm.items[shipSkuPickerRowIndex.value];
  if (!row) return;
  const s = picked[0];
  row.sku_id = s.sku_id;
  row.sku_code = s.sku_code || "";
  row.product_name = s.product_name || "";
  row.package_size = s.package_size || "";
  row.base_unit = s.base_unit || "";
  row.aux_unit = s.aux_unit || "";
  row.unit_conversion = Number(s.unit_conversion || 1) || 1;
  if (!row.unit) row.unit = s.base_unit || "kg";
}

function onShipRowOrderItemChange(row: ShipItemDraft) {
  const oi = shipOrderMeta.value?.items?.find((x) => x.id === row.order_item_id);
  if (!oi) return;
  const orderQty = Number(oi.quantity || 0);
  const shippedQty = Number(oi.shipped_qty || 0);
  row.order_sku_id = oi.sku_id;
  row.order_unit = oi.unit || oi.base_unit || "";
  row.order_qty = orderQty;
  row.shipped_qty = shippedQty;
  row.remaining_qty = Math.max(Number((oi.remaining_qty ?? (orderQty - shippedQty)).toString()), 0);
}

function addShipCustomRow(orderItemId?: number) {
  const firstOi =
    (orderItemId ? shipOrderMeta.value?.items?.find((x) => x.id === orderItemId) : undefined) ||
    shipOrderMeta.value?.items?.find((x) => Number(x.remaining_qty ?? x.quantity) > 0) ||
    shipOrderMeta.value?.items?.[0];
  if (!firstOi) return;
  const orderQty = Number(firstOi.quantity || 0);
  const shippedQty = Number(firstOi.shipped_qty || 0);
  const remainingQty = Math.max(Number((firstOi.remaining_qty ?? (orderQty - shippedQty)).toString()), 0);
  shipForm.items.push({
    uid: nextShipRowUid++,
    order_item_id: firstOi.id,
    order_sku_id: firstOi.sku_id,
    order_unit: firstOi.unit || firstOi.base_unit || "",
    sku_id: firstOi.sku_id,
    sku_code: firstOi.sku_code || "",
    product_name: firstOi.product_name || "",
    package_size: firstOi.package_size || "",
    base_unit: firstOi.base_unit || "",
    aux_unit: firstOi.aux_unit || "",
    unit_conversion: Number(firstOi.unit_conversion || 1) || 1,
    unit: firstOi.unit || firstOi.base_unit || "kg",
    order_qty: orderQty,
    shipped_qty: shippedQty,
    remaining_qty: remainingQty,
    ship_qty: 1,
    drop_ship_cost_price: Number(firstOi.cost_price_snapshot || 0),
    remark: "",
  });
}

function duplicateShipRow(row: ShipItemDraft) {
  shipForm.items.push({
    ...row,
    uid: nextShipRowUid++,
    remark: "",
  });
}

interface SplitPackageDraft {
  uid: number;
  delivery_type: "SELF" | "DROP_SHIP";
  warehouse_id: number | undefined;
  supplier_id: number | undefined;
  logistics_company: LogisticsCompany;
  tracking_no: string;
  shipping_cost: number | undefined;
  remark: string;
  items: ShipItemDraft[];
}

const shipDialog = ref(false);
const shipping = ref(false);
const shipFormRef = ref<FormInstance>();
const shipOrderMeta = ref<OrderInfo | null>(null);
let nextPkgUid = 1;
const splitPackages = ref<SplitPackageDraft[]>([]);

const shipRules: FormRules = {
  warehouse_id: [{ required: true, message: "请选择出库仓库", trigger: "change" }],
  supplier_id: [{ required: true, message: "请选择代发供应商", trigger: "change" }],
  logistics_company: [{ required: true, message: "请选择物流公司", trigger: "change" }],
  shipping_cost: [{ required: true, type: "number", message: "请输入物流成本", trigger: ["blur", "change"] }],
};
const shipForm = reactive({
  order_id: 0,
  ship_mode: "FULL" as "FULL" | "PARTIAL" | "SPLIT",
  delivery_type: "SELF" as "SELF" | "DROP_SHIP",
  warehouse_id: undefined as number | undefined,
  supplier_id: undefined as number | undefined,
  logistics_company: DEFAULT_LOGISTICS_COMPANY as LogisticsCompany,
  tracking_no: "",
  shipping_cost: undefined as number | undefined,
  remark: "",
  mark_completed: false,
  items: [] as ShipItemDraft[],
});

const selectedShipLineCount = computed(() =>
  shipForm.items.filter((it) => Number(it.ship_qty || 0) > 0).length,
);
const selectedShipTotalQty = computed(() =>
  shipForm.items.reduce((acc, it) => acc + Number(it.ship_qty || 0), 0),
);

const splitAllocationSummary = computed(() => {
  const unshipped = shipForm.items.filter((it) => it.remaining_qty > 0);
  return unshipped.map((base) => {
    const allocated = splitPackages.value.reduce((acc, pkg) => {
      const found = pkg.items.find((it) => it.order_item_id === base.order_item_id);
      return acc + Number(found?.ship_qty || 0);
    }, 0);
    return {
      order_item_id: base.order_item_id,
      label: base.product_name || base.sku_code || `SKU #${base.sku_id}`,
      order_unit: base.order_unit,
      base_unit: base.base_unit,
      remaining_qty: base.remaining_qty,
      allocated,
      left: Number((base.remaining_qty - allocated).toFixed(4)),
    };
  });
});

interface StockShortageNotice {
  key: string;
  warehouse_id: number;
  sku_id: number;
  message: string;
}

function hasWarehouseStockHint(warehouseId: number | undefined, skuId: number): boolean {
  if (!warehouseId) return false;
  const whMap = shipOrderMeta.value?.warehouse_stock_map?.[String(warehouseId)];
  return Boolean(whMap && Object.prototype.hasOwnProperty.call(whMap, String(skuId)));
}

function getWarehouseAvailableQty(warehouseId: number | undefined, skuId: number): number {
  if (!warehouseId) return 0;
  const whMap = shipOrderMeta.value?.warehouse_stock_map?.[String(warehouseId)];
  if (!whMap) return 0;
  const raw = whMap[String(skuId)];
  const num = Number(raw ?? 0);
  return Number.isNaN(num) ? 0 : num;
}

function buildSkuGoodsLabel(it: ShipItemDraft): string {
  const name = it.product_name || it.sku_code || `SKU #${it.sku_id}`;
  return it.package_size ? `${name}(${it.package_size})` : name;
}

function convertShipRowToBase(row: ShipItemDraft): number | null {
  const n = Number(row.ship_qty || 0);
  if (!Number.isFinite(n) || n <= 0) return 0;
  return trySkuUnitConvert(n, row.unit, row.base_unit, {
    base_unit: row.base_unit,
    aux_unit: row.aux_unit,
    unit_conversion: row.unit_conversion,
  });
}

const singleShipShortages = computed<StockShortageNotice[]>(() => {
  if (shipForm.ship_mode === "SPLIT" || shipForm.delivery_type !== "SELF" || !shipForm.warehouse_id) {
    return [];
  }
  if (!shipOrderMeta.value?.warehouse_stock_map) return [];
  const whId = shipForm.warehouse_id;
  const whName = appStore.warehouseName(whId);
  const neededBySku = new Map<number, { qty: number; sample: ShipItemDraft }>();
  for (const it of shipForm.items) {
    const rawQ = Number(it.ship_qty || 0);
    if (rawQ <= 0) continue;
    const conv = convertShipRowToBase(it);
    const q = conv !== null ? conv : rawQ;
    const prev = neededBySku.get(it.sku_id);
    if (prev) {
      prev.qty = Number((prev.qty + q).toFixed(4));
    } else {
      neededBySku.set(it.sku_id, { qty: q, sample: it });
    }
  }
  const notices: StockShortageNotice[] = [];
  for (const [skuId, { qty, sample }] of neededBySku.entries()) {
    const avail = getWarehouseAvailableQty(whId, skuId);
    if (qty > avail + 1e-6) {
      const shortage = Number((qty - avail).toFixed(4));
      const unit = sample.base_unit || "";
      notices.push({
        key: `${whId}-${skuId}`,
        warehouse_id: whId,
        sku_id: skuId,
        message: `【${whName}】「${buildSkuGoodsLabel(sample)}」可用库存不足：当前可用 ${formatQty(avail)}${unit}，本次需出库 ${formatQty(qty)}${unit}，尚缺 ${formatQty(shortage)}${unit}`,
      });
    }
  }
  return notices;
});

function isSingleLineStockShort(row: ShipItemDraft): boolean {
  if (Number(row.ship_qty || 0) <= 0 || !shipForm.warehouse_id) return false;
  return singleShipShortages.value.some((s) => s.sku_id === row.sku_id);
}

const hasAnyInStockInSelectedWh = computed(() => {
  if (shipForm.delivery_type !== "SELF" || !shipForm.warehouse_id) return false;
  return shipForm.items.some(
    (it) => it.remaining_qty > 0 && getWarehouseAvailableQty(shipForm.warehouse_id, it.sku_id) > 0,
  );
});

function fillAvailableOnly() {
  if (!shipForm.warehouse_id) {
    ElMessage.warning("请先选择出库仓库");
    return;
  }
  shipForm.ship_mode = "PARTIAL";
  const availLeftBySku = new Map<number, number>();
  let filledLines = 0;
  for (const it of shipForm.items) {
    if (it.remaining_qty <= 0) {
      it.ship_qty = 0;
      continue;
    }
    if (!availLeftBySku.has(it.sku_id)) {
      availLeftBySku.set(it.sku_id, getWarehouseAvailableQty(shipForm.warehouse_id, it.sku_id));
    }
    const availLeftBase = availLeftBySku.get(it.sku_id) || 0;
    const availInShipUnit =
      trySkuUnitConvert(availLeftBase, it.base_unit, it.unit, {
        base_unit: it.base_unit,
        aux_unit: it.aux_unit,
        unit_conversion: it.unit_conversion,
      }) ?? availLeftBase;
    const take = Math.max(Math.min(it.remaining_qty, availInShipUnit), 0);
    it.ship_qty = Number(take.toFixed(4));
    const takeBase =
      trySkuUnitConvert(it.ship_qty, it.unit, it.base_unit, {
        base_unit: it.base_unit,
        aux_unit: it.aux_unit,
        unit_conversion: it.unit_conversion,
      }) ?? it.ship_qty;
    availLeftBySku.set(it.sku_id, Math.max(Number((availLeftBase - takeBase).toFixed(4)), 0));
    if (it.ship_qty > 0) filledLines += 1;
  }
  if (filledLines > 0) {
    ElMessage.success("已按所选仓库现货自动填充，缺货商品本次暂发 0，待采购入库后点「继续发货」即可补发");
  } else {
    ElMessage.warning("所选仓库当前无可用现货，请切换仓库、改用代发或采购入库后再发货");
  }
}

function fillAllRemaining() {
  shipForm.items.forEach((it) => {
    it.ship_qty = it.remaining_qty;
  });
}

const splitShipShortages = computed<StockShortageNotice[]>(() => {
  if (shipForm.ship_mode !== "SPLIT") return [];
  const neededByWhSku = new Map<string, { whId: number; skuId: number; qty: number; sample: ShipItemDraft }>();
  for (const pkg of splitPackages.value) {
    if (pkg.delivery_type !== "SELF" || !pkg.warehouse_id) continue;
    for (const it of pkg.items) {
      const rawQ = Number(it.ship_qty || 0);
      if (rawQ <= 0) continue;
      const conv = convertShipRowToBase(it);
      const q = conv !== null ? conv : rawQ;
      const key = `${pkg.warehouse_id}-${it.sku_id}`;
      const prev = neededByWhSku.get(key);
      if (prev) {
        prev.qty = Number((prev.qty + q).toFixed(4));
      } else {
        neededByWhSku.set(key, { whId: pkg.warehouse_id, skuId: it.sku_id, qty: q, sample: it });
      }
    }
  }
  const notices: StockShortageNotice[] = [];
  for (const [key, { whId, skuId, qty, sample }] of neededByWhSku.entries()) {
    const avail = getWarehouseAvailableQty(whId, skuId);
    if (qty > avail + 1e-6) {
      const shortage = Number((qty - avail).toFixed(4));
      const whName = appStore.warehouseName(whId);
      const unit = sample.base_unit || "";
      notices.push({
        key,
        warehouse_id: whId,
        sku_id: skuId,
        message: `【${whName}】「${buildSkuGoodsLabel(sample)}」可用库存不足：当前可用 ${formatQty(avail)}${unit}，本单各包裹合计需出库 ${formatQty(qty)}${unit}，尚缺 ${formatQty(shortage)}${unit}`,
      });
    }
  }
  return notices;
});

function isSplitLineStockShort(pkg: SplitPackageDraft, row: ShipItemDraft): boolean {
  if (pkg.delivery_type !== "SELF" || !pkg.warehouse_id || Number(row.ship_qty || 0) <= 0) return false;
  return splitShipShortages.value.some((s) => s.warehouse_id === pkg.warehouse_id && s.sku_id === row.sku_id);
}

function formatQty(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0";
  return Number(num.toFixed(4)).toString();
}

function makeSplitPackage(
  deliveryType: "SELF" | "DROP_SHIP",
  qtyResolver?: (item: ShipItemDraft, index: number) => number,
): SplitPackageDraft {
  const unshipped = shipForm.items.filter((it) => it.remaining_qty > 0);
  return {
    uid: nextPkgUid++,
    delivery_type: deliveryType,
    warehouse_id: appStore.warehouses[0]?.id,
    supplier_id: appStore.suppliers[0]?.id,
    logistics_company: DEFAULT_LOGISTICS_COMPANY,
    tracking_no: "",
    shipping_cost: undefined,
    remark: "",
    items: unshipped.map((it, idx) => ({
      ...it,
      ship_qty: qtyResolver ? qtyResolver(it, idx) : 0,
      remark: "",
    })),
  };
}

function initSplitPackages() {
  const unshipped = shipForm.items.filter((it) => it.remaining_qty > 0);
  if (unshipped.length >= 2) {
    // 默认包裹1(自仓)分配第1个产品，包裹2(代发)分配其余产品，完美贴合「A自仓发 + B代发」
    splitPackages.value = [
      makeSplitPackage("SELF", (it, idx) => (idx === 0 ? it.remaining_qty : 0)),
      makeSplitPackage("DROP_SHIP", (it, idx) => (idx > 0 ? it.remaining_qty : 0)),
    ];
  } else {
    splitPackages.value = [
      makeSplitPackage("SELF", (it) => it.remaining_qty),
      makeSplitPackage("DROP_SHIP", () => 0),
    ];
  }
}

function addSplitPackage(deliveryType: "SELF" | "DROP_SHIP") {
  splitPackages.value.push(makeSplitPackage(deliveryType, () => 0));
}

function removeSplitPackage(idx: number) {
  splitPackages.value.splice(idx, 1);
}

function fillAvailableIntoPackage(pkgIdx: number) {
  const pkg = splitPackages.value[pkgIdx];
  if (!pkg || pkg.delivery_type !== "SELF" || !pkg.warehouse_id) {
    ElMessage.warning("请先为该包裹选择出库仓库");
    return;
  }
  const whId = pkg.warehouse_id;
  // 先扣除其他同仓包裹已占用的现货（统一折合为基准单位），再把剩余现货分配给本包裹
  const usedInSameWhBySku = new Map<number, number>();
  splitPackages.value.forEach((other, oIdx) => {
    if (oIdx === pkgIdx || other.delivery_type !== "SELF" || other.warehouse_id !== whId) return;
    for (const x of other.items) {
      const usedBase = convertShipRowToBase(x) ?? Number(x.ship_qty || 0);
      usedInSameWhBySku.set(x.sku_id, (usedInSameWhBySku.get(x.sku_id) || 0) + usedBase);
    }
  });
  const availLeftBySku = new Map<number, number>();
  for (const item of pkg.items) {
    const allocatedOthers = splitPackages.value.reduce((acc, other, oIdx) => {
      if (oIdx === pkgIdx) return acc;
      const found = other.items.find((x) => x.order_item_id === item.order_item_id);
      return acc + Number(found?.ship_qty || 0);
    }, 0);
    const orderLeft = Math.max(Number((item.remaining_qty - allocatedOthers).toFixed(4)), 0);
    if (!availLeftBySku.has(item.sku_id)) {
      const totalAvail = getWarehouseAvailableQty(whId, item.sku_id);
      const alreadyUsed = usedInSameWhBySku.get(item.sku_id) || 0;
      availLeftBySku.set(item.sku_id, Math.max(Number((totalAvail - alreadyUsed).toFixed(4)), 0));
    }
    const availLeftBase = availLeftBySku.get(item.sku_id) || 0;
    const availInShipUnit =
      trySkuUnitConvert(availLeftBase, item.base_unit, item.unit, {
        base_unit: item.base_unit,
        aux_unit: item.aux_unit,
        unit_conversion: item.unit_conversion,
      }) ?? availLeftBase;
    const take = Math.max(Math.min(orderLeft, availInShipUnit), 0);
    item.ship_qty = Number(take.toFixed(4));
    const takeBase =
      trySkuUnitConvert(item.ship_qty, item.unit, item.base_unit, {
        base_unit: item.base_unit,
        aux_unit: item.aux_unit,
        unit_conversion: item.unit_conversion,
      }) ?? item.ship_qty;
    availLeftBySku.set(item.sku_id, Math.max(Number((availLeftBase - takeBase).toFixed(4)), 0));
  }
}

function fillRemainingIntoPackage(pkgIdx: number) {
  const pkg = splitPackages.value[pkgIdx];
  if (!pkg) return;
  for (const item of pkg.items) {
    const allocatedOthers = splitPackages.value.reduce((acc, other, oIdx) => {
      if (oIdx === pkgIdx) return acc;
      const found = other.items.find((x) => x.order_item_id === item.order_item_id);
      return acc + Number(found?.ship_qty || 0);
    }, 0);
    const left = Math.max(Number((item.remaining_qty - allocatedOthers).toFixed(4)), 0);
    item.ship_qty = left;
  }
}

function onShipModeChange() {
  if (shipForm.ship_mode === "FULL") {
    shipForm.items.forEach((it) => {
      it.ship_qty = it.remaining_qty;
    });
  } else if (shipForm.ship_mode === "SPLIT") {
    initSplitPackages();
  }
}

function onDeliveryTypeChange() {
  shipFormRef.value?.clearValidate(["warehouse_id", "supplier_id"]);
  if (shipForm.delivery_type === "DROP_SHIP" && shipForm.ship_mode === "FULL") {
    fillAllRemaining();
  }
}

const detailDrawer = ref(false);
const activeOrder = ref<OrderInfo | null>(null);

async function loadList() {
  loading.value = true;
  try {
    const res = await orderApi.list({
      page: page.value,
      page_size: pageSize.value,
      keyword: keyword.value || undefined,
      entity_id: entityFilter.value,
      taxpayer_type: taxpayerFilter.value || undefined,
      shop_id: shopFilter.value,
      order_channel: channelFilter.value || undefined,
      order_status: statusFilter.value,
      include_brush: includeBrush.value,
    });
    orders.value = res.items;
    total.value = res.pagination.total;
  } finally {
    loading.value = false;
  }
}

function handleSearch() {
  page.value = 1;
  loadList();
}

const hasActiveOrderFilters = computed(() =>
  Boolean(
    keyword.value.trim() ||
      entityFilter.value !== undefined ||
      taxpayerFilter.value ||
      shopFilter.value !== undefined ||
      channelFilter.value ||
      statusFilter.value ||
      includeBrush.value,
  ),
);

function resetOrderFilters() {
  keyword.value = "";
  entityFilter.value = undefined;
  taxpayerFilter.value = "";
  shopFilter.value = undefined;
  channelFilter.value = "";
  statusFilter.value = "";
  includeBrush.value = false;
  handleSearch();
}

function handleSizeChange(size: number) {
  pageSize.value = size;
  page.value = 1;
  loadList();
}

async function submitOrder() {
  const valid = await orderFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  if (!orderForm.shop_id || !orderForm.customer_id) return;
  const platformOrderNo = orderForm.platform_order_no.trim();
  if (orderForm.order_channel === "ONLINE" && !platformOrderNo) {
    ElMessage.warning("线上订单必须填写线上订单号");
    return;
  }
  const validItems = orderForm.items
    .filter((i) => i.sku_id)
    .map((i) => {
      const unit = (i.unit || "").trim();
      const canUseBackendMarkup =
        i.pricing_mode === "markup" &&
        i.cost_source !== "NONE" &&
        skuUnitScaleFactor(unit || i.base_unit, i.base_unit, {
          base_unit: i.base_unit,
          aux_unit: i.aux_unit,
          unit_conversion: i.unit_conversion,
        }) !== null;
      return canUseBackendMarkup
        ? {
            sku_id: i.sku_id,
            quantity: i.quantity,
            unit,
            markup_amount: i.markup_amount,
          }
        : {
            sku_id: i.sku_id,
            quantity: i.quantity,
            unit,
            unit_price: i.unit_price,
          };
    });
  if (!validItems.length) {
    ElMessage.warning("请至少选择一个 SKU 商品");
    return;
  }
  submitting.value = true;
  try {
    const created = await orderApi.create({
      shop_id: orderForm.shop_id,
      order_channel: orderForm.order_channel,
      customer_id: orderForm.customer_id,
      order_type: orderForm.order_type,
      platform_order_no: orderForm.order_channel === "ONLINE" ? platformOrderNo : "",
      consignee: orderForm.consignee.trim(),
      consignee_phone: orderForm.consignee_phone.trim(),
      consignee_address: orderForm.consignee_address.trim(),
      remark: orderForm.remark.trim(),
      paid: orderForm.paid,
      settlement_type:
        !orderForm.paid && selectedCustomerCredit.value?.settlement_type === "MONTHLY"
          ? "MONTHLY"
          : "PREPAID",
      items: validItems,
    });
    createDialog.value = false;
    ElMessage.success(`销售订单已创建，订单号：${created.order_no}`);
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    submitting.value = false;
  }
}

async function openShip(row: OrderInfo) {
  let detail: OrderInfo;
  try {
    detail = await orderApi.get(row.id);
  } catch {
    return;
  }
  const hasRemaining = (detail.items || []).some((it) => Number(it.remaining_qty ?? it.quantity) > 0);
  if (!hasRemaining) {
    ElMessage.info("该订单已全部发货，无可发商品");
    return;
  }
  shipOrderMeta.value = detail;
  splitPackages.value = [];
  shipForm.order_id = detail.id;
  // 若已有历史分批记录，默认进入「分批发货」并沿用上次发货方式/仓库，方便连续同仓分批或代发分批
  const lastDelivery = detail.deliveries?.length
    ? detail.deliveries[detail.deliveries.length - 1]
    : undefined;
  shipForm.ship_mode = detail.deliveries?.length ? "PARTIAL" : "FULL";
  shipForm.delivery_type = lastDelivery?.delivery_type || "SELF";
  shipForm.warehouse_id =
    lastDelivery && lastDelivery.delivery_type === "SELF" && lastDelivery.warehouse_id > 0
      ? lastDelivery.warehouse_id
      : appStore.warehouses[0]?.id;
  shipForm.supplier_id =
    lastDelivery && lastDelivery.delivery_type === "DROP_SHIP" && lastDelivery.supplier_id
      ? lastDelivery.supplier_id
      : appStore.suppliers[0]?.id;
  shipForm.logistics_company = DEFAULT_LOGISTICS_COMPANY;
  shipForm.tracking_no = "";
  shipForm.shipping_cost = undefined;
  shipForm.remark = "";
  shipForm.mark_completed = false;
  if (!skuCatalog.value.length) {
    productApi.listSkuCostCatalog().then((res) => { skuCatalog.value = res; }).catch(() => {});
  }
  shipForm.items = (detail.items || []).map((it) => {
    const orderQty = Number(it.quantity || 0);
    const shippedQty = Number(it.shipped_qty || 0);
    const remainingQty = Math.max(Number((it.remaining_qty ?? (orderQty - shippedQty)).toString()), 0);
    return {
      uid: nextShipRowUid++,
      order_item_id: it.id,
      order_sku_id: it.sku_id,
      order_unit: it.unit || it.base_unit || "",
      sku_id: it.sku_id,
      sku_code: it.sku_code || "",
      product_name: it.product_name || "",
      package_size: it.package_size || "",
      base_unit: it.base_unit || "",
      aux_unit: it.aux_unit || "",
      unit_conversion: Number(it.unit_conversion || 1) || 1,
      unit: it.unit || it.base_unit || "kg",
      order_qty: orderQty,
      shipped_qty: shippedQty,
      remaining_qty: remainingQty,
      ship_qty: remainingQty,
      drop_ship_cost_price: Number(it.cost_price_snapshot || 0),
      remark: "",
    };
  });
  shipDialog.value = true;
}

async function submitShip() {
  if (shipForm.ship_mode === "SPLIT") {
    await submitSplitShip();
    return;
  }

  const valid = await shipFormRef.value?.validate().catch(() => false);
  if (!valid) return;

  const itemsToShip = shipForm.items
    .filter((it) => Number(it.ship_qty || 0) > 0)
    .map((it) => ({
      order_item_id: it.order_item_id,
      sku_id: it.sku_id,
      quantity: it.ship_qty,
      unit: (it.unit || "").trim(),
      drop_ship_cost_price: shipForm.delivery_type === "DROP_SHIP" ? Number(it.drop_ship_cost_price || 0) : 0,
      remark: it.remark.trim(),
    }));

  if (!itemsToShip.length) {
    ElMessage.warning("请至少为一项商品填写大于 0 的本次发货数量");
    return;
  }

  for (const it of shipForm.items) {
    const sameSku = it.sku_id === it.order_sku_id;
    const sameUnit =
      !it.unit || !it.order_unit || it.unit.trim().toLowerCase() === it.order_unit.trim().toLowerCase();
    if (sameSku && sameUnit && Number(it.ship_qty || 0) > it.remaining_qty + 1e-6) {
      ElMessage.warning(`${it.product_name || it.sku_code} 本次发货数量不能超过剩余未发数量`);
      return;
    }
  }

  if (shipForm.delivery_type === "SELF" && singleShipShortages.value.length > 0) {
    ElMessage.error(singleShipShortages.value[0].message);
    return;
  }

  shipping.value = true;
  try {
    const res = await fulfillmentApi.shipOrder({
      order_id: shipForm.order_id,
      delivery_type: shipForm.delivery_type,
      warehouse_id: shipForm.delivery_type === "SELF" ? shipForm.warehouse_id : 0,
      supplier_id: shipForm.delivery_type === "DROP_SHIP" ? shipForm.supplier_id : undefined,
      logistics_company: shipForm.logistics_company,
      tracking_no: shipForm.tracking_no.trim(),
      shipping_cost: shipForm.shipping_cost,
      remark: shipForm.remark.trim(),
      mark_completed: shipForm.mark_completed,
      items: itemsToShip,
    });
    shipDialog.value = false;
    const isAllDone = (res as unknown as { all_shipped?: boolean }).all_shipped;
    ElMessage.success(isAllDone ? "发货成功，订单已全部发完" : "本批发货成功，订单剩余商品可继续分批发货");
    await loadList();
    if (detailDrawer.value && activeOrder.value?.id === shipForm.order_id) {
      activeOrder.value = await orderApi.get(shipForm.order_id);
    }
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    shipping.value = false;
  }
}

async function submitSplitShip() {
  if (!splitPackages.value.length) {
    ElMessage.warning("请至少配置一个发货包裹");
    return;
  }

  const overItem = splitAllocationSummary.value.find((s) => s.left < -1e-6);
  if (overItem) {
    ElMessage.warning(`「${overItem.label}」各包裹合计发货数量超过订单剩余未发数量`);
    return;
  }

  if (splitShipShortages.value.length > 0) {
    ElMessage.error(splitShipShortages.value[0].message);
    return;
  }

  const payloadPackages: Array<Record<string, unknown>> = [];
  for (let i = 0; i < splitPackages.value.length; i++) {
    const pkg = splitPackages.value[i];
    const label = `包裹 #${i + 1}`;
    if (pkg.delivery_type === "SELF" && !pkg.warehouse_id) {
      ElMessage.warning(`${label} 请选择出库仓库`);
      return;
    }
    if (pkg.delivery_type === "DROP_SHIP" && !pkg.supplier_id) {
      ElMessage.warning(`${label} 请选择代发供应商`);
      return;
    }
    if (!pkg.logistics_company) {
      ElMessage.warning(`${label} 请选择物流公司`);
      return;
    }
    if (pkg.shipping_cost === undefined || pkg.shipping_cost === null || Number(pkg.shipping_cost) < 0) {
      ElMessage.warning(`${label} 请输入物流成本`);
      return;
    }
    const pkgItems = pkg.items
      .filter((it) => Number(it.ship_qty || 0) > 0)
      .map((it) => ({
        order_item_id: it.order_item_id,
        sku_id: it.sku_id,
        quantity: it.ship_qty,
        unit: (it.unit || "").trim(),
        drop_ship_cost_price: pkg.delivery_type === "DROP_SHIP" ? Number(it.drop_ship_cost_price || 0) : 0,
        remark: it.remark.trim(),
      }));
    if (!pkgItems.length) {
      ElMessage.warning(`${label} 至少需要包含一件发货数量大于 0 的商品`);
      return;
    }
    payloadPackages.push({
      delivery_type: pkg.delivery_type,
      warehouse_id: pkg.delivery_type === "SELF" ? pkg.warehouse_id : 0,
      supplier_id: pkg.delivery_type === "DROP_SHIP" ? pkg.supplier_id : undefined,
      logistics_company: pkg.logistics_company,
      tracking_no: pkg.tracking_no.trim(),
      shipping_cost: pkg.shipping_cost,
      remark: pkg.remark.trim(),
      items: pkgItems,
    });
  }

  shipping.value = true;
  try {
    const res = await fulfillmentApi.shipOrderBatch({
      order_id: shipForm.order_id,
      packages: payloadPackages,
    });
    shipDialog.value = false;
    ElMessage.success(
      res.all_shipped
        ? `拆包发货成功，已生成 ${res.delivery_count} 张发货单，订单已全部发完`
        : `拆包发货成功，已生成 ${res.delivery_count} 张发货单，剩余商品可继续分批发货`,
    );
    await loadList();
    if (detailDrawer.value && activeOrder.value?.id === shipForm.order_id) {
      activeOrder.value = await orderApi.get(shipForm.order_id);
    }
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    shipping.value = false;
  }
}

async function openDetail(id: number) {
  try {
    activeOrder.value = await orderApi.get(id);
    detailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function finishOrder(id: number) {
  if (!(await confirmAction("确认将该订单标记为已完结？"))) return;
  try {
    await orderApi.finish(id);
    ElMessage.success("订单已完结");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function cancelOrder(id: number) {
  if (
    !(await confirmAction(
      "确认取消该订单？取消后无法再发货。已有净收款的订单需先完成退款，否则系统将拒绝取消。",
      "取消订单",
    ))
  )
    return;
  try {
    await orderApi.cancel(id);
    ElMessage.success("订单已取消");
    await loadList();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

onMounted(loadList);
</script>

<style scoped>
.order-items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
}

.order-items-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}

.order-items-empty {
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
