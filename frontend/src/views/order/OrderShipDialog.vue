<template>
  <el-dialog
    :model-value="modelValue"
    :title="`订单发货 - ${shipOrderMeta?.order_no || ''}（整单 / 分批 / 多仓与代发混合拆包）`"
    width="980px"
    @update:model-value="emit('update:modelValue', $event)"
    @closed="onClosed"
  >
    <div v-loading="loadingDetail">
      <el-alert
        v-if="idem.conflictNotice.value"
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 10px"
        :title="idem.conflictNotice.value"
      />

      <el-alert
        v-if="unpaidRiskNotice"
        :type="unpaidRiskNotice.type"
        :closable="false"
        show-icon
        style="margin-bottom: 10px"
        :title="unpaidRiskNotice.title"
      />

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
            （{{
              dn.delivery_type === "DROP_SHIP"
                ? `代发 · ${appStore.supplierName(dn.supplier_id, dn.supplier_name)}`
                : `自仓 · ${appStore.warehouseName(dn.warehouse_id, dn.warehouse_name)}`
            }}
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
                <el-select
                  v-model="shipForm.warehouse_id"
                  placeholder="请选择启用中的出库仓库"
                  style="width: 100%"
                  @change="onShipWarehouseChange"
                >
                  <el-option v-for="w in appStore.activeWarehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
                </el-select>
              </el-form-item>
              <el-form-item v-else label="代发供应商" prop="supplier_id">
                <el-select v-model="shipForm.supplier_id" placeholder="请选择启用中的代发供应商" filterable style="width: 100%">
                  <el-option v-for="s in appStore.activeSuppliers" :key="s.id" :label="s.supplier_name" :value="s.id" />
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
                <el-input v-model="shipForm.tracking_no" maxlength="64" placeholder="选填，记录本批运单号" />
              </el-form-item>
            </el-col>
            <el-col :span="16">
              <el-form-item label="本批备注">
                <el-input v-model="shipForm.remark" maxlength="500" placeholder="选填，如：第一批先发部分现货" />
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
                      ? "所选仓库部分商品有货、部分暂缺（已排除过期批次）："
                      : "所选仓库暂无未过期可用现货，请切换其他仓库、改用供应商代发或先采购入库："
                  }}
                </span>
                <el-button v-if="hasAnyInStockInSelectedWh" type="primary" size="small" @click="fillAvailableOnly">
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
              <strong style="font-size: 13px">仓库实发商品明细（支持多行关联同一订单品及换规配货）</strong>
              <el-button size="small" type="primary" plain icon="Plus" @click="addShipCustomRow()">添加实发行</el-button>
              <el-button
                v-if="shipForm.delivery_type === 'SELF' && hasAnyInStockInSelectedWh"
                size="small"
                type="success"
                plain
                @click="fillAvailableOnly"
              >
                仅发现货
              </el-button>
              <el-button v-if="shipForm.ship_mode === 'PARTIAL'" size="small" plain @click="fillAllRemaining">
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
                <el-select v-model="row.order_item_id" size="small" style="width: 100%" @change="onShipRowOrderItemChange(row)">
                  <el-option
                    v-for="oi in shipOrderMeta?.items || []"
                    :key="oi.id"
                    :label="`${oi.product_name || `SKU#${oi.sku_id}`}（下单 ${formatQtyNumber(oi.quantity)}${oi.unit || oi.base_unit || ''}）`"
                    :value="oi.id"
                  />
                </el-select>
                <div style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
                  已发 {{ formatQtyNumber(row.shipped_qty) }} · 剩余 {{ formatQtyNumber(row.remaining_qty) }}{{ row.order_unit || row.base_unit }}
                </div>
              </template>
            </el-table-column>
            <el-table-column label="实发产品 / 规格" min-width="210">
              <template #default="{ row, $index }">
                <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                  <strong style="font-size: 12px">{{ row.product_name || `SKU #${row.sku_id}` }}</strong>
                  <el-tag v-if="row.sku_id !== row.order_sku_id" type="warning" size="small">换规/自定</el-tag>
                </div>
                <div style="font-size: 11px; color: var(--xc-text-muted); display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                  <span>{{ row.sku_code || "-" }} · {{ row.package_size || "-" }}</span>
                  <el-button link type="primary" size="small" @click="openShipSkuPicker($index)">更换产品/规格</el-button>
                </div>
                <div v-if="shipForm.delivery_type === 'SELF'" style="font-size: 11px; margin-top: 2px">
                  <span
                    v-if="hasWarehouseStockHint(shipForm.warehouse_id, row.sku_id)"
                    :style="{
                      color: isSingleLineStockShort(row) ? 'var(--xc-negative)' : 'var(--xc-positive)',
                      fontWeight: 600,
                    }"
                  >
                    本仓可用 {{ formatQtyNumber(getWarehouseAvailableQty(shipForm.warehouse_id, row.sku_id)) }}{{ row.base_unit }}
                  </span>
                  <span v-else style="color: var(--xc-text-muted)">
                    总可用 {{ formatQtyNumber(skuById(row.sku_id)?.available_qty ?? 0) }}{{ row.base_unit }}
                  </span>
                  <span
                    v-if="row.unit && row.base_unit && !isSameUnit(row.unit, row.base_unit)"
                    :style="{
                      color: convertShipRowToBase(row) === null ? 'var(--xc-negative)' : 'var(--xc-text-muted)',
                      marginLeft: '6px',
                    }"
                  >
                    <template v-if="convertShipRowToBase(row) !== null">
                      · 折合扣库 {{ formatQtyNumber(convertShipRowToBase(row)) }}{{ row.base_unit }}
                    </template>
                    <template v-else>· 单位与 {{ row.base_unit }} 无法换算</template>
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
                  allow-zero
                  :sku-meta="{ base_unit: row.base_unit, aux_unit: row.aux_unit, unit_conversion: row.unit_conversion }"
                />
                <div v-if="needsOrderFulfillQty(row)" style="display: flex; align-items: center; gap: 4px; margin-top: 4px">
                  <span style="font-size: 11px; color: var(--xc-text-muted); white-space: nowrap">折抵订单量:</span>
                  <el-input-number
                    v-model="row.order_fulfill_qty"
                    :min="0.0001"
                    :precision="4"
                    :controls="false"
                    size="small"
                    placeholder="选填"
                    style="width: 82px"
                  />
                  <span style="font-size: 11px; color: var(--xc-text-muted)">{{ row.order_unit || row.base_unit }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column v-if="shipForm.delivery_type === 'DROP_SHIP'" label="代发单价 (¥/基准单位)" width="145">
              <template #default="{ row }">
                <el-input-number
                  v-model="row.drop_ship_cost_price"
                  :min="0"
                  :precision="4"
                  :value-on-clear="undefined"
                  size="small"
                  controls-position="right"
                  placeholder="留空用底价"
                  style="width: 118px"
                />
                <div style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
                  元/{{ row.base_unit || "基准单位" }}
                </div>
              </template>
            </el-table-column>
            <el-table-column label="本行说明" min-width="115">
              <template #default="{ row }">
                <el-input v-model="row.remark" size="small" maxlength="200" placeholder="批号/包装说明" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="95" align="center" fixed="right">
              <template #default="{ row, $index }">
                <el-button link type="primary" size="small" @click="duplicateShipRow(row)">+拆行</el-button>
                <el-button v-if="shipForm.items.length > 1" link type="danger" size="small" @click="shipForm.items.splice($index, 1)">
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

        <!-- Multi-package mixed shipping mode: SPLIT -->
        <template v-else>
          <div style="padding: 10px 12px; border-radius: 8px; background: var(--el-fill-color-lighter); margin-bottom: 12px">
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
                {{ summary.label }}：待发 {{ formatQtyNumber(summary.remaining_qty) }}{{ summary.order_unit || summary.base_unit }} · 本次分配
                {{ formatQtyNumber(summary.allocated) }} ·
                {{
                  summary.left < -1e-6
                    ? `超额 ${formatQtyNumber(-summary.left)}`
                    : summary.left <= 1e-6
                      ? "已全部分配"
                      : `剩余 ${formatQtyNumber(summary.left)}`
                }}
              </el-tag>
            </div>
          </div>

          <el-alert v-if="splitShipShortages.length > 0" type="error" :closable="false" show-icon style="margin-bottom: 12px">
            <template #title>以下自仓包裹所选仓库未过期可用库存不足，请调整数量、切换仓库或改为供应商代发：</template>
            <div style="font-size: 12px; margin-top: 4px; line-height: 1.6">
              <div v-for="s in splitShipShortages" :key="s.key">{{ s.message }}</div>
            </div>
          </el-alert>

          <div
            v-for="(pkg, pkgIdx) in splitPackages"
            :key="pkg.uid"
            style="border: 1px solid var(--el-border-color); border-radius: 8px; padding: 12px; margin-bottom: 12px"
          >
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; flex-wrap: wrap; gap: 8px">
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
                <el-button v-if="pkg.delivery_type === 'SELF'" size="small" link type="success" @click="fillAvailableIntoPackage(pkgIdx)">
                  按现货填入
                </el-button>
                <el-button size="small" link type="primary" @click="fillRemainingIntoPackage(pkgIdx)">
                  填入剩余未分配
                </el-button>
                <el-button v-if="splitPackages.length > 1" size="small" link type="danger" @click="removeSplitPackage(pkgIdx)">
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
                  @change="onSplitPackageWarehouseChange(pkg)"
                >
                  <el-option v-for="w in appStore.activeWarehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
                </el-select>
                <el-select v-else v-model="pkg.supplier_id" size="small" filterable placeholder="选择代发供应商" style="width: 100%">
                  <el-option v-for="s in appStore.activeSuppliers" :key="s.id" :label="s.supplier_name" :value="s.id" />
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
                <el-input v-model="pkg.tracking_no" maxlength="64" size="small" placeholder="选填" />
              </el-col>
              <el-col :span="5">
                <div style="font-size: 12px; margin-bottom: 4px; color: var(--xc-text-muted)">包裹备注</div>
                <el-input v-model="pkg.remark" maxlength="500" size="small" placeholder="选填" />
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
                <template #default="{ row }">{{ formatQtyNumber(row.remaining_qty) }}{{ row.order_unit || row.base_unit }}</template>
              </el-table-column>
              <el-table-column v-if="pkg.delivery_type === 'SELF'" label="所选仓库可用" width="120" align="right">
                <template #default="{ row }">
                  <span
                    :style="{
                      color: isSplitLineStockShort(pkg, row) ? 'var(--xc-negative)' : 'var(--xc-positive)',
                      fontWeight: 600,
                    }"
                  >
                    {{ formatQtyNumber(getWarehouseAvailableQty(pkg.warehouse_id, row.sku_id)) }}{{ row.base_unit }}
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
              <el-table-column v-if="pkg.delivery_type === 'DROP_SHIP'" label="代发单价 (¥/基准单位)" width="145">
                <template #default="{ row }">
                  <el-input-number
                    v-model="row.drop_ship_cost_price"
                    :min="0"
                    :precision="4"
                    :value-on-clear="undefined"
                    size="small"
                    controls-position="right"
                    placeholder="留空用底价"
                    style="width: 118px"
                  />
                </template>
              </el-table-column>
              <el-table-column label="明细说明" min-width="140">
                <template #default="{ row }">
                  <el-input v-model="row.remark" maxlength="200" size="small" placeholder="选填" />
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px">
            <div>
              <el-button size="small" @click="addSplitPackage('SELF')">+ 新增自仓发货包裹</el-button>
              <el-button size="small" @click="addSplitPackage('DROP_SHIP')">+ 新增供应商代发包裹</el-button>
            </div>
            <el-checkbox v-model="shipForm.mark_completed">
              拆包发货后直接标记订单为已发齐
            </el-checkbox>
          </div>
        </template>
      </el-form>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="shipping" :disabled="loadingDetail" @click="submitShip">
        {{
          shipForm.ship_mode === "SPLIT"
            ? `确认拆包发货（共 ${splitPackages.length} 个包裹）`
            : shipForm.ship_mode === "FULL"
              ? "确认整单发货"
              : "确认本批发货"
        }}
      </el-button>
    </template>

    <SkuPickerDialog
      v-model="shipSkuPickerVisible"
      :catalog="skuCatalog"
      mode="single"
      :current-sku-id="shipSkuPickerCurrentId"
      @confirm="onShipSkuPickerConfirm"
    />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import {
  fulfillmentApi,
  type ShipOrderBatchPackage,
  type ShipOrderItemPayload,
} from "@/api/fulfillment";
import { inventoryApi } from "@/api/inventory";
import { orderApi } from "@/api/order";
import { productApi } from "@/api/product";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import SpecQtyInput from "@/components/SpecQtyInput.vue";
import { useIdempotencyToken } from "@/composables/useIdempotencyToken";
import { useLatestAsync } from "@/composables/useLatestAsync";
import { useAppStore } from "@/stores/app";
import type { OrderInfo, SkuCostItem } from "@/types/api";
import {
  DEFAULT_LOGISTICS_COMPANY,
  formatMoney,
  formatPaymentWarning,
  LOGISTICS_COMPANY_OPTIONS,
  type LogisticsCompany,
} from "@/utils/format";
import { formatQtyNumber, isSameUnit, trySkuUnitConvert } from "@/utils/unit";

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
  order_fulfill_qty?: number;
  drop_ship_cost_price?: number;
  remark: string;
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

interface StockShortageNotice {
  key: string;
  warehouse_id: number;
  sku_id: number;
  message: string;
}

const props = defineProps<{
  modelValue: boolean;
  orderId: number | null;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "success", orderId: number): void;
}>();

const appStore = useAppStore();
const idem = useIdempotencyToken("delivery_ship");
const detailLoader = useLatestAsync();

let nextShipRowUid = 1;
let nextPkgUid = 1;

const loadingDetail = ref(false);
const shipping = ref(false);
const shipFormRef = ref<FormInstance>();
const shipOrderMeta = ref<OrderInfo | null>(null);
const hydratedWarehouses = ref<Set<number>>(new Set());
const skuCatalog = ref<SkuCostItem[]>([]);
const extraSkuMap = ref<Map<number, SkuCostItem>>(new Map());
const splitPackages = ref<SplitPackageDraft[]>([]);

const shipSkuPickerVisible = ref(false);
const shipSkuPickerRowIndex = ref<number | null>(null);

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

const skuCatalogMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  skuCatalog.value.forEach((c) => m.set(c.sku_id, c));
  extraSkuMap.value.forEach((c, id) => m.set(id, c));
  return m;
});
const skuById = (skuId?: number) => (skuId ? skuCatalogMap.value.get(skuId) : undefined);

const shipSkuPickerCurrentId = computed(() =>
  shipSkuPickerRowIndex.value !== null ? shipForm.items[shipSkuPickerRowIndex.value]?.sku_id : undefined,
);

const unpaidRiskNotice = computed(() => {
  const o = shipOrderMeta.value;
  if (!o) return null;
  if (o.settlement_type === "MONTHLY" || o.statement_id || o.source_order_id || o.source_return_id) {
    return null;
  }
  const unpaid = Number(o.unpaid_amount ?? (o.pay_status === 0 ? o.pay_amount : 0) ?? 0);
  if (unpaid < 0.01) return null;
  const mode = String(o.ship_payment_risk_mode || "audit").toLowerCase();
  if (mode === "off") return null;
  if (mode === "block") {
    return {
      type: "error" as const,
      title: `风控拦截模式：该现结订单尚有未收货款 ${formatMoney(unpaid)}，普通仓管将被拦截发货，仅财务/管理员可放行。`,
    };
  }
  return {
    type: "warning" as const,
    title: `风控提示：该现结订单尚有未收货款 ${formatMoney(unpaid)}，发货后将写入未收款发货预警并审计留痕。`,
  };
});

const selectedShipLineCount = computed(() =>
  shipForm.items.filter((it) => Number(it.ship_qty || 0) > 0).length,
);

function knownStockSkuSet(): Set<number> {
  return new Set((shipOrderMeta.value?.warehouse_stock_sku_ids || []).map(Number));
}

function hasWarehouseStockHint(warehouseId: number | undefined, skuId: number): boolean {
  if (!warehouseId) return false;
  if (hydratedWarehouses.value.has(warehouseId) || knownStockSkuSet().has(skuId)) {
    return true;
  }
  const whMap = shipOrderMeta.value?.warehouse_stock_map?.[String(warehouseId)];
  return Boolean(whMap && Object.prototype.hasOwnProperty.call(whMap, String(skuId)));
}

function getWarehouseAvailableQty(warehouseId: number | undefined, skuId: number): number {
  if (!warehouseId) return 0;
  const whMap = shipOrderMeta.value?.warehouse_stock_map?.[String(warehouseId)];
  if (!whMap) return 0;
  const num = Number(whMap[String(skuId)] ?? 0);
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

function needsOrderFulfillQty(row: ShipItemDraft): boolean {
  if (row.sku_id !== row.order_sku_id) return true;
  if (row.unit && row.order_unit && !isSameUnit(row.unit, row.order_unit)) {
    return (
      trySkuUnitConvert(1, row.unit, row.order_unit, {
        base_unit: row.base_unit,
        aux_unit: row.aux_unit,
        unit_conversion: row.unit_conversion,
      }) === null
    );
  }
  return false;
}

async function hydrateWarehouseStockHint(warehouseId: number | undefined) {
  if (!warehouseId || !shipOrderMeta.value || hydratedWarehouses.value.has(warehouseId)) return;
  try {
    // Authoritative non-expired stock summary for this warehouse
    const summary = await inventoryApi.stockSummary(warehouseId, { exclude_expired: true }, { silent: true });
    if (!shipOrderMeta.value) return;
    const map = shipOrderMeta.value.warehouse_stock_map || {};
    const whKey = String(warehouseId);
    const nextWhMap: Record<string, string> = {};
    for (const row of summary) {
      nextWhMap[String(row.sku_id)] = String(row.available_qty ?? "0");
    }
    hydratedWarehouses.value.add(warehouseId);
    shipOrderMeta.value = {
      ...shipOrderMeta.value,
      warehouse_stock_map: { ...map, [whKey]: nextWhMap },
    };
  } catch {
    // Backend still performs authoritative FEFO check on submit
  }
}

function onShipWarehouseChange(whId: number | undefined) {
  if (whId) hydrateWarehouseStockHint(whId);
}

function onSplitPackageWarehouseChange(pkg: SplitPackageDraft) {
  if (pkg.delivery_type === "SELF" && pkg.warehouse_id) {
    hydrateWarehouseStockHint(pkg.warehouse_id);
  }
}

const singleShipShortages = computed<StockShortageNotice[]>(() => {
  if (shipForm.ship_mode === "SPLIT" || shipForm.delivery_type !== "SELF" || !shipForm.warehouse_id) {
    return [];
  }
  if (!shipOrderMeta.value) return [];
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
    if (!hasWarehouseStockHint(whId, skuId)) continue;
    const avail = getWarehouseAvailableQty(whId, skuId);
    if (qty > avail + 1e-6) {
      const shortage = Number((qty - avail).toFixed(4));
      const unit = sample.base_unit || "";
      notices.push({
        key: `${whId}-${skuId}`,
        warehouse_id: whId,
        sku_id: skuId,
        message: `【${whName}】「${buildSkuGoodsLabel(sample)}」可用库存不足：当前可用 ${formatQtyNumber(avail)}${unit}，本次需出库 ${formatQtyNumber(qty)}${unit}，尚缺 ${formatQtyNumber(shortage)}${unit}`,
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
  const orderLeftByItem = new Map<number, number>();
  let filledLines = 0;

  for (const it of shipForm.items) {
    if (!orderLeftByItem.has(it.order_item_id)) {
      orderLeftByItem.set(it.order_item_id, it.remaining_qty);
    }
    const orderLeft = orderLeftByItem.get(it.order_item_id) || 0;
    if (orderLeft <= 0) {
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
    const orderLeftInShipUnit =
      trySkuUnitConvert(orderLeft, it.order_unit, it.unit, {
        base_unit: it.base_unit,
        aux_unit: it.aux_unit,
        unit_conversion: it.unit_conversion,
      }) ?? orderLeft;
    const take = Math.max(Math.min(orderLeftInShipUnit, availInShipUnit), 0);
    it.ship_qty = Number(take.toFixed(4));
    const takeBase =
      trySkuUnitConvert(it.ship_qty, it.unit, it.base_unit, {
        base_unit: it.base_unit,
        aux_unit: it.aux_unit,
        unit_conversion: it.unit_conversion,
      }) ?? it.ship_qty;
    const takeOrder =
      trySkuUnitConvert(it.ship_qty, it.unit, it.order_unit, {
        base_unit: it.base_unit,
        aux_unit: it.aux_unit,
        unit_conversion: it.unit_conversion,
      }) ?? it.ship_qty;
    availLeftBySku.set(it.sku_id, Math.max(Number((availLeftBase - takeBase).toFixed(4)), 0));
    orderLeftByItem.set(it.order_item_id, Math.max(Number((orderLeft - takeOrder).toFixed(4)), 0));
    if (it.ship_qty > 0) filledLines += 1;
  }
  if (filledLines > 0) {
    ElMessage.success("已按所选仓库未过期现货自动填充，缺货商品待入库后再点「继续发货」");
  } else {
    ElMessage.warning("所选仓库当前无可用现货，请切换仓库或改用供应商代发");
  }
}

function fillAllRemaining() {
  const seen = new Set<number>();
  shipForm.items.forEach((it) => {
    if (seen.has(it.order_item_id)) {
      it.ship_qty = 0;
      return;
    }
    seen.add(it.order_item_id);
    const converted =
      trySkuUnitConvert(it.remaining_qty, it.order_unit, it.unit, {
        base_unit: it.base_unit,
        aux_unit: it.aux_unit,
        unit_conversion: it.unit_conversion,
      }) ?? it.remaining_qty;
    it.ship_qty = Number(converted.toFixed(4));
  });
}

function openShipSkuPicker(rowIndex: number) {
  shipSkuPickerRowIndex.value = rowIndex;
  shipSkuPickerVisible.value = true;
}

function onShipSkuPickerConfirm(picked: SkuCostItem[]) {
  if (!picked.length || shipSkuPickerRowIndex.value === null) return;
  const row = shipForm.items[shipSkuPickerRowIndex.value];
  if (!row) return;
  const s = picked[0];
  extraSkuMap.value.set(s.sku_id, s);
  row.sku_id = s.sku_id;
  row.sku_code = s.sku_code || "";
  row.product_name = s.product_name || "";
  row.package_size = s.package_size || "";
  row.base_unit = s.base_unit || "";
  row.aux_unit = s.aux_unit || "";
  row.unit_conversion = Number(s.unit_conversion || 1) || 1;
  row.unit = s.base_unit || "kg";
  row.drop_ship_cost_price =
    s.cost_source !== "NONE" && Number(s.cost_price || 0) > 0 ? Number(s.cost_price) : undefined;
  if (shipForm.delivery_type === "SELF" && shipForm.warehouse_id) {
    hydrateWarehouseStockHint(shipForm.warehouse_id);
  }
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
  row.remaining_qty = Math.max(Number((oi.remaining_qty ?? orderQty - shippedQty).toString()), 0);
}

function addShipCustomRow(orderItemId?: number) {
  const firstOi =
    (orderItemId ? shipOrderMeta.value?.items?.find((x) => x.id === orderItemId) : undefined) ||
    shipOrderMeta.value?.items?.find((x) => Number(x.remaining_qty ?? x.quantity) > 0) ||
    shipOrderMeta.value?.items?.[0];
  if (!firstOi) return;
  const orderQty = Number(firstOi.quantity || 0);
  const shippedQty = Number(firstOi.shipped_qty || 0);
  const remainingQty = Math.max(Number((firstOi.remaining_qty ?? orderQty - shippedQty).toString()), 0);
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
    ship_qty: 0,
    drop_ship_cost_price:
      Number(firstOi.cost_price_snapshot || 0) > 0 ? Number(firstOi.cost_price_snapshot) : undefined,
    remark: "",
  });
}

function duplicateShipRow(row: ShipItemDraft) {
  shipForm.items.push({ ...row, uid: nextShipRowUid++, ship_qty: 0, remark: "" });
}

function unshippedOrderBaseItems(): ShipItemDraft[] {
  return (shipOrderMeta.value?.items || [])
    .map((it) => {
      const orderQty = Number(it.quantity || 0);
      const shippedQty = Number(it.shipped_qty || 0);
      const remainingQty = Math.max(Number((it.remaining_qty ?? orderQty - shippedQty).toString()), 0);
      return {
        uid: 0,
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
        drop_ship_cost_price:
          Number(it.cost_price_snapshot || 0) > 0 ? Number(it.cost_price_snapshot) : undefined,
        remark: "",
      };
    })
    .filter((it) => it.remaining_qty > 0);
}

const splitAllocationSummary = computed(() =>
  unshippedOrderBaseItems().map((base) => {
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
  }),
);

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
    if (!hasWarehouseStockHint(whId, skuId)) continue;
    const avail = getWarehouseAvailableQty(whId, skuId);
    if (qty > avail + 1e-6) {
      const shortage = Number((qty - avail).toFixed(4));
      const whName = appStore.warehouseName(whId);
      const unit = sample.base_unit || "";
      notices.push({
        key,
        warehouse_id: whId,
        sku_id: skuId,
        message: `【${whName}】「${buildSkuGoodsLabel(sample)}」可用库存不足：当前可用 ${formatQtyNumber(avail)}${unit}，合计需出库 ${formatQtyNumber(qty)}${unit}，尚缺 ${formatQtyNumber(shortage)}${unit}`,
      });
    }
  }
  return notices;
});

function isSplitLineStockShort(pkg: SplitPackageDraft, row: ShipItemDraft): boolean {
  if (pkg.delivery_type !== "SELF" || !pkg.warehouse_id || Number(row.ship_qty || 0) <= 0) return false;
  return splitShipShortages.value.some((s) => s.warehouse_id === pkg.warehouse_id && s.sku_id === row.sku_id);
}

function makeSplitPackage(
  deliveryType: "SELF" | "DROP_SHIP",
  qtyResolver?: (item: ShipItemDraft, index: number) => number,
): SplitPackageDraft {
  const unshipped = unshippedOrderBaseItems();
  return {
    uid: nextPkgUid++,
    delivery_type: deliveryType,
    warehouse_id: appStore.activeWarehouses[0]?.id,
    supplier_id: appStore.activeSuppliers[0]?.id,
    logistics_company: DEFAULT_LOGISTICS_COMPANY,
    tracking_no: "",
    shipping_cost: undefined,
    remark: "",
    items: unshipped.map((it, idx) => ({
      ...it,
      uid: nextShipRowUid++,
      ship_qty: qtyResolver ? qtyResolver(it, idx) : 0,
      remark: "",
    })),
  };
}

function initSplitPackages() {
  const unshipped = unshippedOrderBaseItems();
  splitPackages.value =
    unshipped.length >= 2
      ? [
          makeSplitPackage("SELF", (it, idx) => (idx === 0 ? it.remaining_qty : 0)),
          makeSplitPackage("DROP_SHIP", (it, idx) => (idx > 0 ? it.remaining_qty : 0)),
        ]
      : [
          makeSplitPackage("SELF", (it) => it.remaining_qty),
          makeSplitPackage("DROP_SHIP", () => 0),
        ];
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
    item.ship_qty = Math.max(Number((item.remaining_qty - allocatedOthers).toFixed(4)), 0);
  }
}

function onShipModeChange() {
  // Rotate idempotency token biz_type cleanly when toggling between single & batch split endpoints
  const targetBiz = shipForm.ship_mode === "SPLIT" ? "delivery_ship_batch" : "delivery_ship";
  if (idem.currentBizType.value !== targetBiz) {
    idem.reset(targetBiz);
    idem.prefetch(targetBiz);
  }
  if (shipForm.ship_mode === "FULL") {
    fillAllRemaining();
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

watch(
  () => [props.modelValue, props.orderId] as const,
  async ([open, id]) => {
    if (open && id) {
      await loadOrderForShip(id);
    }
  },
);

async function loadOrderForShip(orderId: number) {
  loadingDetail.value = true;
  hydratedWarehouses.value = new Set();
  shipOrderMeta.value = null;
  splitPackages.value = [];
  idem.reset("delivery_ship");
  idem.prefetch("delivery_ship");

  const { seq, signal } = detailLoader.next();
  try {
    const detail = await orderApi.get(orderId, { signal });
    if (!detailLoader.isLatest(seq)) return;
    const hasRemaining = (detail.items || []).some((it) => Number(it.remaining_qty ?? it.quantity) > 0);
    if (!hasRemaining) {
      ElMessage.info("该订单已全部发货，无可发商品");
      emit("update:modelValue", false);
      return;
    }
    shipOrderMeta.value = detail;
    shipForm.order_id = detail.id;
    const lastDelivery = detail.deliveries?.length
      ? detail.deliveries[detail.deliveries.length - 1]
      : undefined;
    shipForm.ship_mode = detail.deliveries?.length ? "PARTIAL" : "FULL";
    shipForm.delivery_type = lastDelivery?.delivery_type || "SELF";
    shipForm.warehouse_id =
      lastDelivery && lastDelivery.delivery_type === "SELF" && lastDelivery.warehouse_id > 0
        ? lastDelivery.warehouse_id
        : appStore.activeWarehouses[0]?.id;
    shipForm.supplier_id =
      lastDelivery && lastDelivery.delivery_type === "DROP_SHIP" && lastDelivery.supplier_id
        ? lastDelivery.supplier_id
        : appStore.activeSuppliers[0]?.id;
    shipForm.logistics_company = DEFAULT_LOGISTICS_COMPANY;
    shipForm.tracking_no = "";
    shipForm.shipping_cost = undefined;
    shipForm.remark = "";
    shipForm.mark_completed = false;
    shipForm.items = unshippedOrderBaseItems().map((it) => ({ ...it, uid: nextShipRowUid++ }));

    if (!skuCatalog.value.length) {
      productApi
        .listSkuCostCatalog({ limit: 500 }, { silent: true })
        .then((res) => {
          skuCatalog.value = res;
        })
        .catch(() => {});
    }
  } catch {
    if (detailLoader.isLatest(seq)) {
      emit("update:modelValue", false);
    }
  } finally {
    if (detailLoader.isLatest(seq)) {
      loadingDetail.value = false;
    }
  }
}

function onClosed() {
  detailLoader.cancel();
  idem.reset("delivery_ship");
  shipFormRef.value?.clearValidate();
}

async function submitShip() {
  if (shipForm.ship_mode === "SPLIT") {
    await submitSplitShip();
    return;
  }

  const valid = await shipFormRef.value?.validate().catch(() => false);
  if (!valid) return;

  const activeRows = shipForm.items.filter((it) => Number(it.ship_qty || 0) > 0);
  if (!activeRows.length) {
    ElMessage.warning("请至少为一项商品填写大于 0 的本次发货数量");
    return;
  }

  // Aggregate total fulfill qty per order_item_id across split (+拆行) rows!
  const totalByOrderItem = new Map<number, { qty: number; remaining: number; label: string }>();
  for (const it of activeRows) {
    const label = it.product_name || it.sku_code || `SKU#${it.sku_id}`;
    if (shipForm.delivery_type === "SELF" && convertShipRowToBase(it) === null) {
      ElMessage.warning(`「${label}」发货单位「${it.unit}」与库存基准单位「${it.base_unit}」无法换算`);
      return;
    }
    let fulfillQty: number | null = null;
    if (it.order_fulfill_qty != null && Number(it.order_fulfill_qty) > 0) {
      fulfillQty = Number(it.order_fulfill_qty);
    } else if (it.sku_id === it.order_sku_id) {
      fulfillQty = trySkuUnitConvert(it.ship_qty, it.unit, it.order_unit, {
        base_unit: it.base_unit,
        aux_unit: it.aux_unit,
        unit_conversion: it.unit_conversion,
      });
    }
    if (fulfillQty !== null) {
      const prev = totalByOrderItem.get(it.order_item_id);
      if (prev) {
        prev.qty = Number((prev.qty + fulfillQty).toFixed(4));
      } else {
        totalByOrderItem.set(it.order_item_id, { qty: fulfillQty, remaining: it.remaining_qty, label });
      }
    }
  }
  for (const entry of totalByOrderItem.values()) {
    if (entry.qty > entry.remaining + 1e-6) {
      ElMessage.warning(`「${entry.label}」各实发行合计发货量 ${formatQtyNumber(entry.qty)} 超过剩余未发量 ${formatQtyNumber(entry.remaining)}`);
      return;
    }
  }

  if (shipForm.delivery_type === "SELF" && singleShipShortages.value.length > 0) {
    ElMessage.error(singleShipShortages.value[0].message);
    return;
  }

  const itemsToShip: ShipOrderItemPayload[] = activeRows.map((it) => {
    const payload: ShipOrderItemPayload = {
      order_item_id: it.order_item_id,
      sku_id: it.sku_id,
      quantity: it.ship_qty,
      unit: (it.unit || "").trim().slice(0, 20),
      remark: it.remark.trim(),
    };
    if (it.order_fulfill_qty != null && Number(it.order_fulfill_qty) > 0) {
      payload.order_fulfill_qty = it.order_fulfill_qty;
    }
    if (shipForm.delivery_type === "DROP_SHIP" && it.drop_ship_cost_price != null) {
      payload.drop_ship_cost_price = Number(it.drop_ship_cost_price);
    }
    return payload;
  });

  shipping.value = true;
  try {
    const key = await idem.ensure("delivery_ship").catch(() => "");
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
      idempotency_key: key || undefined,
      items: itemsToShip,
    });
    idem.reset("delivery_ship");
    ElMessage.success(res.all_shipped ? "发货成功，订单已全部发完" : "本批发货成功，订单剩余商品可继续分批发货");
    const warningText = formatPaymentWarning(res.payment_warning);
    if (warningText) {
      ElMessage.warning({ message: warningText, duration: 7000 });
    }
    emit("success", shipForm.order_id);
    emit("update:modelValue", false);
  } catch (err) {
    idem.handleSubmitError(err);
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

  const payloadPackages: ShipOrderBatchPackage[] = [];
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
    if (pkg.shipping_cost == null || Number(pkg.shipping_cost) < 0) {
      ElMessage.warning(`${label} 请输入物流成本`);
      return;
    }
    const pkgItems: ShipOrderItemPayload[] = pkg.items
      .filter((it) => Number(it.ship_qty || 0) > 0)
      .map((it) => {
        const itemPayload: ShipOrderItemPayload = {
          order_item_id: it.order_item_id,
          sku_id: it.sku_id,
          quantity: it.ship_qty,
          unit: (it.unit || "").trim().slice(0, 20),
          remark: it.remark.trim(),
        };
        if (pkg.delivery_type === "DROP_SHIP" && it.drop_ship_cost_price != null) {
          itemPayload.drop_ship_cost_price = Number(it.drop_ship_cost_price);
        }
        return itemPayload;
      });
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
    const key = await idem.ensure("delivery_ship_batch").catch(() => "");
    const res = await fulfillmentApi.shipOrderBatch({
      order_id: shipForm.order_id,
      mark_completed: shipForm.mark_completed,
      idempotency_key: key || undefined,
      packages: payloadPackages,
    });
    idem.reset("delivery_ship");
    ElMessage.success(
      res.all_shipped
        ? `拆包发货成功，已生成 ${res.delivery_count} 张发货单，订单已全部发完`
        : `拆包发货成功，已生成 ${res.delivery_count} 张发货单，剩余商品可继续分批发货`,
    );
    const warningText = formatPaymentWarning(res.payment_warning);
    if (warningText) {
      ElMessage.warning({ message: warningText, duration: 7000 });
    }
    emit("success", shipForm.order_id);
    emit("update:modelValue", false);
  } catch (err) {
    idem.handleSubmitError(err);
  } finally {
    shipping.value = false;
  }
}
</script>
