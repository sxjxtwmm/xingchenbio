<template>
  <div class="page-card">
    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input v-model="keyword" placeholder="订单号 / 平台单号 / 收货人" clearable style="width: 220px" @keyup.enter="handleSearch" />
        <el-select v-model="shopFilter" placeholder="全部店铺" clearable style="width: 150px" @change="handleSearch">
          <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
        </el-select>
        <el-select v-model="statusFilter" placeholder="订单状态" clearable style="width: 120px" @change="handleSearch">
          <el-option v-for="(cfg, key) in ORDER_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
        </el-select>
        <el-checkbox v-model="includeBrush" @change="handleSearch">包含刷单</el-checkbox>
        <el-button type="primary" @click="handleSearch">查询</el-button>
      </div>
      <el-button type="primary" @click="openCreateDialog">新建销售订单（看底价加价）</el-button>
    </div>

    <el-table :data="orders" v-loading="loading" stripe size="small">
      <el-table-column prop="order_no" label="系统单号" min-width="155" class-name="mono" />
      <el-table-column label="类型" width="75">
        <template #default="{ row }">
          <el-tag :type="row.order_type === 'BRUSH' ? 'danger' : 'info'" size="small">
            {{ row.order_type === "BRUSH" ? "刷单" : "正常" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="店铺" min-width="120" show-overflow-tooltip>
        <template #default="{ row }">{{ appStore.shopName(row.shop_id, row.shop_name) }}</template>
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
      <el-table-column label="状态" width="135">
        <template #default="{ row }">
          <el-tag
            v-if="row.order_status === 'PAID' && row.ship_progress === 'PARTIAL'"
            type="warning"
            size="small"
          >
            部分发货 ({{ row.delivery_count || 1 }}批)
          </el-tag>
          <el-tag v-else :type="ORDER_STATUS_MAP[row.order_status]?.type || 'info'" size="small">
            {{ ORDER_STATUS_MAP[row.order_status]?.label || row.order_status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="下单时间" width="160">
        <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="240" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDetail(row.id)">详情</el-button>
          <el-button
            v-if="row.order_status === 'PAID' && row.ship_progress !== 'FULL'"
            link
            type="success"
            size="small"
            @click="openShip(row)"
          >
            {{ row.ship_progress === "PARTIAL" ? "继续发货" : "发货" }}
          </el-button>
          <el-button v-if="row.order_status === 'DELIVERED'" link type="primary" size="small" @click="finishOrder(row.id)">
            完结
          </el-button>
          <el-button
            v-if="row.order_status === 'PAID' && row.ship_progress !== 'PARTIAL'"
            link
            type="danger"
            size="small"
            @click="cancelOrder(row.id)"
          >
            取消
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="page-pagination">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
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
      title="新建销售订单（查看实时底价 · 自主加价 · 固化快照）"
      width="880px"
      @closed="orderFormRef?.clearValidate()"
    >
      <el-form ref="orderFormRef" :model="orderForm" :rules="orderRules" label-width="95px">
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
              <el-select
                v-model="orderForm.customer_id"
                placeholder="请选择客户（必填）"
                filterable
                style="width: 100%"
              >
                <el-option
                  v-for="c in customerOptions"
                  :key="c.id"
                  :label="`${c.customer_name} (#${c.id})`"
                  :value="c.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="平台单号" prop="platform_order_no">
              <el-input
                v-model="orderForm.platform_order_no"
                :placeholder="isPlatformShop ? '平台来源必填，请输入平台单号' : '线下来源选填'"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="订单类型">
          <el-radio-group v-model="orderForm.order_type">
            <el-radio value="NORMAL">正常订单</el-radio>
            <el-radio value="BRUSH">刷单（自动排除统计）</el-radio>
          </el-radio-group>
        </el-form-item>

        <el-table :data="orderForm.items" size="small" border style="margin-bottom: 10px">
          <el-table-column label="选择原料 SKU（展示实时成本底价）" min-width="230">
            <template #default="{ row }">
              <el-select
                v-model="row.sku_id"
                filterable
                placeholder="选择SKU"
                style="width: 100%"
                @change="onSkuChange(row)"
              >
                <el-option
                  v-for="c in skuCatalog"
                  :key="c.sku_id"
                  :label="`${c.sku_code} · ${c.product_name}（底价 ¥${c.cost_price}）`"
                  :value="c.sku_id"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="实时底价" width="115" align="right">
            <template #default="{ row }">
              <span style="color: var(--xc-positive); font-weight: 600">{{ formatMoney(row.cost_preview) }}</span>
              <div style="font-size: 11px; color: var(--xc-text-muted)">{{ row.cost_source || "NONE" }}</div>
            </template>
          </el-table-column>
          <el-table-column label="数量" width="105">
            <template #default="{ row }">
              <el-input-number v-model="row.quantity" :min="0.01" size="small" controls-position="right" style="width: 85px" />
            </template>
          </el-table-column>
          <el-table-column label="加价 (+¥)" width="115">
            <template #default="{ row }">
              <el-input-number
                v-model="row.markup_amount"
                :step="10"
                :precision="2"
                size="small"
                controls-position="right"
                style="width: 95px"
                @change="onMarkupChange(row)"
              />
            </template>
          </el-table-column>
          <el-table-column label="成交单价 (¥)" width="125">
            <template #default="{ row }">
              <el-input-number
                v-model="row.unit_price"
                :min="0"
                :precision="2"
                size="small"
                controls-position="right"
                style="width: 105px"
                @change="onUnitPriceChange(row)"
              />
            </template>
          </el-table-column>
          <el-table-column label="行预估毛利" width="115" align="right">
            <template #default="{ row }">
              <span :style="{ color: lineProfit(row) < 0 ? 'var(--xc-negative)' : 'var(--xc-positive)', fontWeight: 600 }">
                {{ formatMoney(lineProfit(row)) }}
              </span>
              <div v-if="row.unit_price < row.cost_preview" style="font-size: 11px; color: var(--xc-negative)">
                低于成本价
              </div>
            </template>
          </el-table-column>
          <el-table-column width="54" align="center">
            <template #default="{ $index }">
              <el-button v-if="orderForm.items.length > 1" link type="danger" @click="orderForm.items.splice($index, 1)">删</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button size="small" @click="addOrderLine">+ 添加商品行</el-button>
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
        <el-button type="primary" :loading="submitting" @click="submitOrder">确认下单并固化成本快照</el-button>
      </template>
    </el-dialog>

    <!-- Ship Order Dialog (整单发货 / 分批发货 / 同仓分批 / 代发分批) -->
    <el-dialog
      v-model="shipDialog"
      :title="`订单发货 - ${shipOrderMeta?.order_no || ''}（支持整单 / 同仓分批 / 代发分批）`"
      width="940px"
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
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="发货模式">
              <el-radio-group v-model="shipForm.ship_mode" @change="onShipModeChange">
                <el-radio value="FULL">
                  {{ (shipOrderMeta?.deliveries?.length || 0) > 0 ? "剩余全部发货" : "整单发货" }}
                </el-radio>
                <el-radio value="PARTIAL">分批发货（指定品项与数量）</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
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

        <div style="display: flex; justify-content: space-between; align-items: center; margin: 4px 0 8px">
          <strong style="font-size: 13px">本次发货商品明细（记录本批具体所发商品与数量）</strong>
          <span style="font-size: 12px; color: var(--xc-text-muted)">
            本批共发 <strong>{{ selectedShipLineCount }}</strong> 个品项，合计数量 <strong>{{ formatQty(selectedShipTotalQty) }}</strong>
          </span>
        </div>

        <el-table :data="shipForm.items" size="small" border style="margin-bottom: 8px">
          <el-table-column label="商品 / SKU / 规格" min-width="210">
            <template #default="{ row }">
              <div style="font-weight: 600">{{ row.product_name || `SKU #${row.sku_id}` }}</div>
              <div style="font-size: 11px; color: var(--xc-text-muted)">
                {{ row.sku_code || "-" }} · {{ row.package_size || "-" }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="下单量" width="80" align="right">
            <template #default="{ row }">{{ formatQty(row.order_qty) }}{{ row.base_unit }}</template>
          </el-table-column>
          <el-table-column label="已发量" width="80" align="right">
            <template #default="{ row }">{{ formatQty(row.shipped_qty) }}{{ row.base_unit }}</template>
          </el-table-column>
          <el-table-column label="剩余未发" width="85" align="right">
            <template #default="{ row }">
              <span :style="{ color: row.remaining_qty > 0 ? 'var(--xc-positive)' : 'var(--xc-text-muted)', fontWeight: 600 }">
                {{ formatQty(row.remaining_qty) }}{{ row.base_unit }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="本次发货数量" width="135">
            <template #default="{ row }">
              <el-input-number
                v-model="row.ship_qty"
                :min="0"
                :max="row.remaining_qty"
                :precision="4"
                :step="1"
                :disabled="shipForm.ship_mode === 'FULL' || row.remaining_qty <= 0"
                size="small"
                controls-position="right"
                style="width: 115px"
              />
            </template>
          </el-table-column>
          <el-table-column v-if="shipForm.delivery_type === 'DROP_SHIP'" label="代发单价 (¥)" width="125">
            <template #default="{ row }">
              <el-input-number
                v-model="row.drop_ship_cost_price"
                :min="0"
                :precision="2"
                :disabled="row.remaining_qty <= 0"
                size="small"
                controls-position="right"
                style="width: 105px"
              />
            </template>
          </el-table-column>
          <el-table-column label="本批明细说明" min-width="150">
            <template #default="{ row }">
              <el-input
                v-model="row.remark"
                :disabled="row.remaining_qty <= 0"
                size="small"
                placeholder="选填，如批号/包装说明"
              />
            </template>
          </el-table-column>
        </el-table>
      </el-form>
      <template #footer>
        <el-button @click="shipDialog = false">取消</el-button>
        <el-button type="primary" :loading="shipping" @click="submitShip">
          {{ shipForm.ship_mode === "FULL" ? "确认整单发货" : "确认本批发货" }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Order Detail Drawer -->
    <el-drawer v-model="detailDrawer" :title="`订单全链路详情 - ${activeOrder?.order_no || ''}`" size="860px">
      <div v-if="activeOrder">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="系统单号">{{ activeOrder.order_no }}</el-descriptions-item>
          <el-descriptions-item label="订单状态">
            <el-tag
              v-if="activeOrder.order_status === 'PAID' && activeOrder.ship_progress === 'PARTIAL'"
              type="warning"
              size="small"
            >
              部分发货 ({{ activeOrder.delivery_count || activeOrder.deliveries?.length || 1 }}批)
            </el-tag>
            <el-tag v-else :type="ORDER_STATUS_MAP[activeOrder.order_status]?.type || 'info'" size="small">
              {{ ORDER_STATUS_MAP[activeOrder.order_status]?.label || activeOrder.order_status }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="来源店铺">{{ appStore.shopName(activeOrder.shop_id, activeOrder.shop_name) }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ appStore.customerName(activeOrder.customer_id, activeOrder.customer_name) }}</el-descriptions-item>
          <el-descriptions-item label="实付金额">{{ formatMoney(activeOrder.pay_amount) }}</el-descriptions-item>
          <el-descriptions-item label="物流总成本">{{ formatMoney(activeOrder.shipping_cost) }}</el-descriptions-item>
          <el-descriptions-item label="下单成本快照总额">{{ formatMoney(activeOrder.snapshot_cost_total) }}</el-descriptions-item>
          <el-descriptions-item label="快照预估毛利">
            <strong style="color: var(--xc-positive)">{{ formatMoney(activeOrder.snapshot_profit_est) }}</strong>
          </el-descriptions-item>
          <el-descriptions-item label="收货人">{{ activeOrder.consignee || "-" }} {{ activeOrder.consignee_phone }}</el-descriptions-item>
          <el-descriptions-item label="归属销售">{{ appStore.employeeName(activeOrder.employee_id, activeOrder.employee_name) }}</el-descriptions-item>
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
          <el-table-column label="下单量" width="75" align="right">
            <template #default="{ row }">{{ formatQty(row.quantity) }}</template>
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
          <el-table-column label="成本快照" width="115" align="right">
            <template #default="{ row }">
              {{ formatMoney(row.cost_price_snapshot) }}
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
            v-if="activeOrder.order_status === 'PAID' && activeOrder.ship_progress !== 'FULL'"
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
            <el-table-column label="本批数量" width="100" align="right">
              <template #default="{ row }">{{ formatQty(row.quantity) }}{{ row.base_unit || "" }}</template>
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
import type { Customer, OrderInfo, SkuCostItem } from "@/types/api";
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

interface OrderLineDraft {
  sku_id: number | undefined;
  cost_preview: number;
  cost_source: string;
  quantity: number;
  markup_amount: number;
  unit_price: number;
}

const appStore = useAppStore();
const loading = ref(false);
const keyword = ref("");
const shopFilter = ref<number | undefined>(undefined);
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

function makeEmptyLine(): OrderLineDraft {
  return {
    sku_id: undefined,
    cost_preview: 0,
    cost_source: "",
    quantity: 1,
    markup_amount: 50,
    unit_price: 50,
  };
}

const orderForm = reactive({
  shop_id: undefined as number | undefined,
  customer_id: undefined as number | undefined,
  order_type: "NORMAL",
  platform_order_no: "",
  items: [makeEmptyLine()],
});

const isPlatformShop = computed(() => {
  const shop = appStore.shops.find((s) => s.id === orderForm.shop_id);
  return Boolean(shop && shop.platform !== "OFFLINE");
});

const orderRules = computed<FormRules>(() => ({
  shop_id: [{ required: true, message: "请选择来源店铺", trigger: "change" }],
  customer_id: [{ required: true, message: "请选择客户", trigger: "change" }],
  platform_order_no: isPlatformShop.value
    ? [
        {
          required: true,
          validator: (_rule, value: string, callback) => {
            if (!String(value || "").trim()) {
              callback(new Error("平台来源订单必须填写平台单号"));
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
  orderFormRef.value?.clearValidate("platform_order_no");
}

const orderTotalAmount = computed(() =>
  orderForm.items.reduce((acc, it) => acc + Number(it.quantity || 0) * Number(it.unit_price || 0), 0),
);
const orderTotalProfit = computed(() =>
  orderForm.items.reduce((acc, it) => acc + lineProfit(it), 0),
);

function lineProfit(row: OrderLineDraft): number {
  return (Number(row.unit_price || 0) - Number(row.cost_preview || 0)) * Number(row.quantity || 0);
}

function addOrderLine() {
  orderForm.items.push(makeEmptyLine());
}

function onSkuChange(row: OrderLineDraft) {
  const found = skuCatalog.value.find((c) => c.sku_id === row.sku_id);
  row.cost_preview = found ? Number(found.cost_price) : 0;
  row.cost_source = found ? found.cost_source : "NONE";
  row.unit_price = Number((row.cost_preview + Number(row.markup_amount || 0)).toFixed(2));
}

function onMarkupChange(row: OrderLineDraft) {
  row.unit_price = Number((row.cost_preview + Number(row.markup_amount || 0)).toFixed(2));
}

function onUnitPriceChange(row: OrderLineDraft) {
  row.markup_amount = Number((Number(row.unit_price || 0) - row.cost_preview).toFixed(2));
}

async function openCreateDialog() {
  try {
    const [catalog, customerRes] = await Promise.all([
      productApi.listSkuCostCatalog(),
      partnerApi.listCustomers({ page: 1, page_size: 200 }),
    ]);
    skuCatalog.value = catalog;
    customerOptions.value = customerRes.items;
  } catch {
    return;
  }
  orderForm.shop_id = appStore.shops[0]?.id;
  orderForm.customer_id = undefined;
  orderForm.order_type = "NORMAL";
  orderForm.platform_order_no = "";
  orderForm.items = [makeEmptyLine()];
  if (skuCatalog.value.length > 0) {
    orderForm.items[0].sku_id = skuCatalog.value[0].sku_id;
    onSkuChange(orderForm.items[0]);
  }
  createDialog.value = true;
}

interface ShipItemDraft {
  order_item_id: number;
  sku_id: number;
  sku_code: string;
  product_name: string;
  package_size: string;
  base_unit: string;
  order_qty: number;
  shipped_qty: number;
  remaining_qty: number;
  ship_qty: number;
  drop_ship_cost_price: number;
  remark: string;
}

const shipDialog = ref(false);
const shipping = ref(false);
const shipFormRef = ref<FormInstance>();
const shipOrderMeta = ref<OrderInfo | null>(null);
const shipRules: FormRules = {
  warehouse_id: [{ required: true, message: "请选择出库仓库", trigger: "change" }],
  supplier_id: [{ required: true, message: "请选择代发供应商", trigger: "change" }],
  logistics_company: [{ required: true, message: "请选择物流公司", trigger: "change" }],
  shipping_cost: [{ required: true, type: "number", message: "请输入物流成本", trigger: ["blur", "change"] }],
};
const shipForm = reactive({
  order_id: 0,
  ship_mode: "FULL" as "FULL" | "PARTIAL",
  delivery_type: "SELF" as "SELF" | "DROP_SHIP",
  warehouse_id: undefined as number | undefined,
  supplier_id: undefined as number | undefined,
  logistics_company: DEFAULT_LOGISTICS_COMPANY as LogisticsCompany,
  tracking_no: "",
  shipping_cost: undefined as number | undefined,
  remark: "",
  items: [] as ShipItemDraft[],
});

const selectedShipLineCount = computed(() =>
  shipForm.items.filter((it) => Number(it.ship_qty || 0) > 0).length,
);
const selectedShipTotalQty = computed(() =>
  shipForm.items.reduce((acc, it) => acc + Number(it.ship_qty || 0), 0),
);

function formatQty(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0";
  return Number(num.toFixed(4)).toString();
}

function onShipModeChange() {
  if (shipForm.ship_mode === "FULL") {
    shipForm.items.forEach((it) => {
      it.ship_qty = it.remaining_qty;
    });
  }
}

function onDeliveryTypeChange() {
  shipFormRef.value?.clearValidate(["warehouse_id", "supplier_id"]);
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
      shop_id: shopFilter.value,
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
  if (isPlatformShop.value && !platformOrderNo) {
    ElMessage.warning("当前来源为平台店铺，请填写平台单号");
    return;
  }
  const validItems = orderForm.items
    .filter((i) => i.sku_id)
    .map((i) => ({
      sku_id: i.sku_id,
      quantity: i.quantity,
      unit_price: i.unit_price,
    }));
  if (!validItems.length) {
    ElMessage.warning("请至少选择一个 SKU 商品");
    return;
  }
  submitting.value = true;
  try {
    await orderApi.create({
      shop_id: orderForm.shop_id,
      customer_id: orderForm.customer_id,
      order_type: orderForm.order_type,
      platform_order_no: platformOrderNo,
      items: validItems,
    });
    createDialog.value = false;
    ElMessage.success("销售订单已创建，成本快照已固化");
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
  shipForm.items = (detail.items || []).map((it) => {
    const orderQty = Number(it.quantity || 0);
    const shippedQty = Number(it.shipped_qty || 0);
    const remainingQty = Math.max(Number((it.remaining_qty ?? (orderQty - shippedQty)).toString()), 0);
    return {
      order_item_id: it.id,
      sku_id: it.sku_id,
      sku_code: it.sku_code || "",
      product_name: it.product_name || "",
      package_size: it.package_size || "",
      base_unit: it.base_unit || "",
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
  const valid = await shipFormRef.value?.validate().catch(() => false);
  if (!valid) return;

  const itemsToShip = shipForm.items
    .filter((it) => Number(it.ship_qty || 0) > 0)
    .map((it) => ({
      order_item_id: it.order_item_id,
      quantity: it.ship_qty,
      drop_ship_cost_price: shipForm.delivery_type === "DROP_SHIP" ? Number(it.drop_ship_cost_price || 0) : 0,
      remark: it.remark.trim(),
    }));

  if (!itemsToShip.length) {
    ElMessage.warning("请至少为一项商品填写大于 0 的本次发货数量");
    return;
  }

  for (const it of shipForm.items) {
    if (Number(it.ship_qty || 0) > it.remaining_qty + 1e-6) {
      ElMessage.warning(`${it.product_name || it.sku_code} 本次发货数量不能超过剩余未发数量`);
      return;
    }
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
  if (!(await confirmAction("确认取消该订单？取消后无法再发货。", "取消订单"))) return;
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
