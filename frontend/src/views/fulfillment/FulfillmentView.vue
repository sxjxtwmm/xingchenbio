<template>
  <div class="page-card">
    <el-tabs v-model="activeTab" @tab-change="onTabChange">
      <!-- Deliveries -->
      <el-tab-pane label="发货单管理" name="deliveries">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="deliveryKeyword"
              placeholder="搜索发货单号 / 快递单号"
              clearable
              style="width: 220px"
              @keyup.enter="searchDeliveries"
            />
            <el-select
              v-model="deliveryStatusFilter"
              placeholder="全部状态"
              clearable
              style="width: 130px"
              @change="searchDeliveries"
            >
              <el-option v-for="(cfg, key) in DELIVERY_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
            </el-select>
            <el-button @click="searchDeliveries">查询</el-button>
            <el-button
              v-if="deliveryKeyword.trim() || deliveryStatusFilter"
              link
              type="info"
              @click="deliveryKeyword = ''; deliveryStatusFilter = ''; searchDeliveries()"
            >
              重置
            </el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="fulfillment.delivery"
          :data="deliveries"
          v-loading="deliveryLoading"
          stripe
          size="small"
          :action-default-width="215"
          empty-text="暂无发货单"
        >
          <el-table-column prop="delivery_no" label="发货单号" min-width="150" class-name="mono" />
          <el-table-column label="关联订单" min-width="145" class-name="mono">
            <template #default="{ row }">{{ row.order_no || `#${row.order_id}` }}</template>
          </el-table-column>
          <el-table-column label="客户" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column label="发货方式" width="100" align="center">
            <template #default="{ row }">
              <el-tag :type="row.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
                {{ row.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="发货仓 / 代发商" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">
              {{
                row.delivery_type === "DROP_SHIP"
                  ? appStore.supplierName(row.supplier_id, row.supplier_name)
                  : appStore.warehouseName(row.warehouse_id, row.warehouse_name)
              }}
            </template>
          </el-table-column>
          <el-table-column label="本次发货内容" min-width="230" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag size="small" type="info" style="margin-right: 6px">
                {{ row.items?.length || row.item_count || 0 }} 品
              </el-tag>
              <span>{{ row.items_summary || "-" }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="logistics_company" label="物流公司" width="100" />
          <el-table-column prop="tracking_no" label="快递单号" min-width="130" class-name="mono" />
          <el-table-column column-key="latest_route" label="最新路由" min-width="240">
            <template #default="{ row }">
              <template v-if="!row.tracking_no">
                <button
                  v-if="canEditTracking(row)"
                  type="button"
                  class="route-upload-hint"
                  @click="openTrackingDialog(row)"
                >
                  待上传单号
                </button>
                <span v-else class="route-empty-text">未上传单号</span>
              </template>
              <button
                v-else
                type="button"
                class="delivery-route-cell"
                :title="row.latest_route_context || '点击查询最新路由'"
                @click="openTraceDrawer(row.id)"
              >
                <div class="delivery-route-head">
                  <el-tag
                    :type="getLogisticsTransitStateMeta(row.transit_state).type"
                    size="small"
                  >
                    {{ getLogisticsTransitStateMeta(row.transit_state).label }}
                  </el-tag>
                  <span v-if="row.needs_sign_confirm" class="delivery-sign-pill">
                    <el-icon><Check /></el-icon>
                    <span>待确认签收</span>
                  </span>
                </div>
                <div
                  class="delivery-route-context"
                  :class="{ 'is-empty': !row.latest_route_context }"
                >
                  {{ row.latest_route_context || "点击查询最新路由" }}
                </div>
              </button>
            </template>
          </el-table-column>
          <el-table-column label="物流成本" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.shipping_cost) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="85" align="center">
            <template #default="{ row }">
              <el-tag :type="DELIVERY_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ DELIVERY_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column
            label="操作"
            width="215"
            :fixed="isCompactViewport ? false : 'right'"
            align="center"
          >
            <template #default="{ row }">
              <el-button
                v-if="canEditTracking(row)"
                link
                type="primary"
                size="small"
                @click="openTrackingDialog(row)"
              >
                {{ row.tracking_no ? "改单号" : "上传单号" }}
              </el-button>
              <el-button
                v-if="row.tracking_no"
                link
                type="primary"
                size="small"
                @click="openTraceDrawer(row.id)"
              >
                查路由
              </el-button>
              <el-button
                v-if="row.status === 'SHIPPED' && authStore.hasPerm('fulfillment:ship')"
                link
                type="primary"
                size="small"
                :loading="actionLock.isBusy(`sign-${row.id}`)"
                @click="signDelivery(row)"
              >
                确认签收
              </el-button>
              <el-button link type="info" size="small" @click="openDeliveryDetail(row.id)">详情</el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="deliveryPage"
            v-model:page-size="deliveryPageSize"
            :page-sizes="[20, 50, 100]"
            :total="deliveryTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadDeliveries"
            @size-change="searchDeliveries"
          />
        </div>
      </el-tab-pane>

      <!-- Sales Returns -->
      <el-tab-pane label="销售退货单" name="returns">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="returnKeyword"
              placeholder="搜索退货单号"
              clearable
              style="width: 210px"
              @keyup.enter="searchReturns"
            />
            <el-select
              v-model="returnStatusFilter"
              placeholder="全部状态"
              clearable
              style="width: 130px"
              @change="searchReturns"
            >
              <el-option v-for="(cfg, key) in RETURN_STATUS_MAP" :key="key" :label="cfg.label" :value="key" />
            </el-select>
            <el-button @click="searchReturns">查询</el-button>
            <el-button
              v-if="returnKeyword.trim() || returnStatusFilter"
              link
              type="info"
              @click="returnKeyword = ''; returnStatusFilter = ''; searchReturns()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'fulfillment:return'" type="primary" icon="Plus" @click="openReturnDialog">
              新建退货申请
            </el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="fulfillment.return"
          :data="returns"
          v-loading="returnLoading"
          stripe
          size="small"
          :action-default-width="230"
          empty-text="暂无退货单"
        >
          <el-table-column prop="return_no" label="退货单号" min-width="155" class-name="mono" />
          <el-table-column label="关联订单" min-width="160" class-name="mono" show-overflow-tooltip>
            <template #default="{ row }">{{ row.order_no || `#${row.order_id}` }}</template>
          </el-table-column>
          <el-table-column label="客户" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column prop="return_reason" label="退货原因" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">{{ row.return_reason || "-" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="95" align="center">
            <template #default="{ row }">
              <el-tag :type="RETURN_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ RETURN_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="申请时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column
            label="操作"
            width="230"
            :fixed="isCompactViewport ? false : 'right'"
            align="center"
          >
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openReturnDetail(row.id)">详情</el-button>
              <el-button
                v-if="row.status === 'APPLY' && !row.is_refund_only && authStore.hasPerm('fulfillment:return')"
                link
                type="warning"
                size="small"
                :loading="actionLock.isBusy(`ret-${row.id}`)"
                @click="transitionReturn(row.id, 'RECEIVED', '确认仓库已签收该退货包裹？')"
              >
                确认签收
              </el-button>
              <el-button
                v-if="(row.status === 'APPLY' || row.status === 'RECEIVED') && !row.is_refund_only && canInspectReturn"
                link
                type="success"
                size="small"
                @click="openInspect(row.id)"
              >
                质检入库
              </el-button>
              <el-button
                v-if="(row.status === 'APPLY' || row.status === 'RECEIVED') && authStore.hasPerm('fulfillment:return')"
                link
                type="danger"
                size="small"
                :loading="actionLock.isBusy(`ret-${row.id}`)"
                @click="transitionReturn(row.id, 'REJECTED', '确认驳回该退货申请？')"
              >
                驳回
              </el-button>
              <el-button
                v-if="(row.status === 'STORED' || (row.status === 'APPLY' && row.is_refund_only)) && authStore.hasPerm('fulfillment:return')"
                link
                type="primary"
                size="small"
                :loading="actionLock.isBusy(`ret-${row.id}`)"
                @click="transitionReturn(row.id, 'REFUNDED', '确认该退货单已在财务模块足额退款并关闭？')"
              >
                确认已退款
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="returnPage"
            v-model:page-size="returnPageSize"
            :page-sizes="[20, 50, 100]"
            :total="returnTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadReturns"
            @size-change="searchReturns"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- Return Dialog (Supports Multi-Item Return & Logistics Info; Quality Inspected at STORED Stage) -->
    <el-dialog
      v-model="returnDialog"
      title="新建销售退货申请（质检结论于收货质检入库环节核定）"
      width="780px"
      @closed="returnFormRef?.clearValidate()"
    >
      <el-form ref="returnFormRef" :model="returnForm" :rules="returnRules" label-width="100px">
        <el-form-item label="选择原订单" prop="order_id">
          <el-select
            v-model="returnForm.order_id"
            filterable
            remote
            reserve-keyword
            :remote-method="searchOrdersForReturn"
            :loading="searchingOrders"
            placeholder="输入订单号或客户名搜索原订单"
            style="width: 100%"
            @change="onReturnOrderChange"
          >
            <el-option
              v-for="o in orderOptions"
              :key="o.id"
              :label="`${o.order_no} · ${appStore.customerName(o.customer_id, o.customer_name)} · ${formatMoney(o.pay_amount)}`"
              :value="o.id"
            />
          </el-select>
        </el-form-item>

        <el-form-item label="退货商品明细" required>
          <el-table
            :data="returnLineDrafts"
            v-loading="loadingOrderItems"
            size="small"
            border
            style="width: 100%"
            empty-text="请先选择原订单"
          >
            <el-table-column width="42" align="center">
              <template #default="{ row }">
                <el-checkbox v-model="row.selected" />
              </template>
            </el-table-column>
            <el-table-column label="商品 / 规格" min-width="175">
              <template #default="{ row }">
                <div style="font-weight: 600">{{ row.label }}</div>
                <div style="font-size: 11px; color: var(--xc-text-muted)">
                  下单 {{ formatQtyNumber(row.order_qty) }}{{ row.unit }} · 已发 {{ formatQtyNumber(row.shipped_qty) }}{{ row.unit }}
                </div>
              </template>
            </el-table-column>
            <el-table-column label="退货类型" width="165">
              <template #default="{ row }">
                <el-select
                  v-model="row.return_type"
                  size="small"
                  style="width: 100%"
                  @change="onDraftReturnTypeChange(row)"
                >
                  <el-option :value="1" label="退货退款（实物回库）" :disabled="row.shipped_qty <= 0" />
                  <el-option :value="2" label="仅退款（不退实物）" />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column label="退货数量（订单单位）" width="160">
              <template #default="{ row }">
                <el-input-number
                  v-model="row.return_qty"
                  :disabled="!row.selected"
                  :min="0.0001"
                  :max="row.return_type === 1 ? Math.max(row.shipped_qty, 0.0001) : row.order_qty"
                  :precision="4"
                  :controls="false"
                  size="small"
                  style="width: 110px"
                />
                <span style="font-size: 11px; color: var(--xc-text-muted); margin-left: 4px">{{ row.unit }}</span>
              </template>
            </el-table-column>
          </el-table>
        </el-form-item>

        <el-row v-if="hasSelectedPhysicalReturn" :gutter="12">
          <el-col :span="8">
            <el-form-item label="入库仓库">
              <el-select v-model="returnForm.warehouse_id" clearable placeholder="留空按原出库仓" style="width: 100%">
                <el-option v-for="w in appStore.activeWarehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="退货物流">
              <el-select v-model="returnForm.logistics_company" clearable placeholder="选填" style="width: 100%">
                <el-option v-for="c in LOGISTICS_COMPANY_OPTIONS" :key="c" :label="c" :value="c" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="退货运单号">
              <el-input v-model="returnForm.tracking_no" maxlength="64" placeholder="选填" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="退货原因">
          <el-input v-model="returnForm.return_reason" maxlength="255" placeholder="选填，如包装破损、规格不符等" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="returnDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingReturn" @click="submitReturn">提交申请</el-button>
      </template>
    </el-dialog>

    <!-- Delivery Detail Drawer -->
    <el-drawer
      v-model="deliveryDetailDrawer"
      :title="`发货单详情 - ${activeDelivery?.delivery_no || ''}`"
      size="min(760px, 100vw)"
    >
      <div v-loading="deliveryDetailLoading">
        <template v-if="activeDelivery">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
            <el-descriptions-item label="发货单号">{{ activeDelivery.delivery_no }}</el-descriptions-item>
            <el-descriptions-item label="关联订单号">{{ activeDelivery.order_no || `#${activeDelivery.order_id}` }}</el-descriptions-item>
            <el-descriptions-item label="客户">
              {{ appStore.customerName(activeDelivery.customer_id, activeDelivery.customer_name) }}
            </el-descriptions-item>
            <el-descriptions-item label="来源店铺">
              {{ appStore.shopName(activeDelivery.shop_id, activeDelivery.shop_name) }}
            </el-descriptions-item>
            <el-descriptions-item label="发货方式">
              <el-tag :type="activeDelivery.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
                {{ activeDelivery.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item :label="activeDelivery.delivery_type === 'DROP_SHIP' ? '代发供应商' : '出库仓库'">
              {{
                activeDelivery.delivery_type === "DROP_SHIP"
                  ? appStore.supplierName(activeDelivery.supplier_id, activeDelivery.supplier_name)
                  : appStore.warehouseName(activeDelivery.warehouse_id, activeDelivery.warehouse_name)
              }}
            </el-descriptions-item>
            <el-descriptions-item label="物流公司">{{ activeDelivery.logistics_company || "-" }}</el-descriptions-item>
            <el-descriptions-item label="快递单号">
              <span class="mono tabular">{{ activeDelivery.tracking_no || "-" }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="物流成本">{{ formatMoney(activeDelivery.shipping_cost) }}</el-descriptions-item>
            <el-descriptions-item label="发货时间">{{ formatDateTime(activeDelivery.ship_time) }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="DELIVERY_STATUS_MAP[activeDelivery.status]?.type || 'info'" size="small">
                {{ DELIVERY_STATUS_MAP[activeDelivery.status]?.label || activeDelivery.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="备注">{{ activeDelivery.remark || "-" }}</el-descriptions-item>
          </el-descriptions>

          <section class="drawer-route-panel">
            <div class="drawer-route-head">
              <div class="drawer-route-status">
                <span class="drawer-route-title">最新物流路由</span>
                <el-tag
                  v-if="activeDelivery.tracking_no"
                  :type="getLogisticsTransitStateMeta(activeDelivery.transit_state).type"
                  size="small"
                >
                  {{ getLogisticsTransitStateMeta(activeDelivery.transit_state).label }}
                </el-tag>
                <span v-if="activeDelivery.needs_sign_confirm" class="delivery-sign-pill">
                  <el-icon><Check /></el-icon>
                  <span>物流已签收，待确认</span>
                </span>
              </div>
              <div class="drawer-route-actions">
                <el-button
                  v-if="activeDelivery.tracking_no"
                  type="primary"
                  plain
                  size="small"
                  @click="openTraceDrawer(activeDelivery.id)"
                >
                  查看完整轨迹
                </el-button>
                <el-button
                  v-if="canEditTracking(activeDelivery)"
                  size="small"
                  @click="openTrackingDialog(activeDelivery)"
                >
                  {{ activeDelivery.tracking_no ? "修改单号" : "上传单号" }}
                </el-button>
                <el-button
                  v-if="activeDelivery.status === 'SHIPPED' && authStore.hasPerm('fulfillment:ship')"
                  type="success"
                  size="small"
                  :loading="actionLock.isBusy(`sign-${activeDelivery.id}`)"
                  @click="signDelivery(activeDelivery)"
                >
                  确认签收
                </el-button>
              </div>
            </div>
            <div v-if="activeDelivery.tracking_no" class="drawer-route-body">
              <div
                class="drawer-route-context"
                :class="{ 'is-empty': !activeDelivery.latest_route_context }"
              >
                {{ activeDelivery.latest_route_context || "暂无最新路由记录，可点击「查看完整轨迹」刷新" }}
              </div>
              <div class="drawer-route-meta">
                <span v-if="activeDelivery.latest_route_time" class="tabular">
                  节点时间：{{ formatDateTime(activeDelivery.latest_route_time) }}
                </span>
                <span v-if="activeDelivery.last_queried_at" class="tabular">
                  上次查询：{{ formatDateTime(activeDelivery.last_queried_at) }}
                </span>
              </div>
              <div v-if="activeDelivery.trace_error" class="drawer-route-error">
                查询提示：{{ activeDelivery.trace_error }}
              </div>
            </div>
            <div v-else class="drawer-route-empty">
              该发货单暂未上传快递单号，上传单号后可实时跟踪物流路由。
            </div>
          </section>

          <h4>本批发货商品明细（共 {{ activeDelivery.items?.length || 0 }} 行）</h4>
          <DeliveryItemsTable :items="activeDelivery.items || []" show-remark />
        </template>
      </div>
    </el-drawer>

    <!-- Return Detail Drawer -->
    <el-drawer v-model="returnDetailDrawer" :title="`退货单详情 - ${activeReturn?.return_no || ''}`" size="760px">
      <div v-loading="returnDetailLoading">
        <template v-if="activeReturn">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
            <el-descriptions-item label="退货单号">{{ activeReturn.return_no }}</el-descriptions-item>
            <el-descriptions-item label="关联订单">{{ activeReturn.order_no || `#${activeReturn.order_id}` }}</el-descriptions-item>
            <el-descriptions-item label="客户">{{ appStore.customerName(activeReturn.customer_id, activeReturn.customer_name) }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="RETURN_STATUS_MAP[activeReturn.status]?.type || 'info'" size="small">
                {{ RETURN_STATUS_MAP[activeReturn.status]?.label || activeReturn.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="入库仓库">{{ appStore.warehouseName(activeReturn.warehouse_id) }}</el-descriptions-item>
            <el-descriptions-item label="申请时间">{{ formatDateTime(activeReturn.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="退货物流">{{ activeReturn.logistics_company || "-" }}</el-descriptions-item>
            <el-descriptions-item label="快递单号">
              <span class="mono">{{ activeReturn.tracking_no || "-" }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="退货原因" :span="2">{{ activeReturn.return_reason || "-" }}</el-descriptions-item>
            <el-descriptions-item v-if="activeReturn.remark" label="质检/处理备注" :span="2">
              {{ activeReturn.remark }}
            </el-descriptions-item>
          </el-descriptions>

          <h4>退货明细（共 {{ activeReturn.items?.length || 0 }} 条）</h4>
          <el-table :data="activeReturn.items || []" size="small" stripe border>
            <el-table-column label="退货商品 / 批次" min-width="180">
              <template #default="{ row }">
                <div style="font-weight: 600">{{ row.product_name || `订单明细 #${row.order_item_id}` }}</div>
                <div style="font-size: 11px; color: var(--xc-text-muted)">
                  <span v-if="row.sku_code" class="mono">{{ row.sku_code }}</span>
                  <span v-if="row.package_size"> · {{ row.package_size }}</span>
                  <span v-if="row.batch_no"> · 批次 {{ row.batch_no }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="退货类型" width="95" align="center">
              <template #default="{ row }">
                <el-tag :type="RETURN_TYPE_MAP[row.return_type]?.type || 'info'" size="small">
                  {{ RETURN_TYPE_MAP[row.return_type]?.label || (row.return_type === 2 ? "仅退款" : "退货退款") }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="申请退货量" width="125" align="right">
              <template #default="{ row }">{{ formatQtyNumber(row.return_qty) }} {{ row.unit || "" }}</template>
            </el-table-column>
            <el-table-column label="实际回库量" width="125" align="right">
              <template #default="{ row }">{{ formatQtyNumber(row.actual_qty) }} {{ row.unit || "" }}</template>
            </el-table-column>
            <el-table-column label="质检结论" min-width="135">
              <template #default="{ row }">
                <el-tag :type="QUALITY_STATUS_MAP[row.quality_status]?.type || 'info'" size="small">
                  {{ QUALITY_STATUS_MAP[row.quality_status]?.label || row.quality_status }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>

          <template v-if="activeReturn.dispositions?.length">
            <h4 style="margin-top: 16px">质检拆分处置记录（共 {{ activeReturn.dispositions.length }} 段）</h4>
            <el-table :data="activeReturn.dispositions" size="small" stripe border>
              <el-table-column prop="return_item_id" label="退货行ID" width="90" />
              <el-table-column label="处置结论" min-width="140">
                <template #default="{ row }">
                  <el-tag :type="QUALITY_STATUS_MAP[row.quality_status]?.type || 'info'" size="small">
                    {{ QUALITY_STATUS_MAP[row.quality_status]?.label || row.quality_status }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="订单单位量" width="120" align="right">
                <template #default="{ row }">
                  {{ formatQtyNumber(row.order_qty) }} {{ returnItemUnit(row.return_item_id) }}
                </template>
              </el-table-column>
              <el-table-column label="基准入库量" width="120" align="right">
                <template #default="{ row }">
                  {{ formatQtyNumber(row.stock_qty) }} {{ returnItemBaseUnit(row.return_item_id) }}
                </template>
              </el-table-column>
              <el-table-column label="目标批次" width="95">
                <template #default="{ row }">{{ row.target_batch_id ? `#${row.target_batch_id}` : "-" }}</template>
              </el-table-column>
              <el-table-column prop="remark" label="说明" min-width="120" show-overflow-tooltip>
                <template #default="{ row }">{{ row.remark || "-" }}</template>
              </el-table-column>
            </el-table>
          </template>

          <div
            v-if="(activeReturn.status === 'APPLY' || activeReturn.status === 'RECEIVED') && !activeReturnRefundOnly"
            style="margin-top: 16px; display: flex; gap: 8px; justify-content: flex-end"
          >
            <el-button
              v-if="activeReturn.status === 'APPLY'"
              v-perm="'fulfillment:return'"
              type="warning"
              :loading="actionLock.isBusy(`ret-${activeReturn.id}`)"
              @click="transitionReturn(activeReturn.id, 'RECEIVED', '确认仓库已签收该退货包裹？')"
            >
              确认签收
            </el-button>
            <el-button v-if="canInspectReturn" type="success" @click="openInspect(activeReturn.id)">
              质检确认入库
            </el-button>
            <el-button
              v-perm="'fulfillment:return'"
              type="danger"
              plain
              :loading="actionLock.isBusy(`ret-${activeReturn.id}`)"
              @click="transitionReturn(activeReturn.id, 'REJECTED', '确认驳回该退货申请？')"
            >
              驳回申请
            </el-button>
          </div>
          <div
            v-else-if="activeReturn.status === 'STORED'"
            style="margin-top: 16px; display: flex; gap: 8px; justify-content: flex-end; align-items: center"
          >
            <el-alert
              type="success"
              :closable="false"
              show-icon
              title="实物已质检入库，财务登记足额退款后可点击确认已退款关闭退货单。"
              style="flex: 1"
            />
            <el-button
              v-perm="'fulfillment:return'"
              type="primary"
              :loading="actionLock.isBusy(`ret-${activeReturn.id}`)"
              @click="transitionReturn(activeReturn.id, 'REFUNDED', '确认该退货单已在财务模块足额退款并关闭？')"
            >
              确认已退款
            </el-button>
          </div>
          <div
            v-else-if="activeReturn.status === 'APPLY' && activeReturnRefundOnly"
            style="margin-top: 16px; display: flex; gap: 8px; justify-content: flex-end"
          >
            <el-alert
              type="info"
              :closable="false"
              show-icon
              title="仅退款不退货：无实物签收/质检入库环节，财务登记足额退款后在此确认关闭。"
              style="flex: 1"
            />
            <el-button
              v-perm="'fulfillment:return'"
              type="danger"
              plain
              :loading="actionLock.isBusy(`ret-${activeReturn.id}`)"
              @click="transitionReturn(activeReturn.id, 'REJECTED', '确认驳回该退货申请？')"
            >
              驳回申请
            </el-button>
            <el-button
              v-perm="'fulfillment:return'"
              type="primary"
              :loading="actionLock.isBusy(`ret-${activeReturn.id}`)"
              @click="transitionReturn(activeReturn.id, 'REFUNDED', '确认该退货单已在财务模块足额退款并关闭？')"
            >
              确认已退款
            </el-button>
          </div>
        </template>
      </div>
    </el-drawer>

    <ReturnInspectDialog v-model="inspectVisible" :return-id="inspectReturnId" @success="onInspected" />

    <LogisticsTraceDrawer
      v-model="traceDrawerVisible"
      :delivery-id="activeTraceDeliveryId"
      @refreshed="onTraceMutated"
      @signed="onTraceMutated"
    />

    <DeliveryTrackingDialog
      v-model="trackingDialogVisible"
      :delivery="trackingDialogTarget"
      @success="onTrackingUpdated"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { orderApi } from "@/api/order";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import DeliveryItemsTable from "@/components/DeliveryItemsTable.vue";
import DeliveryTrackingDialog, {
  type DeliveryTrackingTarget,
} from "@/components/DeliveryTrackingDialog.vue";
import LogisticsTraceDrawer from "@/components/LogisticsTraceDrawer.vue";
import { useActionLock } from "@/composables/useActionLock";
import { useDebouncedFn, useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { DeliveryNote, OrderInfo, SalesReturnNote } from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import { rethrowUnexpectedError } from "@/utils/contract";
import {
  DELIVERY_STATUS_MAP,
  formatDateTime,
  formatMoney,
  getLogisticsTransitStateMeta,
  LOGISTICS_COMPANY_OPTIONS,
  QUALITY_STATUS_MAP,
  RETURN_STATUS_MAP,
  RETURN_TYPE_MAP,
} from "@/utils/format";
import { formatQtyNumber } from "@/utils/unit";
import ReturnInspectDialog from "./ReturnInspectDialog.vue";

interface ReturnLineDraft {
  order_item_id: number;
  label: string;
  unit: string;
  order_qty: number;
  shipped_qty: number;
  remaining_qty: number;
  selected: boolean;
  return_type: 1 | 2;
  return_qty: number;
}

const appStore = useAppStore();
const authStore = useAuthStore();
const deliveryLoader = useLatestAsync();
const returnLoader = useLatestAsync();
const orderSearchLoader = useLatestAsync();
const orderDetailLoader = useLatestAsync();
const detailDrawerLoader = useLatestAsync();
const actionLock = useActionLock();

const activeTab = ref<"deliveries" | "returns">("deliveries");
const loadedTabs = reactive({ deliveries: false, returns: false });
const isCompactViewport = ref(typeof window !== "undefined" ? window.innerWidth <= 900 : false);

const canInspectReturn = computed(
  () =>
    authStore.hasPerm("fulfillment:return") &&
    authStore.hasAnyPerm(["fulfillment:ship", "inventory:write"]),
);

const canEditTracking = (row: DeliveryNote) =>
  authStore.hasPerm("fulfillment:ship") && row.order_status !== "CANCELLED";

const traceDrawerVisible = ref(false);
const activeTraceDeliveryId = ref<number | null>(null);
const trackingDialogVisible = ref(false);
const trackingDialogTarget = ref<DeliveryTrackingTarget | null>(null);

function openTraceDrawer(deliveryId: number) {
  activeTraceDeliveryId.value = deliveryId;
  traceDrawerVisible.value = true;
}

function openTrackingDialog(row: DeliveryNote) {
  trackingDialogTarget.value = {
    id: row.id,
    delivery_no: row.delivery_no,
    logistics_company: row.logistics_company,
    tracking_no: row.tracking_no,
  };
  trackingDialogVisible.value = true;
}

async function onTrackingUpdated(updated: DeliveryNote) {
  await loadDeliveries();
  if (deliveryDetailDrawer.value && activeDelivery.value?.id === updated.id) {
    await openDeliveryDetail(updated.id);
  }
}

async function onTraceMutated() {
  await loadDeliveries();
  if (
    deliveryDetailDrawer.value &&
    activeDelivery.value &&
    activeDelivery.value.id === activeTraceDeliveryId.value
  ) {
    await openDeliveryDetail(activeDelivery.value.id);
  }
}

const deliveryLoading = ref(false);
const deliveryKeyword = ref("");
const deliveryStatusFilter = ref("");
const deliveryPage = ref(1);
const deliveryPageSize = ref(20);
const deliveryTotal = ref(0);
const deliveries = ref<DeliveryNote[]>([]);

const returnLoading = ref(false);
const returnKeyword = ref("");
const returnStatusFilter = ref("");
const returnPage = ref(1);
const returnPageSize = ref(20);
const returnTotal = ref(0);
const returns = ref<SalesReturnNote[]>([]);

const orderOptions = ref<OrderInfo[]>([]);
const returnDialog = ref(false);
const returnFormRef = ref<FormInstance>();
const submittingReturn = ref(false);
const searchingOrders = ref(false);
const loadingOrderItems = ref(false);
const returnLineDrafts = ref<ReturnLineDraft[]>([]);

const returnForm = reactive({
  order_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  logistics_company: "",
  tracking_no: "",
  return_reason: "",
});
const returnRules: FormRules = {
  order_id: [{ required: true, message: "请选择原订单", trigger: "change" }],
};

const hasSelectedPhysicalReturn = computed(() =>
  returnLineDrafts.value.some((d) => d.selected && d.return_type === 1),
);

const deliveryDetailDrawer = ref(false);
const deliveryDetailLoading = ref(false);
const activeDelivery = ref<DeliveryNote | null>(null);

const returnDetailDrawer = ref(false);
const returnDetailLoading = ref(false);
const activeReturn = ref<SalesReturnNote | null>(null);
const activeReturnRefundOnly = computed(
  () =>
    Boolean(activeReturn.value?.is_refund_only) ||
    (Boolean(activeReturn.value?.items?.length) &&
      activeReturn.value!.items!.every((it) => Number(it.return_type) === 2)),
);

function returnItemUnit(returnItemId: number): string {
  const item = activeReturn.value?.items?.find((x) => x.id === returnItemId);
  return item?.unit || "";
}

function returnItemBaseUnit(returnItemId: number): string {
  const item = activeReturn.value?.items?.find((x) => x.id === returnItemId);
  if (!item?.sku_id) return item?.unit || "";
  return appStore.skuMap.get(item.sku_id)?.base_unit || item.unit || "";
}

async function openDeliveryDetail(id: number) {
  deliveryDetailDrawer.value = true;
  deliveryDetailLoading.value = true;
  activeDelivery.value = null;
  const { seq, signal } = detailDrawerLoader.next();
  try {
    const res = await fulfillmentApi.getDelivery(id, { signal });
    if (!detailDrawerLoader.isLatest(seq)) return;
    activeDelivery.value = res;
  } catch {
    if (detailDrawerLoader.isLatest(seq)) deliveryDetailDrawer.value = false;
  } finally {
    if (detailDrawerLoader.isLatest(seq)) deliveryDetailLoading.value = false;
  }
}

async function openReturnDetail(id: number) {
  returnDetailDrawer.value = true;
  returnDetailLoading.value = true;
  activeReturn.value = null;
  const { seq, signal } = detailDrawerLoader.next();
  try {
    const res = await fulfillmentApi.getReturn(id, { signal });
    if (!detailDrawerLoader.isLatest(seq)) return;
    activeReturn.value = res;
  } catch {
    if (detailDrawerLoader.isLatest(seq)) returnDetailDrawer.value = false;
  } finally {
    if (detailDrawerLoader.isLatest(seq)) returnDetailLoading.value = false;
  }
}

async function loadOrderOptions(keyword?: string) {
  searchingOrders.value = true;
  const { seq, signal } = orderSearchLoader.next();
  try {
    const res = await orderApi.list(
      { page: 1, page_size: 50, keyword: keyword?.trim() || undefined },
      { silent: true, signal },
    );
    if (!orderSearchLoader.isLatest(seq)) return;
    orderOptions.value = res.items.filter((o) => o.order_status !== "CANCELLED");
  } catch {
    // Aborted or ignored
  } finally {
    if (orderSearchLoader.isLatest(seq)) searchingOrders.value = false;
  }
}

const debouncedOrderSearch = useDebouncedFn((q: string) => {
  loadOrderOptions(q);
}, 260);

function searchOrdersForReturn(query: string) {
  debouncedOrderSearch.trigger(query);
}

async function openReturnDialog() {
  returnLineDrafts.value = [];
  returnForm.order_id = undefined;
  returnForm.warehouse_id = undefined;
  returnForm.logistics_company = "";
  returnForm.tracking_no = "";
  returnForm.return_reason = "";
  returnDialog.value = true;
  loadOrderOptions();
}

async function onReturnOrderChange(orderId: number | undefined) {
  orderDetailLoader.cancel();
  returnLineDrafts.value = [];
  if (!orderId) return;
  loadingOrderItems.value = true;
  const { seq, signal } = orderDetailLoader.next();
  try {
    const detail = await orderApi.get(orderId, { signal });
    if (!orderDetailLoader.isLatest(seq)) return;
    const items = detail.items || [];
    returnLineDrafts.value = items.map((it) => {
      const orderQty = Number(it.quantity || 0);
      const shippedQty = Number(it.shipped_qty ?? 0);
      const remainingQty = Number(it.remaining_qty ?? Math.max(orderQty - shippedQty, 0));
      const defaultType: 1 | 2 = shippedQty > 0 ? 1 : 2;
      return {
        order_item_id: it.id,
        label: `${it.product_name || appStore.skuLabel(it.sku_id)}${it.package_size ? ` (${it.package_size})` : ""}`,
        unit: it.unit || it.base_unit || "",
        order_qty: orderQty,
        shipped_qty: shippedQty,
        remaining_qty: remainingQty,
        selected: items.length === 1,
        return_type: defaultType,
        return_qty: defaultType === 1 ? shippedQty : Math.max(remainingQty || orderQty, 0.0001),
      };
    });
  } catch {
    // Handled by interceptor
  } finally {
    if (orderDetailLoader.isLatest(seq)) loadingOrderItems.value = false;
  }
}

function onDraftReturnTypeChange(row: ReturnLineDraft) {
  if (row.return_type === 1) {
    if (row.shipped_qty <= 0) {
      ElMessage.warning("该商品尚未发货，请使用「仅退款（不退实物）」");
      row.return_type = 2;
      return;
    }
    row.return_qty = Math.min(row.return_qty || row.shipped_qty, row.shipped_qty);
  } else {
    row.return_qty = Math.min(row.return_qty || row.order_qty, row.order_qty);
  }
}

const inspectVisible = ref(false);
const inspectReturnId = ref<number | null>(null);

function openInspect(id: number) {
  inspectReturnId.value = id;
  inspectVisible.value = true;
}

async function onInspected(id: number) {
  await loadReturns();
  if (returnDetailDrawer.value && activeReturn.value?.id === id) {
    await openReturnDetail(id);
  }
}

async function loadDeliveries() {
  deliveryLoading.value = true;
  const { seq, signal } = deliveryLoader.next();
  try {
    const d = await fulfillmentApi.listDeliveries(
      {
        page: deliveryPage.value,
        page_size: deliveryPageSize.value,
        keyword: deliveryKeyword.value.trim() || undefined,
        status: deliveryStatusFilter.value || undefined,
      },
      { signal },
    );
    if (!deliveryLoader.isLatest(seq)) return;
    deliveries.value = d.items;
    deliveryTotal.value = d.pagination.total;
    loadedTabs.deliveries = true;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (deliveryLoader.isLatest(seq)) deliveryLoading.value = false;
  }
}

async function loadReturns() {
  returnLoading.value = true;
  const { seq, signal } = returnLoader.next();
  try {
    const r = await fulfillmentApi.listReturns(
      {
        page: returnPage.value,
        page_size: returnPageSize.value,
        keyword: returnKeyword.value.trim() || undefined,
        status: returnStatusFilter.value || undefined,
      },
      { signal },
    );
    if (!returnLoader.isLatest(seq)) return;
    returns.value = r.items;
    returnTotal.value = r.pagination.total;
    loadedTabs.returns = true;
  } catch {
    // Handled by interceptor or aborted
  } finally {
    if (returnLoader.isLatest(seq)) returnLoading.value = false;
  }
}

function onTabChange(name: string | number) {
  if (name === "returns" && !loadedTabs.returns) {
    loadReturns();
  } else if (name === "deliveries" && !loadedTabs.deliveries) {
    loadDeliveries();
  }
}

function searchDeliveries() {
  deliveryPage.value = 1;
  loadDeliveries();
}

function searchReturns() {
  returnPage.value = 1;
  loadReturns();
}

async function signDelivery(row: DeliveryNote) {
  await actionLock.runLocked(`sign-${row.id}`, async () => {
    if (!(await confirmAction(`确认发货单 ${row.delivery_no} 已由客户签收？`, "确认签收"))) {
      return;
    }
    try {
      await fulfillmentApi.signDelivery(row.id);
      ElMessage.success("发货单已签收");
      await loadDeliveries();
      if (deliveryDetailDrawer.value && activeDelivery.value?.id === row.id) {
        await openDeliveryDetail(row.id);
      }
    } catch (err) {
      rethrowUnexpectedError(err);
    }
  });
}

async function submitReturn() {
  const valid = await returnFormRef.value?.validate().catch(() => false);
  if (!valid || !returnForm.order_id) return;

  const picked = returnLineDrafts.value.filter((d) => d.selected);
  if (!picked.length) {
    ElMessage.warning("请至少勾选一条需要退货的商品明细");
    return;
  }
  for (const row of picked) {
    if (!row.return_qty || row.return_qty <= 0) {
      ElMessage.warning(`「${row.label}」退货数量必须大于 0`);
      return;
    }
    if (row.return_type === 1 && row.shipped_qty <= 0) {
      ElMessage.warning(`「${row.label}」尚未发货，不可发起实物退货，请改为仅退款`);
      return;
    }
    if (row.return_type === 1 && row.return_qty > row.shipped_qty + 1e-6) {
      ElMessage.warning(`「${row.label}」实物退货数量不能超过已发数量 ${formatQtyNumber(row.shipped_qty)}`);
      return;
    }
  }

  submittingReturn.value = true;
  try {
    await fulfillmentApi.createReturn({
      order_id: returnForm.order_id,
      warehouse_id: hasSelectedPhysicalReturn.value ? returnForm.warehouse_id || 0 : 0,
      logistics_company: hasSelectedPhysicalReturn.value ? returnForm.logistics_company.trim() : "",
      tracking_no: hasSelectedPhysicalReturn.value ? returnForm.tracking_no.trim() : "",
      return_reason: returnForm.return_reason.trim(),
      items: picked.map((row) => ({
        order_item_id: row.order_item_id,
        return_qty: row.return_qty,
        return_type: row.return_type,
      })),
    });
    returnDialog.value = false;
    ElMessage.success(
      hasSelectedPhysicalReturn.value
        ? "退货申请已提交（待仓库签收与质检入库）"
        : "仅退款申请已提交",
    );
    await loadReturns();
  } catch {
    // Handled by interceptor
  } finally {
    submittingReturn.value = false;
  }
}

async function transitionReturn(id: number, targetStatus: string, confirmText: string) {
  await actionLock.runLocked(`ret-${id}`, async () => {
    if (!(await confirmAction(confirmText, "退货流程确认"))) return;
    try {
      const updated = (await fulfillmentApi.updateReturnStatus(id, targetStatus)) as SalesReturnNote & {
        credit_memo?: { refund_no: string; refund_amount: string };
      };
      const labelMap: Record<string, string> = {
        RECEIVED: "已确认签收",
        STORED: updated?.credit_memo
          ? `质检入库完成，已自动生成月结应收冲减 ${updated.credit_memo.refund_no}（¥${updated.credit_memo.refund_amount}）`
          : "质检通过并已入库回补库存",
        REFUNDED: "退货单已确认退款关闭",
        REJECTED: "退货申请已驳回",
      };
      ElMessage.success(labelMap[targetStatus] || "状态已更新");
      await loadReturns();
      if (returnDetailDrawer.value && activeReturn.value?.id === id) {
        await openReturnDetail(id);
      }
    } catch {
      // Handled by interceptor
    }
  });
}

function syncCompactViewport() {
  isCompactViewport.value = typeof window !== "undefined" ? window.innerWidth <= 900 : false;
}

onMounted(() => {
  window.addEventListener("resize", syncCompactViewport);
  loadDeliveries();
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", syncCompactViewport);
});
</script>

<style scoped>
.route-empty-text {
  color: var(--xc-text-muted);
  font-size: 12px;
}

.route-upload-hint {
  padding: 2px 6px;
  border: 1px dashed var(--xc-border);
  border-radius: 4px;
  background: transparent;
  color: var(--xc-text-muted);
  font-size: 12px;
  line-height: 1.4;
  cursor: pointer;
}

.route-upload-hint:hover {
  border-color: var(--xc-primary);
  color: var(--xc-primary);
}

.delivery-route-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  min-width: 0;
  padding: 2px 4px;
  border: 1px solid transparent;
  border-radius: 4px;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.delivery-route-cell:hover {
  background: var(--xc-surface-muted);
  border-color: var(--xc-border);
}

.delivery-route-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 8px;
}

.delivery-sign-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 6px;
  border: 1px solid color-mix(in srgb, var(--xc-positive) 45%, transparent);
  border-radius: 4px;
  background: color-mix(in srgb, var(--xc-positive) 14%, transparent);
  color: var(--xc-positive);
  font-size: 11px;
  font-weight: 500;
  line-height: 1.45;
  white-space: nowrap;
}

.delivery-route-context {
  width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--xc-text-secondary);
  font-size: 11.5px;
  line-height: 1.45;
}

.delivery-route-context.is-empty {
  color: var(--xc-text-muted);
}

.drawer-route-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 16px;
  margin-bottom: 16px;
  border: 1px solid var(--xc-border);
  border-radius: 8px;
  background: var(--xc-surface-muted);
}

.drawer-route-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
}

.drawer-route-status {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.drawer-route-title {
  color: var(--xc-text);
  font-size: 13px;
  font-weight: 600;
}

.drawer-route-actions {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.drawer-route-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.drawer-route-context {
  color: var(--xc-text);
  font-size: 13px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.drawer-route-context.is-empty {
  color: var(--xc-text-muted);
}

.drawer-route-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  color: var(--xc-text-muted);
  font-size: 12px;
}

.drawer-route-error {
  color: var(--xc-warning);
  font-size: 12px;
}

.drawer-route-empty {
  color: var(--xc-text-muted);
  font-size: 12.5px;
}
</style>
