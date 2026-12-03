<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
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
              <el-option label="待发货" value="PENDING" />
              <el-option label="已发货" value="SHIPPED" />
              <el-option label="已签收" value="SIGNED" />
            </el-select>
            <el-button type="primary" @click="searchDeliveries">查询</el-button>
          </div>
        </div>
        <el-table :data="deliveries" v-loading="deliveryLoading" stripe size="small" empty-text="暂无发货单">
          <el-table-column prop="delivery_no" label="发货单号" min-width="150" class-name="mono" />
          <el-table-column label="关联订单" min-width="145" class-name="mono">
            <template #default="{ row }">{{ row.order_no || `#${row.order_id}` }}</template>
          </el-table-column>
          <el-table-column label="客户" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column label="发货方式" width="100">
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
          <el-table-column label="物流成本" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.shipping_cost) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="85">
            <template #default="{ row }">
              <el-tag :type="DELIVERY_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ DELIVERY_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="135" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openDeliveryDetail(row.id)">详情</el-button>
              <el-button v-if="row.status !== 'SIGNED'" v-perm="'fulfillment:ship'" link type="success" size="small" @click="signDelivery(row.id)">
                确认签收
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="deliveryPage"
            :page-size="20"
            :total="deliveryTotal"
            layout="total, prev, pager, next"
            @current-change="loadDeliveries"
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
              <el-option label="申请中" value="APPLY" />
              <el-option label="已签收" value="RECEIVED" />
              <el-option label="已入库" value="STORED" />
              <el-option label="已退款" value="REFUNDED" />
              <el-option label="已拒绝" value="REJECTED" />
            </el-select>
            <el-button type="primary" @click="searchReturns">查询</el-button>
          </div>
          <el-button v-perm="'fulfillment:return'" type="primary" @click="openReturnDialog">登记退货入库</el-button>
        </div>
        <el-table :data="returns" v-loading="returnLoading" stripe size="small" empty-text="暂无退货单">
          <el-table-column prop="return_no" label="退货单号" min-width="155" class-name="mono" />
          <el-table-column label="关联订单" min-width="160" class-name="mono" show-overflow-tooltip>
            <template #default="{ row }">{{ row.order_no || orderNoLabel(row.order_id) }}</template>
          </el-table-column>
          <el-table-column label="客户" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column prop="return_reason" label="退货原因" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">{{ row.return_reason || "-" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="RETURN_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ RETURN_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="申请时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="90" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openReturnDetail(row.id)">详情</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="returnPage"
            :page-size="20"
            :total="returnTotal"
            layout="total, prev, pager, next"
            @current-change="loadReturns"
          />
        </div>
      </el-tab-pane>

      <!-- Samples -->
      <el-tab-pane label="客户打样管理" name="samples">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="sampleKeyword"
              placeholder="搜索打样单号 / 快递单号"
              clearable
              style="width: 220px"
              @keyup.enter="searchSamples"
            />
            <el-select
              v-model="sampleStatusFilter"
              placeholder="全部状态"
              clearable
              style="width: 130px"
              @change="searchSamples"
            >
              <el-option label="待处理" value="INIT" />
              <el-option label="制作中" value="PROCESSING" />
              <el-option label="已寄出" value="SHIPPED" />
              <el-option label="已完成" value="FINISHED" />
              <el-option label="已取消" value="CANCELLED" />
            </el-select>
            <el-button type="primary" @click="searchSamples">查询</el-button>
          </div>
          <el-button v-perm="'fulfillment:sample'" type="primary" @click="openSampleDialog">新建打样申请</el-button>
        </div>
        <el-table :data="samples" v-loading="sampleLoading" stripe size="small" empty-text="暂无打样申请">
          <el-table-column prop="sample_no" label="打样单号" min-width="155" class-name="mono" />
          <el-table-column label="客户" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column label="店铺" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.shopName(row.shop_id, row.shop_name) }}</template>
          </el-table-column>
          <el-table-column label="打样品项" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag size="small" type="info" style="margin-right: 6px">
                {{ row.items?.length || row.item_count || 0 }} 品
              </el-tag>
              <span>{{ formatSampleItemsSummary(row.items) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="tracking_no" label="快递单号" width="140" class-name="mono" />
          <el-table-column label="样品费" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.sample_fee) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="SAMPLE_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ SAMPLE_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="180" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openSampleDetail(row.id)">详情</el-button>
              <el-button v-if="row.status === 'INIT'" v-perm="'fulfillment:sample'" link type="primary" size="small" @click="setSampleStatus(row.id, 'SHIPPED')">寄出</el-button>
              <el-button v-if="row.status === 'SHIPPED'" v-perm="'fulfillment:sample'" link type="success" size="small" @click="setSampleStatus(row.id, 'FINISHED')">完成</el-button>
              <el-button
                v-if="['INIT', 'PROCESSING', 'SHIPPED'].includes(row.status)"
                v-perm="'fulfillment:sample'"
                link
                type="danger"
                size="small"
                @click="cancelSample(row)"
              >
                取消
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="samplePage"
            :page-size="20"
            :total="sampleTotal"
            layout="total, prev, pager, next"
            @current-change="loadSamples"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- Return Dialog -->
    <el-dialog v-model="returnDialog" title="登记销售退货与质检分流" width="560px">
      <el-form :model="returnForm" label-width="105px">
        <el-form-item label="选择原订单" required>
          <el-select
            v-model="returnForm.order_id"
            filterable
            placeholder="搜索订单号或客户选择原订单"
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
          <el-select
            v-model="returnForm.order_item_id"
            :loading="loadingOrderItems"
            :disabled="!returnForm.order_id"
            placeholder="请先选择原订单，再勾选退货商品"
            style="width: 100%"
            @change="onReturnItemChange"
          >
            <el-option
              v-for="it in returnOrderItems"
              :key="it.id"
              :label="`${it.product_name || appStore.skuLabel(it.sku_id)}${it.package_size ? ` (${it.package_size})` : ''} · 下单 ${formatQty(it.quantity)} / 已发 ${formatQty(it.shipped_qty ?? it.quantity)}`"
              :value="it.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="入库仓库">
          <el-select
            v-model="returnForm.warehouse_id"
            clearable
            placeholder="留空按原发货批次"
            style="width: 100%"
          >
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="退货数量" required>
          <el-input-number v-model="returnForm.return_qty" :min="0.01" :precision="4" style="width: 100%" />
        </el-form-item>
        <el-form-item label="质检处理结果">
          <el-select v-model="returnForm.quality_status" style="width: 100%">
            <el-option label="良品回原批次库（恢复可售）" :value="1" />
            <el-option label="次品锁定隔离库（不可售）" :value="2" />
            <el-option label="报损销毁（仅留审计记录）" :value="3" />
          </el-select>
        </el-form-item>
        <el-form-item label="退货原因">
          <el-input v-model="returnForm.return_reason" placeholder="选填，如包装破损、规格不符等" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="returnDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingReturn" @click="submitReturn">提交退货</el-button>
      </template>
    </el-dialog>

    <!-- Sample Dialog (Multi-Item) -->
    <el-dialog v-model="sampleDialog" title="新建客户打样申请（支持多品打样）" width="780px">
      <el-form :model="sampleForm" label-width="90px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="来源店铺" required>
              <el-select v-model="sampleForm.shop_id" placeholder="请选择店铺" style="width: 100%">
                <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户" required>
              <el-select v-model="sampleForm.customer_id" placeholder="请选择客户" filterable style="width: 100%">
                <el-option v-for="c in appStore.customers" :key="c.id" :label="c.customer_name" :value="c.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="样品费合计">
              <div style="display: flex; align-items: baseline; gap: 8px; line-height: 32px">
                <strong style="font-size: 16px; color: var(--xc-primary)">{{ formatMoney(sampleTotalFee) }}</strong>
                <span style="font-size: 12px; color: var(--xc-text-muted)">按各 SKU 样品费自动汇总，最小 0 元</span>
              </div>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="出库仓库">
              <el-select v-model="sampleForm.warehouse_id" placeholder="寄出需选择仓库以扣减库存" clearable style="width: 100%">
                <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="快递单号">
              <el-input v-model="sampleForm.tracking_no" placeholder="选填，填写后自动记为已寄出并扣减库存" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="备注">
          <el-input v-model="sampleForm.remark" placeholder="选填，如包装要求、寄样说明" />
        </el-form-item>

        <el-table :data="sampleForm.items" size="small" border style="margin-bottom: 10px">
          <el-table-column label="打样原料 (SKU)" min-width="260">
            <template #default="{ row }">
              <el-select
                v-model="row.sku_id"
                filterable
                placeholder="搜索选择原料 SKU"
                size="small"
                style="width: 100%"
              >
                <el-option
                  v-for="c in skuCatalog"
                  :key="c.sku_id"
                  :label="`${c.sku_code} · ${c.product_name} (${c.package_size})`"
                  :value="c.sku_id"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="样品数量" width="145">
            <template #default="{ row }">
              <el-input-number
                v-model="row.quantity"
                :min="0.0001"
                :step="0.1"
                :precision="4"
                size="small"
                controls-position="right"
                style="width: 120px"
              />
            </template>
          </el-table-column>
          <el-table-column label="样品费 (¥)" width="145">
            <template #default="{ row }">
              <el-input-number
                v-model="row.sample_fee"
                :min="0"
                :step="10"
                :precision="2"
                :value-on-clear="0"
                size="small"
                controls-position="right"
                placeholder="≥ 0"
                style="width: 120px"
              />
            </template>
          </el-table-column>
          <el-table-column width="55" align="center">
            <template #default="{ $index }">
              <el-button
                v-if="sampleForm.items.length > 1"
                link
                type="danger"
                size="small"
                @click="sampleForm.items.splice($index, 1)"
              >
                删
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button size="small" @click="addSampleLine">+ 添加打样品</el-button>
          <span style="font-size: 12px; color: var(--xc-text-muted)">
            当前共 {{ sampleForm.items.length }} 个打样品项 · 样品费合计 {{ formatMoney(sampleTotalFee) }}
          </span>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="sampleDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingSample" @click="submitSample">创建打样单</el-button>
      </template>
    </el-dialog>

    <!-- Delivery Detail Drawer -->
    <el-drawer v-model="deliveryDetailDrawer" :title="`发货单详情 - ${activeDelivery?.delivery_no || ''}`" size="720px">
      <div v-if="activeDelivery">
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
          <el-descriptions-item label="快递单号">{{ activeDelivery.tracking_no || "-" }}</el-descriptions-item>
          <el-descriptions-item label="物流成本">{{ formatMoney(activeDelivery.shipping_cost) }}</el-descriptions-item>
          <el-descriptions-item label="发货时间">{{ formatDateTime(activeDelivery.ship_time) }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            {{ DELIVERY_STATUS_MAP[activeDelivery.status]?.label || activeDelivery.status }}
          </el-descriptions-item>
          <el-descriptions-item label="备注">{{ activeDelivery.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>本批发货商品明细（共 {{ activeDelivery.items?.length || 0 }} 品）</h4>
        <el-table :data="activeDelivery.items || []" size="small" stripe border>
          <el-table-column label="原料 / SKU" min-width="180">
            <template #default="{ row }">
              <strong>{{ row.product_name || `SKU #${row.sku_id}` }}</strong>
              <div style="font-size: 11px; color: var(--xc-text-muted)">{{ row.sku_code || "-" }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="package_size" label="规格" width="95">
            <template #default="{ row }">{{ row.package_size || "-" }}</template>
          </el-table-column>
          <el-table-column label="本批数量" width="100" align="right">
            <template #default="{ row }">{{ formatQty(row.quantity) }}{{ row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column :label="activeDelivery.delivery_type === 'DROP_SHIP' ? '代发单价' : '扣减批次'" min-width="135">
            <template #default="{ row }">
              <span v-if="activeDelivery.delivery_type === 'DROP_SHIP'">{{ formatMoney(row.drop_ship_cost_price) }}</span>
              <span v-else class="mono">{{ row.batch_nos || "-" }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="明细说明" min-width="130">
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>

    <!-- Sample Detail Drawer -->
    <el-drawer v-model="sampleDetailDrawer" :title="`打样单详情 - ${activeSample?.sample_no || ''}`" size="680px">
      <div v-if="activeSample">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="打样单号">{{ activeSample.sample_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            {{ SAMPLE_STATUS_MAP[activeSample.status]?.label || activeSample.status }}
          </el-descriptions-item>
          <el-descriptions-item label="客户">
            {{ appStore.customerName(activeSample.customer_id, activeSample.customer_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="来源店铺">
            {{ appStore.shopName(activeSample.shop_id, activeSample.shop_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="样品费合计">{{ formatMoney(activeSample.sample_fee) }}</el-descriptions-item>
          <el-descriptions-item label="快递单号">{{ activeSample.tracking_no || "-" }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(activeSample.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="备注">{{ activeSample.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>打样品明细（共 {{ activeSample.items?.length || 0 }} 品）</h4>
        <el-table :data="activeSample.items || []" size="small" stripe>
          <el-table-column prop="sku_code" label="SKU 编码" min-width="115" class-name="mono">
            <template #default="{ row }">{{ row.sku_code || `SKU #${row.sku_id}` }}</template>
          </el-table-column>
          <el-table-column prop="product_name" label="原料名称" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.product_name || "-" }}</template>
          </el-table-column>
          <el-table-column prop="package_size" label="规格" width="95">
            <template #default="{ row }">{{ row.package_size || "-" }}</template>
          </el-table-column>
          <el-table-column label="打样数量" width="105" align="right">
            <template #default="{ row }">{{ formatQty(row.quantity) }} {{ row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column label="样品费" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.sample_fee) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>

    <!-- Return Detail Drawer -->
    <el-drawer v-model="returnDetailDrawer" :title="`退货单详情 - ${activeReturn?.return_no || ''}`" size="660px">
      <div v-if="activeReturn">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="退货单号">{{ activeReturn.return_no }}</el-descriptions-item>
          <el-descriptions-item label="关联订单">{{ activeReturn.order_no || orderNoLabel(activeReturn.order_id) }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ appStore.customerName(activeReturn.customer_id, activeReturn.customer_name) }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="RETURN_STATUS_MAP[activeReturn.status]?.type || 'info'" size="small">
              {{ RETURN_STATUS_MAP[activeReturn.status]?.label || activeReturn.status }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="入库仓库">{{ appStore.warehouseName(activeReturn.warehouse_id) }}</el-descriptions-item>
          <el-descriptions-item label="申请时间">{{ formatDateTime(activeReturn.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="退货原因" :span="2">{{ activeReturn.return_reason || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>退货明细（共 {{ activeReturn.items?.length || 0 }} 条）</h4>
        <el-table :data="activeReturn.items || []" size="small" stripe border>
          <el-table-column prop="order_item_id" label="原订单明细ID" width="115" />
          <el-table-column prop="return_qty" label="申请退货量" width="105" align="right">
            <template #default="{ row }">{{ formatQty(row.return_qty) }}</template>
          </el-table-column>
          <el-table-column prop="actual_qty" label="实际回库量" width="105" align="right">
            <template #default="{ row }">{{ formatQty(row.actual_qty) }}</template>
          </el-table-column>
          <el-table-column label="质检处理结果" min-width="150">
            <template #default="{ row }">
              <el-tag :type="QUALITY_STATUS_MAP[row.quality_status]?.type || 'info'" size="small">
                {{ QUALITY_STATUS_MAP[row.quality_status]?.label || row.quality_status }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { orderApi } from "@/api/order";
import { productApi } from "@/api/product";
import { useAppStore } from "@/stores/app";
import { confirmAction } from "@/utils/confirm";
import type {
  DeliveryNote,
  OrderInfo,
  OrderItem,
  SalesReturnNote,
  SampleItem,
  SampleOrder,
  SkuCostItem,
} from "@/types/api";
import {
  DELIVERY_STATUS_MAP,
  formatDateTime,
  formatMoney,
  QUALITY_STATUS_MAP,
  RETURN_STATUS_MAP,
  SAMPLE_STATUS_MAP,
} from "@/utils/format";

interface SampleItemDraft {
  sku_id: number | undefined;
  quantity: number;
  sample_fee: number;
}

const appStore = useAppStore();
const activeTab = ref("deliveries");

const orderOptions = ref<OrderInfo[]>([]);
const orderMap = computed(() => {
  const m = new Map<number, OrderInfo>();
  orderOptions.value.forEach((o) => m.set(o.id, o));
  return m;
});

function orderNoLabel(orderId: number): string {
  return orderMap.value.get(orderId)?.order_no || `订单 #${orderId}`;
}

const deliveryLoading = ref(false);
const deliveryKeyword = ref("");
const deliveryStatusFilter = ref("");
const deliveryPage = ref(1);
const deliveryTotal = ref(0);
const deliveries = ref<DeliveryNote[]>([]);

const returnLoading = ref(false);
const returnKeyword = ref("");
const returnStatusFilter = ref("");
const returnPage = ref(1);
const returnTotal = ref(0);
const returns = ref<SalesReturnNote[]>([]);

const sampleLoading = ref(false);
const sampleKeyword = ref("");
const sampleStatusFilter = ref("");
const samplePage = ref(1);
const sampleTotal = ref(0);
const samples = ref<SampleOrder[]>([]);
const skuCatalog = ref<SkuCostItem[]>([]);

const returnDialog = ref(false);
const submittingReturn = ref(false);
const loadingOrderItems = ref(false);
const returnOrderItems = ref<OrderItem[]>([]);
const returnDetailDrawer = ref(false);
const activeReturn = ref<SalesReturnNote | null>(null);
const returnForm = reactive({
  order_id: undefined as number | undefined,
  order_item_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  return_qty: 1,
  quality_status: 1,
  return_reason: "",
});

const sampleDialog = ref(false);
const submittingSample = ref(false);
const sampleDetailDrawer = ref(false);
const activeSample = ref<SampleOrder | null>(null);
const deliveryDetailDrawer = ref(false);
const activeDelivery = ref<DeliveryNote | null>(null);

function makeSampleLine(defaultSkuId?: number): SampleItemDraft {
  return { sku_id: defaultSkuId, quantity: 0.1, sample_fee: 0 };
}

const sampleForm = reactive({
  shop_id: undefined as number | undefined,
  customer_id: undefined as number | undefined,
  warehouse_id: undefined as number | undefined,
  tracking_no: "",
  remark: "",
  items: [makeSampleLine()] as SampleItemDraft[],
});

const sampleTotalFee = computed(() =>
  sampleForm.items.reduce((acc, it) => {
    const fee = Number(it.sample_fee ?? 0);
    return acc + (Number.isFinite(fee) && fee > 0 ? fee : 0);
  }, 0)
);

function formatQty(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0";
  return Number(num.toFixed(4)).toString();
}

function formatSampleItemsSummary(items?: SampleItem[]): string {
  if (!items || !items.length) return "-";
  return items
    .map((it) => {
      const label = it.product_name || it.sku_code || `SKU#${it.sku_id}`;
      const fee = Number(it.sample_fee ?? 0);
      const feeText = fee > 0 ? ` (${formatMoney(fee)})` : "";
      return `${label} × ${formatQty(it.quantity)}${it.base_unit || ""}${feeText}`;
    })
    .join("、");
}

function addSampleLine() {
  sampleForm.items.push(makeSampleLine());
}

async function openSampleDialog() {
  try {
    skuCatalog.value = await productApi.listSkuCostCatalog();
  } catch {
    return;
  }
  sampleForm.shop_id = appStore.shops[0]?.id;
  sampleForm.customer_id = undefined;
  sampleForm.warehouse_id = appStore.warehouses[0]?.id;
  sampleForm.tracking_no = "";
  sampleForm.remark = "";
  sampleForm.items = [makeSampleLine(skuCatalog.value[0]?.sku_id)];
  sampleDialog.value = true;
}

async function openDeliveryDetail(id: number) {
  try {
    activeDelivery.value = await fulfillmentApi.getDelivery(id);
    deliveryDetailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function openSampleDetail(id: number) {
  try {
    activeSample.value = await fulfillmentApi.getSample(id);
    sampleDetailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function loadOrderOptions() {
  const res = await orderApi.list({ page: 1, page_size: 100 }).catch(() => ({ items: [] as OrderInfo[] }));
  orderOptions.value = res.items;
}

async function openReturnDialog() {
  await loadOrderOptions();
  returnOrderItems.value = [];
  returnForm.order_id = undefined;
  returnForm.order_item_id = undefined;
  returnForm.warehouse_id = undefined;
  returnForm.return_qty = 1;
  returnForm.quality_status = 1;
  returnForm.return_reason = "";
  returnDialog.value = true;
}

async function onReturnOrderChange(orderId: number) {
  returnForm.order_item_id = undefined;
  returnOrderItems.value = [];
  if (!orderId) return;
  loadingOrderItems.value = true;
  try {
    const detail = await orderApi.get(orderId);
    returnOrderItems.value = detail.items || [];
    if (returnOrderItems.value.length === 1) {
      returnForm.order_item_id = returnOrderItems.value[0].id;
      onReturnItemChange(returnOrderItems.value[0].id);
    }
  } finally {
    loadingOrderItems.value = false;
  }
}

function onReturnItemChange(itemId: number) {
  const it = returnOrderItems.value.find((x) => x.id === itemId);
  if (!it) return;
  const shipped = Number(it.shipped_qty ?? it.quantity ?? 1);
  returnForm.return_qty = shipped > 0 ? shipped : Number(it.quantity || 1);
}

async function openReturnDetail(id: number) {
  try {
    activeReturn.value = await fulfillmentApi.getReturn(id);
    returnDetailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function loadDeliveries() {
  deliveryLoading.value = true;
  try {
    const d = await fulfillmentApi.listDeliveries({
      page: deliveryPage.value,
      page_size: 20,
      keyword: deliveryKeyword.value.trim() || undefined,
      status: deliveryStatusFilter.value || undefined,
    });
    deliveries.value = d.items;
    deliveryTotal.value = d.pagination.total;
  } finally {
    deliveryLoading.value = false;
  }
}

async function loadReturns() {
  returnLoading.value = true;
  try {
    const r = await fulfillmentApi.listReturns({
      page: returnPage.value,
      page_size: 20,
      keyword: returnKeyword.value.trim() || undefined,
      status: returnStatusFilter.value || undefined,
    });
    returns.value = r.items;
    returnTotal.value = r.pagination.total;
  } finally {
    returnLoading.value = false;
  }
}

async function loadSamples() {
  sampleLoading.value = true;
  try {
    const s = await fulfillmentApi.listSamples({
      page: samplePage.value,
      page_size: 20,
      keyword: sampleKeyword.value.trim() || undefined,
      status: sampleStatusFilter.value || undefined,
    });
    samples.value = s.items;
    sampleTotal.value = s.pagination.total;
  } finally {
    sampleLoading.value = false;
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
function searchSamples() {
  samplePage.value = 1;
  loadSamples();
}

async function loadAll() {
  await Promise.all([loadOrderOptions(), loadDeliveries(), loadReturns(), loadSamples()]);
}

async function signDelivery(id: number) {
  try {
    await fulfillmentApi.signDelivery(id);
    ElMessage.success("发货单已签收");
    await loadDeliveries();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function submitReturn() {
  if (!returnForm.order_id) {
    ElMessage.warning("请选择原订单");
    return;
  }
  if (!returnForm.order_item_id) {
    ElMessage.warning("请选择退货商品明细");
    return;
  }
  if (!returnForm.return_qty || returnForm.return_qty <= 0) {
    ElMessage.warning("退货数量必须大于 0");
    return;
  }
  submittingReturn.value = true;
  try {
    await fulfillmentApi.createReturn({
      order_id: returnForm.order_id,
      warehouse_id: returnForm.warehouse_id || 0,
      return_reason: returnForm.return_reason.trim(),
      items: [
        {
          order_item_id: returnForm.order_item_id,
          return_qty: returnForm.return_qty,
          return_type: 1,
          quality_status: returnForm.quality_status,
        },
      ],
    });
    returnDialog.value = false;
    ElMessage.success("退货入库已登记");
    await loadReturns();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    submittingReturn.value = false;
  }
}

async function submitSample() {
  if (!sampleForm.shop_id) {
    ElMessage.warning("请选择来源店铺");
    return;
  }
  if (!sampleForm.customer_id) {
    ElMessage.warning("请选择客户");
    return;
  }
  const validDrafts = sampleForm.items.filter((it) => it.sku_id && Number(it.quantity) > 0);
  if (!validDrafts.length) {
    ElMessage.warning("请至少添加一个有效的打样品项");
    return;
  }
  if (validDrafts.some((it) => Number(it.sample_fee ?? 0) < 0)) {
    ElMessage.warning("每个 SKU 样品费最小只能为 0 元，不能为负数");
    return;
  }
  if (sampleForm.tracking_no && !sampleForm.warehouse_id) {
    ElMessage.warning("填写快递单号即视为已寄出，请选择出库仓库以扣减库存");
    return;
  }
  const validItems = validDrafts.map((it) => ({
    sku_id: it.sku_id,
    quantity: it.quantity,
    sample_fee: Number(Number(it.sample_fee ?? 0).toFixed(2)),
  }));
  const totalFee = validItems.reduce((sum, it) => sum + it.sample_fee, 0);
  submittingSample.value = true;
  try {
    await fulfillmentApi.createSample({
      shop_id: sampleForm.shop_id,
      customer_id: sampleForm.customer_id,
      warehouse_id: sampleForm.warehouse_id,
      sample_fee: Number(totalFee.toFixed(2)),
      tracking_no: sampleForm.tracking_no,
      remark: sampleForm.remark,
      items: validItems,
    });
    sampleDialog.value = false;
    ElMessage.success(`打样单已创建（共 ${validItems.length} 个品）`);
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    submittingSample.value = false;
  }
}

async function cancelSample(row: SampleOrder) {
  const tip =
    row.status === "SHIPPED"
      ? "该打样单已寄出并扣减库存，取消后会把已扣库存退回原批次。确认取消？"
      : "确认取消该打样单？";
  if (!(await confirmAction(tip, "取消打样单"))) return;
  await setSampleStatus(row.id, "CANCELLED");
}

async function setSampleStatus(id: number, status: string) {
  try {
    await fulfillmentApi.updateSampleStatus(id, { status });
    ElMessage.success("打样状态已更新");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

onMounted(loadAll);
</script>
